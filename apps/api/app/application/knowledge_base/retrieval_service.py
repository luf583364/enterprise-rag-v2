"""Retrieval orchestration (P3): planner + optional rerank.

Thin: the planner does table-fact-first / vector-fallback; the service adds an
optional reranker (NoopReranker by default — the real cross-encoder is a config
seam). Kept separate from answering so retrieval can be evaluated on its own
(the experiment platform varies chunking/embedding/top_k/reranker here).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import zip_longest
import time
from typing import Any, Mapping

from app.application.orchestration.artifact_resolver import (
    KnowledgeBaseSnapshotArtifactResolver,
    ResolvedKnowledgeBaseRetrievalArtifacts,
)
from app.application.access.knowledge_base_access_guard import (
    KnowledgeBaseAccessGuard,
    KnowledgeBaseAccessStage,
    KnowledgeBaseAccessTarget,
    KnowledgeBaseSourceBinding,
)
from app.domain.knowledge_base.errors import (
    KnowledgeBaseRealtimeAccessDenied,
    KnowledgeBaseSnapshotError,
)
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.evidence.rank_fusion import evidence_identity_key, reciprocal_rank_fusion
from app.domain.retrieval.evidence import (
    EvidenceItem,
    EvidencePack,
    ResourceRetrievalTraceV1,
)
from app.domain.retrieval.business_terms import complementary_term_hits
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.retrieval.policy import RetrievalBudget, RetrievalPolicy, RetrievalProfile
from app.domain.observability.models import RETRIEVAL_RESULT_COUNTS
from app.domain.observability.sink import observe_stage
from app.domain.retrieval.request_context import RetrievalRequestContext
from app.domain.retrieval.rerank import NoopReranker, Reranker, RerankResult
from app.domain.retrieval.selection import (
    CoverageSelector,
    SelectionResult,
    context_dropped_count,
    source_count,
)
from app.domain.generation.evidence_table import spreadsheet_section_anchor
from app.domain.retrieval.table_text_renderer import has_repeated_caption_headers
from app.domain.retrieval.identifiers import (
    MAX_IDENTIFIER_CONTEXT_TOKENS,
    identifier_match_fraction,
    prioritize_identifier_matches,
)


@dataclass(frozen=True, slots=True)
class RawRetrievalResult:
    """Request-local raw recall plus the exact authority needed for final selection."""

    kb_id: str
    pack: EvidencePack
    budget: RetrievalBudget
    pinned_artifacts: ResolvedKnowledgeBaseRetrievalArtifacts | None
    metadata_filter: dict[str, object] | None
    scope_grant: AuthorizedScopeGrant | None
    source_bindings: tuple[KnowledgeBaseSourceBinding, ...]
    auth_session_id: str | None
    identity_version: str | None
    vector_only: bool = False


class RetrievalService:
    def __init__(
        self,
        planner: RetrievalPlanner,
        reranker: Reranker | None = None,
        default_top_k: int = 5,
        query_policy: Mapping[str, Any] | None = None,
        context_config: Mapping[str, Any] | None = None,
        min_evidence_score: float = 0.0,
        embedding_fingerprint: str | Callable[[], str] = "",
        identifier_hybrid_enabled: bool = False,
        knowledge_base_artifact_resolver: KnowledgeBaseSnapshotArtifactResolver | None = None,
        knowledge_base_access_guard: KnowledgeBaseAccessGuard | None = None,
        require_knowledge_base_access_guard: bool = False,
        clock: Callable[[], datetime] | None = None,
        multi_kb_profile: RetrievalProfile | None = None,
        global_kb_rerank_enabled: bool = False,
    ) -> None:
        self._planner = planner
        self._reranker = reranker or NoopReranker()
        self._default_top_k = max(1, int(default_top_k))
        context = context_config or {}
        self._default_max_context_tokens = int(context.get("max_context_tokens") or 16000)
        self._policy = (
            RetrievalPolicy(
                query_policy,
                default_candidate_k=self._default_top_k,
                default_context_top_n=int(context.get("default_top_n") or self._default_top_k),
                default_max_context_tokens=int(context.get("max_context_tokens") or 16000),
            )
            if query_policy is not None
            else None
        )
        self._selector = CoverageSelector(min_evidence_score=min_evidence_score)
        self._embedding_fingerprint = embedding_fingerprint
        self._identifier_hybrid_enabled = identifier_hybrid_enabled
        self._knowledge_base_artifact_resolver = knowledge_base_artifact_resolver
        self._knowledge_base_access_guard = knowledge_base_access_guard
        self._require_knowledge_base_access_guard = bool(require_knowledge_base_access_guard)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._multi_kb_profile = multi_kb_profile or RetrievalProfile()
        self._global_kb_rerank_enabled = bool(global_kb_rerank_enabled)
        if self._require_knowledge_base_access_guard and (
            self._knowledge_base_artifact_resolver is None
            or self._knowledge_base_access_guard is None
        ):
            raise ValueError("pinned retrieval access guard dependencies are required")

    @observe_stage("retrieval.local")
    def retrieve(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        top_k: int | None = None,
        metadata_filter: dict[str, object] | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
        snapshot_ref: KnowledgeBaseSnapshotRef | None = None,
        scope_grant: AuthorizedScopeGrant | None = None,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...] = (),
        auth_session_id: str | None = None,
        identity_version: str | None = None,
        request_context: RetrievalRequestContext | None = None,
        revalidate_before_rerank: bool = False,
        required_subjects: tuple[str, ...] = (),
    ) -> EvidencePack:
        retrieval_started = time.monotonic()
        metadata_filter = _with_authorized_document_filter(
            kb_id, metadata_filter, scope_grant, source_bindings
        )
        pinned_artifacts = self._resolve_pinned_artifacts(
            kb_id,
            snapshot_ref,
            scope_grant=scope_grant,
            source_bindings=source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
        )
        effective_metadata_filter = _with_period_filter(
            metadata_filter,
            period_start=period_start,
            period_end=period_end,
        )

        def _guard_rerank_input() -> None:
            if revalidate_before_rerank:
                if snapshot_ref is None or scope_grant is None:
                    raise ValueError("rerank input requires pinned authorized scope")
                self.revalidate_snapshot_access(
                    stage="backend_read",
                    snapshot_refs=(snapshot_ref,),
                    scope_grant=scope_grant,
                    source_bindings=source_bindings,
                    auth_session_id=auth_session_id or "",
                    identity_version=identity_version or "",
                )

        if top_k is not None or self._policy is None:
            effective_top_k = self._default_top_k if top_k is None else max(1, int(top_k))
            pack = self._plan(
                query,
                kb_id,
                company=company,
                top_k=effective_top_k,
                metadata_filter=effective_metadata_filter,
                pinned_artifacts=pinned_artifacts,
                request_context=request_context,
            )
            _guard_rerank_input()
            retrieved_count = len(pack.items)
            rerank_result = self._rerank_with_trace(query, pack.items, policy_bounded=False)
            reranked = _prioritize_subject_evidence(
                rerank_result.items, required_subjects, effective_top_k
            )
            if self._identifier_hybrid_enabled:
                reranked = prioritize_identifier_matches(
                    query,
                    reranked,
                    text_of=lambda item: item.text,
                )
            reranked = _cover_bound_documents(reranked, ((kb_id, effective_metadata_filter),))
            selected = self._with_table_start_context(
                reranked,
                pinned_artifacts=pinned_artifacts,
                metadata_filter=effective_metadata_filter,
                max_items=effective_top_k,
                max_tokens=self._default_max_context_tokens,
                scope_grant=scope_grant,
                source_bindings=source_bindings,
                auth_session_id=auth_session_id,
                identity_version=identity_version,
                required_subjects=required_subjects,
            )
            pack.items = selected.items
            pack.reranked = rerank_result.applied
            pack.rerank_invocation_count = rerank_result.invocation_count
            pack.rerank_queue_wait_ms = rerank_result.queue_wait_ms
            pack.rerank_inference_ms = rerank_result.inference_ms
            pack.candidate_k = effective_top_k
            pack.retrieved_count = retrieved_count
            pack.rerank_top_n = retrieved_count
            pack.rerank_input_count = retrieved_count
            pack.rerank_output_count = len(reranked)
            pack.context_default_top_n = effective_top_k
            pack.context_selected_count = len(selected.items)
            pack.context_dropped_count = context_dropped_count(reranked, selected.items)
            pack.context_tokens = selected.tokens
            pack.context_selection_mode = (
                "explicit_top_k" if top_k is not None else "legacy_default"
            )
            pack.selected_source_count = selected.source_count
            pack.embedding_fingerprint = self._current_embedding_fingerprint()
            pack.embedding_call_count = (
                request_context.embedding_call_count if request_context is not None else 0
            )
            pack.embedding_latency_ms = (
                request_context.embedding_latency_ms if request_context is not None else 0
            )
            pack.retrieval_total_latency_ms = max(
                0, int((time.monotonic() - retrieval_started) * 1000)
            )
            self._observe_result(pack)
            return pack

        budget = self._policy.for_query(query)
        effective_top_k = budget.candidate_k
        pack = self._plan(
            query,
            kb_id,
            company=company,
            top_k=effective_top_k,
            metadata_filter=effective_metadata_filter,
            pinned_artifacts=pinned_artifacts,
            request_context=request_context,
        )
        retrieved = list(pack.items)
        rerank_input = self._selector.for_rerank(
            _prioritize_subject_evidence(
                retrieved, required_subjects, min(budget.rerank_top_n, budget.context_top_n)
            ),
            budget,
        )
        identifier_context_tokens = max(
            budget.max_context_tokens,
            MAX_IDENTIFIER_CONTEXT_TOKENS,
        )
        if self._identifier_hybrid_enabled:
            rerank_input = self._selector.with_complete_identifier_rows(
                query,
                retrieved,
                rerank_input,
                budget,
                max_tokens=identifier_context_tokens,
            )
        _guard_rerank_input()
        rerank_result = self._rerank_with_trace(query, rerank_input.items)
        reranked = self._context_order(
            query,
            rerank_result.items,
            required_subjects,
            budget.context_top_n,
            () if request_context and request_context.vector_only else retrieved,
        )
        reranked = _cover_bound_documents(reranked, ((kb_id, effective_metadata_filter),))
        coverage_started = time.monotonic()
        selected = self._selector.for_context(reranked, budget)
        identifier_rows_completed = False
        if self._identifier_hybrid_enabled:
            completed = self._selector.with_complete_identifier_rows(
                query,
                # The reranker may return only its semantic top-n. Deterministic
                # exact identifiers outrank that model budget, so completeness
                # must be restored from the governed retrieved candidate set.
                retrieved,
                selected,
                budget,
                max_tokens=identifier_context_tokens,
            )
            identifier_rows_completed = len(completed.items) > len(selected.items)
            selected = completed
        selected = self._with_table_start_context(
            selected.items,
            pinned_artifacts=pinned_artifacts,
            metadata_filter=effective_metadata_filter,
            max_items=budget.context_top_n,
            max_tokens=budget.max_context_tokens,
            scope_grant=scope_grant,
            source_bindings=source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
            required_subjects=required_subjects,
        )
        coverage_latency_ms = max(0, int((time.monotonic() - coverage_started) * 1000))
        pack.items = selected.items
        pack.reranked = rerank_result.applied
        pack.rerank_strategy = "per_resource"
        pack.rerank_invocation_count = rerank_result.invocation_count
        pack.rerank_queue_wait_ms = rerank_result.queue_wait_ms
        pack.rerank_inference_ms = rerank_result.inference_ms
        pack.candidate_k = budget.candidate_k
        pack.retrieved_count = len(retrieved)
        pack.rerank_top_n = budget.rerank_top_n
        pack.rerank_input_count = len(rerank_input.items)
        pack.rerank_output_count = len(reranked)
        pack.context_default_top_n = budget.context_top_n
        pack.context_selected_count = len(selected.items)
        pack.context_dropped_count = context_dropped_count(reranked, selected.items)
        pack.context_tokens = selected.tokens
        pack.context_selection_mode = (
            "identifier_complete_rows" if identifier_rows_completed else budget.selection_mode
        )
        pack.candidate_source_count = source_count(retrieved)
        pack.selected_source_count = selected.source_count
        pack.max_chunks_per_source = selected.max_per_source
        pack.embedding_fingerprint = (
            request_context.embedding_fingerprint
            if request_context is not None and request_context.embedding_fingerprint
            else self._current_embedding_fingerprint()
        )
        pack.embedding_call_count = (
            request_context.embedding_call_count if request_context is not None else 0
        )
        pack.embedding_latency_ms = (
            request_context.embedding_latency_ms if request_context is not None else 0
        )
        pack.coverage_latency_ms = coverage_latency_ms
        pack.retrieval_total_latency_ms = max(0, int((time.monotonic() - retrieval_started) * 1000))
        self._observe_result(pack)
        return pack

    @property
    def multi_kb_rerank_strategy(self) -> str:
        if not self._global_kb_rerank_enabled:
            return "per_resource"
        return self._multi_kb_profile.rerank_strategy

    def prepare_request_context(self, query: str) -> RetrievalRequestContext:
        return self._planner.prepare_request_context(query)

    @observe_stage("retrieval.raw")
    def retrieve_raw(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        metadata_filter: dict[str, object] | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
        snapshot_ref: KnowledgeBaseSnapshotRef | None = None,
        scope_grant: AuthorizedScopeGrant | None = None,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...] = (),
        auth_session_id: str | None = None,
        identity_version: str | None = None,
        request_context: RetrievalRequestContext | None = None,
    ) -> RawRetrievalResult:
        """Return governed Hybrid recall candidates before any CrossEncoder call."""

        started = time.monotonic()
        metadata_filter = _with_authorized_document_filter(
            kb_id, metadata_filter, scope_grant, source_bindings
        )
        pinned_artifacts = self._resolve_pinned_artifacts(
            kb_id,
            snapshot_ref,
            scope_grant=scope_grant,
            source_bindings=source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
        )
        effective_filter = _with_period_filter(
            metadata_filter,
            period_start=period_start,
            period_end=period_end,
        )
        budget = self._budget_for_query(query)
        recall_top_k, rerank_top_n = self._multi_kb_profile.effective_limits(
            budget if self._policy is not None else None
        )
        pack = self._plan(
            query,
            kb_id,
            company=company,
            top_k=recall_top_k,
            metadata_filter=effective_filter,
            pinned_artifacts=pinned_artifacts,
            request_context=request_context,
        )
        pack.candidate_k = recall_top_k
        pack.retrieved_count = len(pack.items)
        pack.rerank_top_n = rerank_top_n
        pack.rerank_strategy = "global"
        pack.embedding_fingerprint = (
            request_context.embedding_fingerprint
            if request_context is not None and request_context.embedding_fingerprint
            else self._current_embedding_fingerprint()
        )
        pack.embedding_call_count = (
            request_context.embedding_call_count if request_context is not None else 0
        )
        pack.embedding_latency_ms = (
            request_context.embedding_latency_ms if request_context is not None else 0
        )
        pack.retrieval_total_latency_ms = max(0, int((time.monotonic() - started) * 1000))
        return RawRetrievalResult(
            kb_id=kb_id,
            pack=pack,
            budget=budget,
            pinned_artifacts=pinned_artifacts,
            metadata_filter=effective_filter,
            scope_grant=scope_grant,
            source_bindings=source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
            vector_only=bool(request_context and request_context.vector_only),
        )

    @observe_stage("retrieval.fusion")
    def finalize_multi_kb(
        self,
        query: str,
        raw_results: tuple[RawRetrievalResult, ...],
        *,
        searched_resource_ids: tuple[str, ...],
        failed_resource_ids: tuple[str, ...] = (),
        require_knowledge_base_lineage: bool = False,
        required_subjects: tuple[str, ...] = (),
    ) -> EvidencePack:
        """RRF/dedup, one batch rerank, then existing Coverage and governance."""

        started = time.monotonic()
        if not raw_results:
            return EvidencePack(
                query=query,
                searched_resource_ids=list(searched_resource_ids),
                failed_resource_ids=list(failed_resource_ids),
                partial_result=bool(failed_resource_ids),
                unavailable_source_count=len(failed_resource_ids),
                rerank_strategy="global",
            )
        if tuple(dict.fromkeys(item.kb_id for item in raw_results)) != tuple(
            resource_id
            for resource_id in searched_resource_ids
            if resource_id not in failed_resource_ids
        ):
            raise ValueError("raw retrieval results must preserve governed resource order")
        budget = raw_results[0].budget
        if any(item.budget != budget for item in raw_results):
            raise ValueError("multi-KB retrieval budgets must resolve from one query")

        rankings: dict[str, list[EvidenceItem]] = {}
        unique_candidates: dict[tuple[str, ...], EvidenceItem] = {}
        protected: set[tuple[str, ...]] = set()
        for raw in raw_results:
            normalized_items = tuple(
                item.model_copy(
                    update={
                        "kb_id": item.kb_id or raw.kb_id,
                        "index_version": item.index_version or raw.pack.index_version,
                    }
                )
                for item in raw.pack.items
            )
            # Multiple exact document reads retain their own scope; ranking is still per KB.
            rankings.setdefault(raw.kb_id, []).extend(normalized_items)
            for item in normalized_items:
                identity = evidence_identity_key(
                    item,
                    require_lineage=require_knowledge_base_lineage,
                )
                unique_candidates.setdefault(identity, item)
                if identifier_match_fraction(query, item.text) > 0 or (
                    budget.preserves_all_table_facts and item.source_type == "table_fact"
                ):
                    protected.add(identity)

        _, global_top_n = self._multi_kb_profile.effective_limits(
            budget if self._policy is not None else None
        )
        if required_subjects:
            # Preserve evidence of each required subject from the authorized recall pool.
            anchors = _subject_evidence(
                list(unique_candidates.values()),
                required_subjects,
                min(budget.context_top_n, global_top_n - len(protected)),
            )
            protected.update(
                evidence_identity_key(item, require_lineage=require_knowledge_base_lineage)
                for item in anchors
            )
        rrf_started = time.monotonic()
        fused = reciprocal_rank_fusion(
            tuple((kb_id, tuple(items)) for kb_id, items in rankings.items()),
            max_items=max(global_top_n, len(protected)),
            require_lineage=require_knowledge_base_lineage,
            protected_identities=protected,
        )
        rrf_latency_ms = max(0, int((time.monotonic() - rrf_started) * 1000))
        dedup_started = time.monotonic()
        deduped: list[EvidenceItem] = []
        seen: set[tuple[str, ...]] = set()
        for item in fused:
            identity = evidence_identity_key(
                item,
                require_lineage=require_knowledge_base_lineage,
            )
            if identity not in seen:
                deduped.append(item)
                seen.add(identity)
        dedup_latency_ms = max(0, int((time.monotonic() - dedup_started) * 1000))

        rerank_result = self._rerank_with_trace(query, deduped)
        reranked = self._context_order(
            query,
            rerank_result.items,
            required_subjects,
            budget.context_top_n,
            rankings[raw_results[0].kb_id]
            if len(raw_results) == 1 and not raw_results[0].vector_only
            else (),
        )

        reranked = _cover_bound_documents(
            reranked, ((raw.kb_id, raw.metadata_filter) for raw in raw_results)
        )
        coverage_started = time.monotonic()
        selected = self._selector.for_context(reranked, budget)
        identifier_rows_completed = False
        if self._identifier_hybrid_enabled:
            completed = self._selector.with_complete_identifier_rows(
                query,
                list(unique_candidates.values()),
                selected,
                budget,
                max_tokens=max(budget.max_context_tokens, MAX_IDENTIFIER_CONTEXT_TOKENS),
            )
            identifier_rows_completed = len(completed.items) > len(selected.items)
            selected = completed
        table_context = self._global_table_start_context(
            selected.items, raw_results, required_subjects, budget.context_top_n
        )
        selected = self._selector.with_table_start_context(
            selected.items,
            table_context,
            max_items=budget.context_top_n,
            max_tokens=budget.max_context_tokens,
        )
        coverage_latency_ms = max(0, int((time.monotonic() - coverage_started) * 1000))

        packs = [item.pack for item in raw_results]
        selected_source_counts = Counter((item.kb_id, item.file_id) for item in selected.items)
        fingerprints = {pack.embedding_fingerprint for pack in packs if pack.embedding_fingerprint}
        packs_by_kb: dict[str, list[EvidencePack]] = {}
        for raw in raw_results:
            packs_by_kb.setdefault(raw.kb_id, []).append(raw.pack)
        hit_ids = [kb for kb in packs_by_kb if any(item.kb_id == kb for item in selected.items)]
        resource_traces = [
            ResourceRetrievalTraceV1(
                kb_id=kb,
                candidate_count=sum(len(pack.items) for pack in local_packs),
                dense_latency_ms=sum(pack.dense_latency_ms for pack in local_packs),
                lexical_latency_ms=sum(pack.lexical_latency_ms for pack in local_packs),
                hybrid_latency_ms=sum(pack.hybrid_latency_ms for pack in local_packs),
                total_latency_ms=sum(pack.retrieval_total_latency_ms for pack in local_packs),
            )
            for kb, local_packs in packs_by_kb.items()
        ]
        pack = EvidencePack(
            query=query,
            index_version=packs[0].index_version if len(packs) == 1 else None,
            items=selected.items,
            table_fact_hits=sum(pack.table_fact_hits for pack in packs),
            vector_hits=sum(pack.vector_hits for pack in packs),
            reranked=rerank_result.applied,
            detected_company=next(
                (pack.detected_company for pack in packs if pack.detected_company),
                None,
            ),
            candidate_k=sum(pack.candidate_k for pack in packs),
            retrieved_count=sum(len(pack.items) for pack in packs),
            rerank_top_n=global_top_n,
            rerank_input_count=len(deduped),
            rerank_output_count=len(reranked),
            context_default_top_n=budget.context_top_n,
            context_selected_count=len(selected.items),
            context_dropped_count=context_dropped_count(reranked, selected.items),
            context_tokens=selected.tokens,
            context_selection_mode=(
                "identifier_complete_rows"
                if identifier_rows_completed
                else f"global_{budget.selection_mode}"
            ),
            candidate_source_count=source_count(list(unique_candidates.values())),
            selected_source_count=len(selected_source_counts),
            max_chunks_per_source=max(selected_source_counts.values(), default=0),
            embedding_fingerprint=(next(iter(fingerprints)) if len(fingerprints) == 1 else ""),
            embedding_call_count=max(pack.embedding_call_count for pack in packs),
            embedding_latency_ms=max(pack.embedding_latency_ms for pack in packs),
            dense_latency_ms=sum(pack.dense_latency_ms for pack in packs),
            lexical_latency_ms=sum(pack.lexical_latency_ms for pack in packs),
            hybrid_latency_ms=sum(pack.hybrid_latency_ms for pack in packs),
            rerank_strategy="global",
            rerank_invocation_count=rerank_result.invocation_count,
            rerank_queue_wait_ms=rerank_result.queue_wait_ms,
            rerank_inference_ms=rerank_result.inference_ms,
            rrf_latency_ms=rrf_latency_ms,
            dedup_latency_ms=dedup_latency_ms,
            coverage_latency_ms=coverage_latency_ms,
            retrieval_total_latency_ms=max(0, int((time.monotonic() - started) * 1000)),
            resource_traces=resource_traces,
            searched_resource_ids=list(searched_resource_ids),
            hit_resource_ids=hit_ids,
            failed_resource_ids=list(failed_resource_ids),
            partial_result=bool(failed_resource_ids),
            unavailable_source_count=len(failed_resource_ids),
        )

        self._observe_result(pack)
        return pack

    def _observe_result(self, pack: EvidencePack) -> None:
        budget = self._budget_for_query(pack.query)
        attributes = {field: getattr(pack, field) for field in RETRIEVAL_RESULT_COUNTS}
        attributes.update(
            query_type=budget.query_type,
            context_selection_mode=pack.context_selection_mode,
            strategy=pack.rerank_strategy,
            selected_kb_count=len(pack.searched_resource_ids) or 1,
            candidate_source_count=pack.candidate_source_count,
            selected_source_count=pack.selected_source_count,
            rerank_calls=pack.rerank_invocation_count,
            rerank_applied=pack.reranked,
            rerank_configured=not isinstance(self._reranker, NoopReranker),
            rerank_queue_wait_ms=pack.rerank_queue_wait_ms,
            rerank_inference_ms=pack.rerank_inference_ms,
            protected_budget_expanded=pack.rerank_input_count > pack.rerank_top_n,
        )
        with observe_stage("retrieval.result", **attributes):
            pass

    def _context_order(
        self,
        query: str,
        items: list[EvidenceItem],
        subjects: tuple[str, ...],
        limit: int,
        recall: Sequence[EvidenceItem],
    ) -> list[EvidenceItem]:
        # Protect the planner's complementary pair only if both survived reranking.
        # Exact subjects, identifiers and bound files retain their higher priority.
        if (
            self._identifier_hybrid_enabled
            and limit >= 2
            and len(recall) >= 2
            and len(items) > limit
        ):
            a, b = recall[:2]
            if (
                a.source_type == b.source_type == "chunk"
                and a.kb_id == b.kb_id
                and complementary_term_hits(query, a.kb_id, a.text, b.text)
            ):
                pair = {evidence_identity_key(a), evidence_identity_key(b)}
                if pair.issubset(evidence_identity_key(i) for i in items):
                    items = sorted(items, key=lambda i: evidence_identity_key(i) not in pair)
        items = _prioritize_subject_evidence(items, subjects, limit)
        if self._identifier_hybrid_enabled:
            return prioritize_identifier_matches(query, items, text_of=lambda item: item.text)
        return items

    def _budget_for_query(self, query: str) -> RetrievalBudget:
        policy = self._policy or RetrievalPolicy(
            {},
            default_candidate_k=self._default_top_k,
            default_context_top_n=self._default_top_k,
            default_max_context_tokens=self._default_max_context_tokens,
        )
        return policy.for_query(query)

    def _rerank_with_trace(
        self, query: str, items: list[EvidenceItem], *, policy_bounded: bool = True
    ) -> RerankResult:
        trace_method = "rerank_candidates_with_trace" if policy_bounded else "rerank_with_trace"
        traced = getattr(self._reranker, trace_method, None)
        if callable(traced):
            return traced(query, items)
        started = time.monotonic()
        rerank_candidates = getattr(self._reranker, "rerank_candidates", None)
        reranked = (
            rerank_candidates(query, items)
            if policy_bounded and callable(rerank_candidates)
            else self._reranker.rerank(query, items)
        )
        applied = bool(items) and not isinstance(self._reranker, NoopReranker)
        return RerankResult(
            items=reranked,
            invocation_count=int(applied),
            inference_ms=max(0, int((time.monotonic() - started) * 1000)),
            applied=applied,
        )

    def _current_embedding_fingerprint(self) -> str:
        value = self._embedding_fingerprint
        return value() if callable(value) else value

    def _with_table_start_context(
        self,
        items: list[EvidenceItem],
        *,
        pinned_artifacts: ResolvedKnowledgeBaseRetrievalArtifacts | None,
        metadata_filter: dict[str, object] | None,
        max_items: int,
        max_tokens: int,
        scope_grant: AuthorizedScopeGrant | None,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        auth_session_id: str | None,
        identity_version: str | None,
        required_subjects: tuple[str, ...] = (),
    ) -> SelectionResult:
        context = self._load_table_start_context(
            items,
            pinned_artifacts=pinned_artifacts,
            metadata_filter=metadata_filter,
            scope_grant=scope_grant,
            source_bindings=source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
            section_anchors=_subject_evidence(items, required_subjects, max_items // 2),
        )
        return self._selector.with_table_start_context(
            items, context, max_items=max_items, max_tokens=max_tokens
        )

    def _global_table_start_context(
        self,
        items: list[EvidenceItem],
        raw_results: tuple[RawRetrievalResult, ...],
        required_subjects: tuple[str, ...],
        max_items: int,
    ) -> dict[tuple[str, ...], list[EvidenceItem]]:
        combined: dict[tuple[str, ...], list[EvidenceItem]] = {}
        anchors = _subject_evidence(items, required_subjects, max_items // 2)
        for raw in raw_results:
            local = self._load_table_start_context(
                [item for item in items if item.kb_id == raw.kb_id],
                pinned_artifacts=raw.pinned_artifacts,
                metadata_filter=raw.metadata_filter,
                scope_grant=raw.scope_grant,
                source_bindings=raw.source_bindings,
                auth_session_id=raw.auth_session_id,
                identity_version=raw.identity_version,
                section_anchors=[item for item in anchors if item.kb_id == raw.kb_id],
            )
            for key, rows in local.items():
                combined[(raw.kb_id, *key) if len(key) == 2 else key] = rows
        return combined

    def _load_table_start_context(
        self,
        items: list[EvidenceItem],
        *,
        pinned_artifacts: ResolvedKnowledgeBaseRetrievalArtifacts | None,
        metadata_filter: dict[str, object] | None,
        scope_grant: AuthorizedScopeGrant | None,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        auth_session_id: str | None,
        identity_version: str | None,
        section_anchors: list[EvidenceItem],
    ) -> dict[tuple[str, ...], list[EvidenceItem]]:
        context: dict[tuple[str, ...], list[EvidenceItem]] = {}
        needs_context = any(
            item.source_type == "chunk"
            and item.table_id
            and item.row_id
            and has_repeated_caption_headers(item.text)
            for item in items
        )
        section_anchors = [item for item in section_anchors if spreadsheet_section_anchor(item)]
        if pinned_artifacts is not None and (needs_context or section_anchors):
            if scope_grant is not None:
                # Reranking can be slow; reopen authorization before the added read.
                self.revalidate_snapshot_access(
                    stage="backend_read",
                    snapshot_refs=(pinned_artifacts.snapshot_ref,),
                    scope_grant=scope_grant,
                    source_bindings=source_bindings,
                    auth_session_id=auth_session_id or "",
                    identity_version=identity_version or "",
                )
            pinned = dict(
                index_binding=pinned_artifacts.document_index_binding,
                document_chunk_ids=pinned_artifacts.document_chunk_ids,
                snapshot_ref=pinned_artifacts.snapshot_ref,
                content_version_manifest=pinned_artifacts.content_version_manifest,
                metadata_filter=metadata_filter,
            )
            if needs_context:
                context.update(self._planner.table_start_context(items, **pinned))
            if section_anchors:
                context.update(self._planner.spreadsheet_section_context(section_anchors, **pinned))
        return context

    def _plan(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None,
        top_k: int,
        metadata_filter: dict[str, object] | None,
        pinned_artifacts: ResolvedKnowledgeBaseRetrievalArtifacts | None,
        request_context: RetrievalRequestContext | None = None,
    ) -> EvidencePack:
        if metadata_filter and "file_id_in" in metadata_filter:
            # Partition one KB's recall budget. Keep scalar filters on all backend reads.
            filters = dict(metadata_filter)
            documents = filters.pop("file_id_in")
            share, extra = divmod(top_k, len(documents))
            if not share:
                raise KnowledgeBaseSnapshotError(
                    "KNOWLEDGE_BASE_DOCUMENT_SCOPE_CARDINALITY_UNSUPPORTED"
                )
            context = request_context or self.prepare_request_context(query)
            packs = []
            for index, document_id in enumerate(documents):
                part = self._plan(
                    query,
                    kb_id,
                    company=company,
                    top_k=share + (index < extra),
                    metadata_filter=filters | {"file_id": document_id},
                    pinned_artifacts=pinned_artifacts,
                    request_context=context,
                )
                if (
                    part.partial_result
                    or part.failed_resource_ids
                    or packs
                    and part.index_version != packs[0].index_version
                ):
                    raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_DOCUMENT_SCOPE_VIOLATION")
                packs.append(part)
            items = [
                item
                for group in zip_longest(*(part.items for part in packs))
                for item in group
                if item is not None
            ][:top_k]
            return packs[0].model_copy(
                update={
                    "items": items,
                    "vector_hits": len(items),
                    "dense_latency_ms": sum(p.dense_latency_ms for p in packs),
                    "lexical_latency_ms": sum(p.lexical_latency_ms for p in packs),
                    "hybrid_latency_ms": sum(p.hybrid_latency_ms for p in packs),
                }
            )
        pinned_kwargs: dict[str, object] = {}
        if pinned_artifacts is not None:
            pinned_kwargs = {
                "index_binding": pinned_artifacts.document_index_binding,
                "document_chunk_ids": pinned_artifacts.document_chunk_ids,
                "table_facts": pinned_artifacts.table_facts,
                "snapshot_ref": pinned_artifacts.snapshot_ref,
                "content_version_manifest": pinned_artifacts.content_version_manifest,
            }
        if request_context is not None:
            pinned_kwargs["request_context"] = request_context
        if metadata_filter is None:
            return self._planner.plan(
                query,
                kb_id,
                company=company,
                top_k=top_k,
                **pinned_kwargs,
            )
        pack = self._planner.plan(
            query,
            kb_id,
            company=company,
            top_k=top_k,
            metadata_filter=metadata_filter,
            **pinned_kwargs,
        )
        document_id = metadata_filter.get("file_id")
        if document_id is not None and any(
            item.kb_id != kb_id or item.file_id != document_id for item in pack.items
        ):
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_DOCUMENT_SCOPE_VIOLATION")
        return pack

    def revalidate_snapshot_access(
        self,
        *,
        stage: KnowledgeBaseAccessStage,
        snapshot_refs: tuple[KnowledgeBaseSnapshotRef, ...],
        scope_grant: AuthorizedScopeGrant,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        auth_session_id: str,
        identity_version: str,
    ) -> None:
        """Re-open current authorization for one exact pinned target set."""

        kb_ids = tuple(item.kb_id for item in snapshot_refs)
        if (
            stage not in {"backend_read", "evidence_ingress", "delivery"}
            or not snapshot_refs
            or any(not kb_id for kb_id in kb_ids)
            or len(kb_ids) != len(set(kb_ids))
        ):
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_REALTIME_ACCESS_CONTEXT_UNAVAILABLE")
        ordered_refs = tuple(sorted(snapshot_refs, key=lambda item: item.kb_id))
        resolver = self._knowledge_base_artifact_resolver
        guard = self._knowledge_base_access_guard
        if resolver is None or guard is None:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_REALTIME_ACCESS_CONTEXT_UNAVAILABLE")
        targets: list[KnowledgeBaseAccessTarget] = []
        try:
            for snapshot_ref in ordered_refs:
                inspection = resolver.inspect_snapshot_document_lineage(snapshot_ref)
                matching_bindings = tuple(
                    item for item in source_bindings if item.kb_id == snapshot_ref.kb_id
                )
                if len(matching_bindings) != 1:
                    raise KnowledgeBaseSnapshotError(
                        "KNOWLEDGE_BASE_REALTIME_SOURCE_BINDING_INVALID"
                    )
                binding = matching_bindings[0]
                document_ids = tuple(
                    sorted(
                        {
                            item.document_id
                            for item in inspection.content_version_manifest
                            if item.enabled
                            and item.document_id not in snapshot_ref.excluded_document_ids
                        }
                    )
                )
                if snapshot_ref.excluded_document_ids and not document_ids:
                    raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_DOCUMENT_SCOPE_UNAVAILABLE")
                if binding.document_ids:
                    if not set(binding.document_ids).issubset(document_ids):
                        raise KnowledgeBaseSnapshotError(
                            "KNOWLEDGE_BASE_DOCUMENT_SCOPE_UNAVAILABLE"
                        )
                    document_ids = binding.document_ids
                targets.extend(
                    KnowledgeBaseAccessTarget(
                        kb_id=snapshot_ref.kb_id,
                        document_id=document_id,
                        source_id=binding.source_id,
                        row_policy_refs=scope_grant.row_policy_refs,
                        field_policy_refs=scope_grant.field_policy_refs,
                    )
                    for document_id in document_ids
                )
                if not document_ids:
                    targets.append(
                        KnowledgeBaseAccessTarget(
                            kb_id=snapshot_ref.kb_id,
                            document_id=None,
                            source_id=binding.source_id,
                            row_policy_refs=scope_grant.row_policy_refs,
                            field_policy_refs=scope_grant.field_policy_refs,
                        )
                    )
            guard.require_access(
                stage=stage,
                grant=scope_grant,
                actor_id=scope_grant.actor_id,
                auth_session_id=auth_session_id,
                identity_version=identity_version,
                targets=tuple(
                    sorted(
                        targets,
                        key=lambda item: (
                            item.kb_id,
                            item.document_id or "",
                            item.source_id,
                            item.row_policy_refs,
                            item.field_policy_refs,
                        ),
                    )
                ),
                source_bindings=source_bindings,
                checked_at=self._clock(),
            )
        except (KnowledgeBaseSnapshotError, KnowledgeBaseRealtimeAccessDenied):
            raise
        except Exception as exc:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE") from exc

    def _resolve_pinned_artifacts(
        self,
        kb_id: str,
        snapshot_ref: KnowledgeBaseSnapshotRef | None,
        *,
        scope_grant: AuthorizedScopeGrant | None,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        auth_session_id: str | None,
        identity_version: str | None,
    ) -> ResolvedKnowledgeBaseRetrievalArtifacts | None:
        if snapshot_ref is None:
            return None
        if snapshot_ref.kb_id != kb_id:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_KB_SCOPE_MISMATCH")
        resolver = self._knowledge_base_artifact_resolver
        if resolver is None:
            raise KnowledgeBaseSnapshotError(
                "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_RESOLVER_UNAVAILABLE"
            )
        guarded_context_supplied = any(
            value
            for value in (
                scope_grant is not None,
                bool(source_bindings),
                bool(auth_session_id),
                bool(identity_version),
            )
        )
        if self._require_knowledge_base_access_guard or guarded_context_supplied:
            if (
                scope_grant is None
                or not source_bindings
                or not auth_session_id
                or not identity_version
            ):
                raise KnowledgeBaseSnapshotError(
                    "KNOWLEDGE_BASE_REALTIME_ACCESS_CONTEXT_UNAVAILABLE"
                )
            self.revalidate_snapshot_access(
                stage="backend_read",
                snapshot_refs=(snapshot_ref,),
                scope_grant=scope_grant,
                source_bindings=source_bindings,
                auth_session_id=auth_session_id,
                identity_version=identity_version,
            )
        try:
            artifacts = resolver.resolve_knowledge_base_snapshot(snapshot_ref)
        except KnowledgeBaseSnapshotError:
            raise
        except Exception as exc:
            raise KnowledgeBaseSnapshotError(
                "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_UNAVAILABLE"
            ) from exc
        if artifacts.snapshot_ref != snapshot_ref:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_MISMATCH")
        return artifacts


def _subject_evidence(
    items: list[EvidenceItem], subjects: tuple[str, ...], limit: int
) -> list[EvidenceItem]:
    missing = set(subjects)
    matches = []
    for item in items:
        if not missing or len(matches) >= limit:
            break
        found = {subject for subject in missing if subject in item.text}
        if found:
            matches.append(item)
            missing.difference_update(found)
    return matches


def _prioritize_subject_evidence(
    items: list[EvidenceItem], subjects: tuple[str, ...], limit: int
) -> list[EvidenceItem]:
    anchors = _subject_evidence(items, subjects, limit)
    if not anchors:
        return items
    anchored = {id(item) for item in anchors}
    return anchors + [item for item in items if id(item) not in anchored]


def _cover_bound_documents(items, filters):
    """Reserve each explicitly bound document's best ranked hit before context truncation."""
    pending = {(kb, doc) for kb, where in filters for doc in (where or {}).get("file_id_in", ())}
    if not pending:
        return items
    first, rest = [], []
    for item in items:
        key = (item.kb_id, item.file_id)
        (first if key in pending else rest).append(item)
        pending.discard(key)
    return first + rest


def _with_authorized_document_filter(kb_id, metadata_filter, grant, bindings):
    """Enforce exact document scope before dense/lexical recall or reranker input."""
    if metadata_filter and "file_id_in" in metadata_filter:
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_DOCUMENT_SCOPE_CONFLICT")
    selected = tuple(b for b in bindings if b.kb_id == kb_id)
    if not selected:
        if grant is not None and grant.document_ids:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_DOCUMENT_SCOPE_UNAVAILABLE")
        return metadata_filter
    if len(selected) != 1:
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_REALTIME_SOURCE_BINDING_INVALID")
    documents = selected[0].document_ids
    if (
        grant is not None
        and grant.document_ids
        and (not documents or not set(documents).issubset(grant.document_ids))
    ):
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_DOCUMENT_SCOPE_UNAVAILABLE")
    if not documents:
        return metadata_filter
    result = dict(metadata_filter or {})
    if "file_id" in result and result["file_id"] not in documents:
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_DOCUMENT_SCOPE_CONFLICT")
    if "file_id" not in result:
        if len(documents) == 1:
            result["file_id"] = documents[0]
        elif len(documents) <= 16 and all(
            isinstance(doc, str) and doc.strip() for doc in documents
        ):
            result["file_id_in"] = documents
        else:
            raise KnowledgeBaseSnapshotError(
                "KNOWLEDGE_BASE_DOCUMENT_SCOPE_CARDINALITY_UNSUPPORTED"
            )
    return result


def _with_period_filter(
    metadata_filter: dict[str, object] | None,
    *,
    period_start: date | None,
    period_end: date | None,
) -> dict[str, object] | None:
    if period_start is None and period_end is None:
        return metadata_filter
    if period_start is None or period_end is None or period_end < period_start:
        raise ValueError("retrieval period must be a complete ordered range")
    merged = dict(metadata_filter or {})
    expected = {
        "start": period_start.isoformat(),
        "end": period_end.isoformat(),
    }
    existing = merged.get("document_date_range")
    if existing is not None and existing != expected:
        raise ValueError("retrieval period conflicts with metadata filter")
    merged["document_date_range"] = expected
    return merged
