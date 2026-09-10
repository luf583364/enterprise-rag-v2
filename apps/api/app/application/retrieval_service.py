"""Retrieval orchestration (P3): planner + optional rerank.

Thin: the planner does table-fact-first / vector-fallback; the service adds an
optional reranker (NoopReranker by default — the real cross-encoder is a config
seam). Kept separate from answering so retrieval can be evaluated on its own
(the experiment platform varies chunking/embedding/top_k/reranker here).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, Mapping

from app.application.artifact_resolver import (
    KnowledgeBaseSnapshotArtifactResolver,
    ResolvedKnowledgeBaseRetrievalArtifacts,
)
from app.application.knowledge_base_access_guard import (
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
from app.domain.retrieval.evidence import EvidencePack
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.retrieval.policy import RetrievalPolicy
from app.domain.retrieval.rerank import NoopReranker, Reranker
from app.domain.retrieval.selection import CoverageSelector, source_count
from app.domain.retrieval.identifiers import (
    MAX_IDENTIFIER_CONTEXT_TOKENS,
    prioritize_identifier_matches,
)


class RetrievalService:
    def __init__(
        self,
        planner: RetrievalPlanner,
        reranker: Reranker | None = None,
        default_top_k: int = 5,
        query_policy: Mapping[str, Any] | None = None,
        context_config: Mapping[str, Any] | None = None,
        min_evidence_score: float = 0.0,
        embedding_fingerprint: str = "",
        identifier_hybrid_enabled: bool = False,
        knowledge_base_artifact_resolver: KnowledgeBaseSnapshotArtifactResolver | None = None,
        knowledge_base_access_guard: KnowledgeBaseAccessGuard | None = None,
        require_knowledge_base_access_guard: bool = False,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._planner = planner
        self._reranker = reranker or NoopReranker()
        self._default_top_k = max(1, int(default_top_k))
        context = context_config or {}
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
        if self._require_knowledge_base_access_guard and (
            self._knowledge_base_artifact_resolver is None
            or self._knowledge_base_access_guard is None
        ):
            raise ValueError("pinned retrieval access guard dependencies are required")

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
    ) -> EvidencePack:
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
        if top_k is not None or self._policy is None:
            effective_top_k = self._default_top_k if top_k is None else max(1, int(top_k))
            pack = self._plan(
                query,
                kb_id,
                company=company,
                top_k=effective_top_k,
                metadata_filter=effective_metadata_filter,
                pinned_artifacts=pinned_artifacts,
            )
            reranked = self._reranker.rerank(query, pack.items)
            if self._identifier_hybrid_enabled:
                reranked = prioritize_identifier_matches(
                    query,
                    reranked,
                    text_of=lambda item: item.text,
                )
            pack.items = reranked
            pack.reranked = not isinstance(self._reranker, NoopReranker)
            pack.embedding_fingerprint = self._embedding_fingerprint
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
        )
        retrieved = list(pack.items)
        rerank_input = self._selector.for_rerank(retrieved, budget)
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
        rerank_candidates = getattr(self._reranker, "rerank_candidates", None)
        reranked = (
            rerank_candidates(query, rerank_input.items)
            if callable(rerank_candidates)
            else self._reranker.rerank(query, rerank_input.items)
        )
        if self._identifier_hybrid_enabled:
            reranked = prioritize_identifier_matches(
                query,
                reranked,
                text_of=lambda item: item.text,
            )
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
        pack.items = selected.items
        pack.reranked = not isinstance(self._reranker, NoopReranker)
        pack.candidate_k = budget.candidate_k
        pack.retrieved_count = len(retrieved)
        pack.rerank_top_n = budget.rerank_top_n
        pack.rerank_input_count = len(rerank_input.items)
        pack.rerank_output_count = len(reranked)
        pack.context_default_top_n = budget.context_top_n
        pack.context_selected_count = len(selected.items)
        pack.context_dropped_count = max(0, len(reranked) - len(selected.items))
        pack.context_tokens = selected.tokens
        pack.context_selection_mode = (
            "identifier_complete_rows" if identifier_rows_completed else budget.selection_mode
        )
        pack.candidate_source_count = source_count(retrieved)
        pack.selected_source_count = selected.source_count
        pack.max_chunks_per_source = selected.max_per_source
        pack.embedding_fingerprint = self._embedding_fingerprint
        return pack

    def _plan(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None,
        top_k: int,
        metadata_filter: dict[str, object] | None,
        pinned_artifacts: ResolvedKnowledgeBaseRetrievalArtifacts | None,
    ) -> EvidencePack:
        pinned_kwargs: dict[str, object] = {}
        if pinned_artifacts is not None:
            pinned_kwargs = {
                "index_binding": pinned_artifacts.document_index_binding,
                "document_chunk_ids": pinned_artifacts.document_chunk_ids,
                "table_facts": pinned_artifacts.table_facts,
                "snapshot_ref": pinned_artifacts.snapshot_ref,
                "content_version_manifest": pinned_artifacts.content_version_manifest,
            }
        if metadata_filter is None:
            return self._planner.plan(
                query,
                kb_id,
                company=company,
                top_k=top_k,
                **pinned_kwargs,
            )
        return self._planner.plan(
            query,
            kb_id,
            company=company,
            top_k=top_k,
            metadata_filter=metadata_filter,
            **pinned_kwargs,
        )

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
                        }
                    )
                )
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
