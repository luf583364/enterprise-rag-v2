"""Answer orchestration: retrieve -> ground -> generate, with refusal.

The synchronous `answer()` API remains for non-stream callers. Streaming chat
uses `stream_answer()` so model tokens can be forwarded as `answer_delta`
without waiting for a full completion first.
"""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from app.domain.network_policy.errors import EgressPolicyDenied
import logging
import re
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.application.query_routing.eligible_knowledge_base_resolver import MAX_RETRIEVAL_TARGETS
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.application.knowledge_base.retrieval_service import RawRetrievalResult, RetrievalService
from app.domain.context.assembly import (
    AtomicContextBlockV1,
    ContextAssemblyPlanV1,
    assemble_atomic_context,
)
from app.domain.generation.generator import ExtractiveGenerator, Generator
from app.domain.generation.grounded_prompt import build_grounded_prompt
from app.domain.evidence.rank_fusion import evidence_identity_key, reciprocal_rank_fusion
from app.domain.knowledge_base.snapshots import (
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.domain.knowledge_base.errors import (
    KnowledgeBaseRealtimeAccessDenied,
    KnowledgeBaseSnapshotError,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.retrieval.identifiers import (
    MAX_IDENTIFIER_CONTEXT_TOKENS,
    extract_identifiers,
    identifier_match_fraction,
)
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack, ResourceRetrievalTraceV1
from app.domain.retrieval.errors import RetrievalOperationalError
from app.domain.retrieval.request_context import RetrievalRequestContext
from app.domain.retrieval.snapshot_validation import (
    SnapshotEvidenceMismatch as SnapshotEvidenceMismatch,
    require_pack_matches_snapshot as _require_pack_matches_snapshot,
)
from app.domain.tokens.budget import (
    GenerationBudget,
    build_generation_budget,
    resolve_generation_budget_limits,
)
from app.domain.tokens.estimator import estimate_tokens

_DEFAULT_EVIDENCE_BUDGET_TOKENS = 16000
_MAX_RETRIEVAL_CONCURRENCY = 3
_PARTIAL_RESULT_LIMITATION = "部分知识源暂时不可用，回答基于当前可用资料。"
_PARTIAL_NO_EVIDENCE_MESSAGE = "部分知识源暂时不可用，暂时无法生成可靠回答。"
logger = logging.getLogger(__name__)


class AuthorizedResourceRetrievalError(RuntimeError):
    """Safe aggregate failure for one bounded multi-resource retrieval.

    The public string contains only a stable code. Resource identifiers and
    backend exception messages remain internal so an SSE error cannot leak
    physical topology, credentials, or provider response bodies.
    """

    code = "AUTHORIZED_RESOURCE_RETRIEVAL_UNAVAILABLE"

    def __init__(
        self,
        *,
        failed_resource_ids: tuple[str, ...],
        failure_types: tuple[str, ...],
    ) -> None:
        if not failed_resource_ids or len(failed_resource_ids) != len(failure_types):
            raise ValueError("resource retrieval failures must be non-empty and aligned")
        self.failed_resource_ids = failed_resource_ids
        self.failure_types = failure_types
        super().__init__(self.code)

    @property
    def failed_resource_count(self) -> int:
        return len(self.failed_resource_ids)


TargetRetrievalStatus = Literal["SUCCESS", "NO_HIT", "OPERATIONAL_FAILURE"]


@dataclass(frozen=True, slots=True)
class TargetRetrievalResult:
    """One request-local target outcome; never persisted or exposed directly."""

    kb_id: str
    snapshot_ref: KnowledgeBaseSnapshotRef | None
    release_id: str
    status: TargetRetrievalStatus
    retrieval_hits: int
    latency_ms: int
    pack: EvidencePack | None = None
    raw: RawRetrievalResult | None = None
    failure_class: str = ""
    error_code: str = ""


class AnswerResult(BaseModel):
    answer: str
    evidence: EvidencePack
    refused: bool = False
    usage: dict = Field(default_factory=dict)
    max_output_tokens: int = 0
    # This stays inside the application layer; it is deliberately not added to
    # the frozen SSE contract.  Callers use it to preserve a reviewable trace
    # when a model contradicts evidence that was actually retrieved.
    evidence_answer_conflict: bool = False
    context_assembly_plan: ContextAssemblyPlanV1 | None = Field(default=None, exclude=True)
    context_assembly_applied: bool = Field(default=False, exclude=True)
    context_assembly_fallback_reason: str = Field(default="", exclude=True)
    resource_routing_decision: Any | None = Field(default=None, exclude=True)


@dataclass
class AnswerStream:
    evidence: EvidencePack
    chunks: Iterator[str]
    refused: bool = False
    max_output_tokens: int = 0
    prompt_tokens_estimate: int = 0
    usage: dict = field(default_factory=dict)
    evidence_answer_conflict: bool = False
    context_assembly_plan: ContextAssemblyPlanV1 | None = None
    context_assembly_applied: bool = False
    context_assembly_fallback_reason: str = ""
    resource_routing_decision: Any | None = None


class AnswerService:
    def __init__(
        self,
        retrieval: RetrievalService,
        generator: Generator | None = None,
        *,
        generation_config: Mapping[str, Any] | None = None,
        context_config: Mapping[str, Any] | None = None,
        query_policy: Mapping[str, Any] | None = None,
        context_assembly_enabled: bool = False,
        knowledge_base_access_revalidator: Any | None = None,
        require_knowledge_base_access_revalidation: bool = False,
    ) -> None:
        self._retrieval = retrieval
        self._generator = generator or ExtractiveGenerator()
        self._generation_config = generation_config
        self._context_config = context_config
        self._query_policy = query_policy
        self._context_assembly_enabled = bool(context_assembly_enabled)
        self._knowledge_base_access_revalidator = knowledge_base_access_revalidator
        self._require_knowledge_base_access_revalidation = bool(
            require_knowledge_base_access_revalidation
        )
        if self._require_knowledge_base_access_revalidation and not callable(
            self._knowledge_base_access_revalidator
        ):
            raise ValueError("pinned multi-KB access revalidator is required")
        if self._context_assembly_enabled and (
            self._generation_config is None
            or self._context_config is None
            or self._query_policy is None
        ):
            raise ValueError(
                "context budget assembly requires generation, context, and query policy config"
            )

    def answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
        period_start: date | None = None,
        period_end: date | None = None,
        context_assembly_enabled: bool | None = None,
        observe_context_assembly: bool = False,
        current_query: str | None = None,
        resource_ids: tuple[str, ...] | None = None,
        knowledge_base_snapshot: AuthorizedKnowledgeBaseCatalogSnapshot | None = None,
        knowledge_base_scope_grant: AuthorizedScopeGrant | None = None,
        knowledge_base_source_bindings: tuple[KnowledgeBaseSourceBinding, ...] = (),
        knowledge_base_auth_session_id: str | None = None,
        knowledge_base_identity_version: str | None = None,
    ) -> AnswerResult:
        retrieved_pack = (
            self._retrieve_one(
                query,
                kb_id,
                company=company,
                period_start=period_start,
                period_end=period_end,
                snapshot_ref=_snapshot_ref_for_kb(knowledge_base_snapshot, kb_id),
                scope_grant=knowledge_base_scope_grant,
                source_bindings=knowledge_base_source_bindings,
                auth_session_id=knowledge_base_auth_session_id,
                identity_version=knowledge_base_identity_version,
            )
            if resource_ids is None
            else self._retrieve_resources(
                query,
                resource_ids,
                company=company,
                period_start=period_start,
                period_end=period_end,
                knowledge_base_snapshot=knowledge_base_snapshot,
                scope_grant=knowledge_base_scope_grant,
                source_bindings=knowledge_base_source_bindings,
                auth_session_id=knowledge_base_auth_session_id,
                identity_version=knowledge_base_identity_version,
            )
        )
        if not retrieved_pack.items:
            return AnswerResult(
                answer=(
                    _PARTIAL_NO_EVIDENCE_MESSAGE
                    if retrieved_pack.partial_result
                    else "未在知识库中找到相关信息。"
                ),
                evidence=retrieved_pack,
                refused=True,
            )
        prompt, pack, assembly_plan, assembly_applied, fallback_reason = self._prepare_prompt(
            query=query,
            query_type=query_type,
            period_start=period_start,
            period_end=period_end,
            pack=retrieved_pack,
            current_query=current_query,
            context_assembly_enabled=context_assembly_enabled,
            observe_context_assembly=observe_context_assembly,
        )
        budget = self._budget(query_type=query_type, prompt=prompt)
        usage: dict = {}
        try:
            text = _generate_text(
                self._generator,
                prompt,
                pack,
                budget=budget,
                usage_sink=usage,
            )
        except EgressPolicyDenied:
            raise
        except Exception:
            if context_assembly_enabled is not True or not assembly_applied:
                raise
            fallback_reason = "BUDGET_V1_GENERATION_FAILED"
            assembly_applied = False
            pack = retrieved_pack
            prompt = build_grounded_prompt(
                query_with_resolved_period(
                    query,
                    period_start=period_start,
                    period_end=period_end,
                ),
                pack,
                current_query=current_query,
            )
            budget = self._budget(query_type=query_type, prompt=prompt)
            usage.clear()
            usage["context_assembly_fallback_reason"] = fallback_reason
            text = _generate_text(
                self._generator,
                prompt,
                pack,
                budget=budget,
                usage_sink=usage,
            )
        evidence_answer_conflict = has_evidence_answer_conflict(text)
        answer = _evidence_fallback(pack) if evidence_answer_conflict else text
        if pack.partial_result:
            answer = f"{answer}\n\n{_PARTIAL_RESULT_LIMITATION}"
        return AnswerResult(
            answer=answer,
            evidence=pack,
            refused=False,
            usage=usage,
            max_output_tokens=budget.max_output_tokens if budget else 0,
            evidence_answer_conflict=evidence_answer_conflict,
            context_assembly_plan=assembly_plan,
            context_assembly_applied=assembly_applied,
            context_assembly_fallback_reason=fallback_reason,
        )

    def stream_answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
        period_start: date | None = None,
        period_end: date | None = None,
        context_assembly_enabled: bool | None = None,
        observe_context_assembly: bool = False,
        current_query: str | None = None,
        resource_ids: tuple[str, ...] | None = None,
        knowledge_base_snapshot: AuthorizedKnowledgeBaseCatalogSnapshot | None = None,
        knowledge_base_scope_grant: AuthorizedScopeGrant | None = None,
        knowledge_base_source_bindings: tuple[KnowledgeBaseSourceBinding, ...] = (),
        knowledge_base_auth_session_id: str | None = None,
        knowledge_base_identity_version: str | None = None,
    ) -> AnswerStream:
        retrieved_pack = (
            self._retrieve_one(
                query,
                kb_id,
                company=company,
                period_start=period_start,
                period_end=period_end,
                snapshot_ref=_snapshot_ref_for_kb(knowledge_base_snapshot, kb_id),
                scope_grant=knowledge_base_scope_grant,
                source_bindings=knowledge_base_source_bindings,
                auth_session_id=knowledge_base_auth_session_id,
                identity_version=knowledge_base_identity_version,
            )
            if resource_ids is None
            else self._retrieve_resources(
                query,
                resource_ids,
                company=company,
                period_start=period_start,
                period_end=period_end,
                knowledge_base_snapshot=knowledge_base_snapshot,
                scope_grant=knowledge_base_scope_grant,
                source_bindings=knowledge_base_source_bindings,
                auth_session_id=knowledge_base_auth_session_id,
                identity_version=knowledge_base_identity_version,
            )
        )
        if not retrieved_pack.items:
            return AnswerStream(
                evidence=retrieved_pack,
                chunks=iter(
                    [
                        _PARTIAL_NO_EVIDENCE_MESSAGE
                        if retrieved_pack.partial_result
                        else "未在知识库中找到相关信息。"
                    ]
                ),
                refused=True,
            )
        prompt, pack, assembly_plan, assembly_applied, fallback_reason = self._prepare_prompt(
            query=query,
            query_type=query_type,
            period_start=period_start,
            period_end=period_end,
            pack=retrieved_pack,
            current_query=current_query,
            context_assembly_enabled=context_assembly_enabled,
            observe_context_assembly=observe_context_assembly,
        )
        budget = self._budget(query_type=query_type, prompt=prompt)
        usage: dict = {}
        stream = AnswerStream(
            evidence=pack,
            chunks=iter(()),
            refused=False,
            max_output_tokens=budget.max_output_tokens if budget else 0,
            prompt_tokens_estimate=budget.prompt_tokens_estimate if budget else 0,
            usage=usage,
            context_assembly_plan=assembly_plan,
            context_assembly_applied=assembly_applied,
            context_assembly_fallback_reason=fallback_reason,
        )
        raw_chunks = _stream_generator_text(
            self._generator,
            prompt,
            pack,
            budget=budget,
            usage_sink=usage,
        )
        if context_assembly_enabled is True and assembly_applied:
            legacy_prompt = build_grounded_prompt(
                query_with_resolved_period(
                    query,
                    period_start=period_start,
                    period_end=period_end,
                ),
                retrieved_pack,
                current_query=current_query,
            )
            raw_chunks = _controlled_cutover_stream(
                stream=stream,
                budget_chunks=raw_chunks,
                generator=self._generator,
                legacy_prompt=legacy_prompt,
                legacy_pack=retrieved_pack,
                legacy_budget=self._budget(query_type=query_type, prompt=legacy_prompt),
                usage_sink=usage,
            )
        stream.chunks = _append_partial_result_limitation(
            _validated_stream(
                raw_chunks,
                stream.evidence,
                stream,
            ),
            partial_result=pack.partial_result,
        )
        return stream

    def _retrieve_one(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None,
        period_start: date | None,
        period_end: date | None,
        snapshot_ref: KnowledgeBaseSnapshotRef | None,
        scope_grant: AuthorizedScopeGrant | None,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        auth_session_id: str | None,
        identity_version: str | None,
        request_context: RetrievalRequestContext | None = None,
    ) -> EvidencePack:
        kwargs: dict[str, Any] = {
            "company": company,
            "period_start": period_start,
            "period_end": period_end,
        }
        # Keep the legacy RetrievalService protocol byte-for-byte compatible
        # when pinning is absent. The new keyword is authoritative only on the
        # snapshot path; passing a meaningless None would break older bounded
        # adapters and test fakes without adding a safety guarantee.
        if snapshot_ref is not None:
            kwargs["snapshot_ref"] = snapshot_ref
            kwargs["scope_grant"] = scope_grant
            kwargs["source_bindings"] = source_bindings
            kwargs["auth_session_id"] = auth_session_id
            kwargs["identity_version"] = identity_version
        if request_context is not None:
            kwargs["request_context"] = request_context
        return self._retrieval.retrieve(query, kb_id, **kwargs)

    def _retrieve_resources(
        self,
        query: str,
        resource_ids: tuple[str, ...],
        *,
        company: str | None,
        period_start: date | None,
        period_end: date | None,
        knowledge_base_snapshot: AuthorizedKnowledgeBaseCatalogSnapshot | None,
        scope_grant: AuthorizedScopeGrant | None,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        auth_session_id: str | None,
        identity_version: str | None,
    ) -> EvidencePack:
        retrieval_started = time.monotonic()
        requested = tuple(item.strip() for item in resource_ids if item.strip())
        normalized = (
            requested if knowledge_base_snapshot is not None else tuple(dict.fromkeys(requested))
        )
        snapshot_refs = (
            {item.kb_id: item for item in knowledge_base_snapshot.knowledge_bases}
            if knowledge_base_snapshot is not None
            else {}
        )
        outside_snapshot = tuple(item for item in normalized if item not in snapshot_refs)
        if knowledge_base_snapshot is not None and outside_snapshot:
            raise AuthorizedResourceRetrievalError(
                failed_resource_ids=outside_snapshot,
                failure_types=tuple("SnapshotScopeViolation" for _ in outside_snapshot),
            )
        if knowledge_base_snapshot is not None and (
            not normalized
            or len(normalized) > MAX_RETRIEVAL_TARGETS
            or len(normalized) != len(requested)
            or len(normalized) != len(set(normalized))
        ):
            raise AuthorizedResourceRetrievalError(
                failed_resource_ids=normalized or ("invalid-targets",),
                failure_types=tuple(
                    "ResourceLimitViolation" for _ in (normalized or ("invalid-targets",))
                ),
            )
        self._revalidate_snapshot_access(
            stage="backend_read",
            snapshot_refs=tuple(
                snapshot_refs[item] for item in normalized if item in snapshot_refs
            ),
            scope_grant=scope_grant,
            source_bindings=source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
        )
        prepare_context = getattr(self._retrieval, "prepare_request_context", None)
        request_context = prepare_context(query) if callable(prepare_context) else None
        use_global_rerank = (
            len(normalized) > 1
            and getattr(self._retrieval, "multi_kb_rerank_strategy", "per_resource") == "global"
        )
        results: list[TargetRetrievalResult] = []
        if normalized:
            with ThreadPoolExecutor(
                max_workers=min(_MAX_RETRIEVAL_CONCURRENCY, len(normalized)),
                thread_name_prefix="kb-retrieval",
            ) as executor:
                tasks = tuple(
                    (
                        resource_id,
                        snapshot_refs.get(resource_id),
                        executor.submit(
                            copy_context().run,
                            self._retrieve_target,
                            query,
                            resource_id,
                            company=company,
                            period_start=period_start,
                            period_end=period_end,
                            snapshot_ref=snapshot_refs.get(resource_id),
                            scope_grant=scope_grant,
                            source_bindings=source_bindings,
                            auth_session_id=auth_session_id,
                            identity_version=identity_version,
                            request_context=request_context,
                            raw_recall=use_global_rerank,
                        ),
                    )
                    for resource_id in normalized
                )
                # Consume futures in governed route order. Completion timing
                # must never become an Evidence or Citation tie-break.
                for resource_id, _snapshot_ref, future in tasks:
                    try:
                        results.append(future.result())
                    except KnowledgeBaseRealtimeAccessDenied:
                        raise
                    except KnowledgeBaseSnapshotError as exc:
                        raise AuthorizedResourceRetrievalError(
                            failed_resource_ids=(resource_id,),
                            failure_types=(type(exc).__name__,),
                        ) from exc
                    except EgressPolicyDenied:
                        raise
                    except Exception as exc:
                        failure_type = type(exc).__name__
                        logger.warning(
                            "authorized resource retrieval aborted error_type=%s",
                            failure_type,
                        )
                        raise AuthorizedResourceRetrievalError(
                            failed_resource_ids=(resource_id,),
                            failure_types=(failure_type,),
                        ) from exc
        successful = tuple(result for result in results if result.status != "OPERATIONAL_FAILURE")
        failed = tuple(result for result in results if result.status == "OPERATIONAL_FAILURE")
        if failed and not successful:
            raise AuthorizedResourceRetrievalError(
                failed_resource_ids=tuple(result.kb_id for result in failed),
                failure_types=tuple(result.failure_class for result in failed),
            )
        failed_ids = tuple(result.kb_id for result in failed)
        # Revocation must stop before RRF/dedup or any model sees candidates.
        self._revalidate_snapshot_access(
            stage="evidence_ingress",
            snapshot_refs=tuple(
                snapshot_refs[item] for item in normalized if item in snapshot_refs
            ),
            scope_grant=scope_grant,
            source_bindings=source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
        )
        if use_global_rerank:
            raw_results = tuple(result.raw for result in successful if result.raw is not None)
            pack = self._retrieval.finalize_multi_kb(
                query,
                raw_results,
                searched_resource_ids=normalized,
                failed_resource_ids=failed_ids,
                require_knowledge_base_lineage=knowledge_base_snapshot is not None,
            )
        else:
            packs = tuple(
                (result.kb_id, result.pack)
                for result in successful
                if result.status == "SUCCESS" and result.pack is not None
            )
            pack = merge_evidence_packs(
                query,
                packs,
                searched_resource_ids=normalized,
                failed_resource_ids=failed_ids,
                require_knowledge_base_lineage=knowledge_base_snapshot is not None,
            )
            pack.embedding_call_count = (
                request_context.embedding_call_count if request_context is not None else 0
            )
            pack.embedding_latency_ms = (
                request_context.embedding_latency_ms if request_context is not None else 0
            )
        if use_global_rerank:
            # Coverage may restore bounded table-start rows through a guarded
            # backend read, so re-open ingress once more before Evidence exits.
            self._revalidate_snapshot_access(
                stage="evidence_ingress",
                snapshot_refs=tuple(
                    snapshot_refs[item] for item in normalized if item in snapshot_refs
                ),
                scope_grant=scope_grant,
                source_bindings=source_bindings,
                auth_session_id=auth_session_id,
                identity_version=identity_version,
            )
        pack.retrieval_total_latency_ms = max(0, int((time.monotonic() - retrieval_started) * 1000))
        return pack

    def _retrieve_target(
        self,
        query: str,
        kb_id: str,
        **kwargs: Any,
    ) -> TargetRetrievalResult:
        started = time.monotonic()
        snapshot_ref = kwargs.get("snapshot_ref")
        raw_recall = bool(kwargs.pop("raw_recall", False))
        request_context = kwargs.pop("request_context", None)
        try:
            raw = (
                self._retrieval.retrieve_raw(
                    query,
                    kb_id,
                    request_context=request_context,
                    **kwargs,
                )
                if raw_recall
                else None
            )
            pack = (
                raw.pack
                if raw is not None
                else self._retrieve_one(
                    query,
                    kb_id,
                    request_context=request_context,
                    **kwargs,
                )
            )
            if snapshot_ref is not None:
                _require_pack_matches_snapshot(pack, snapshot_ref)
            return TargetRetrievalResult(
                kb_id=kb_id,
                snapshot_ref=snapshot_ref,
                release_id=snapshot_ref.release_id if snapshot_ref is not None else "",
                status="SUCCESS" if pack.items else "NO_HIT",
                retrieval_hits=len(pack.items),
                latency_ms=max(0, int((time.monotonic() - started) * 1000)),
                pack=pack,
                raw=raw,
            )
        except TimeoutError:
            return TargetRetrievalResult(
                kb_id=kb_id,
                snapshot_ref=snapshot_ref,
                release_id=snapshot_ref.release_id if snapshot_ref is not None else "",
                status="OPERATIONAL_FAILURE",
                retrieval_hits=0,
                latency_ms=max(0, int((time.monotonic() - started) * 1000)),
                failure_class="TimeoutError",
                error_code="RETRIEVAL_TIMEOUT",
            )
        except RetrievalOperationalError as exc:
            return TargetRetrievalResult(
                kb_id=kb_id,
                snapshot_ref=snapshot_ref,
                release_id=snapshot_ref.release_id if snapshot_ref is not None else "",
                status="OPERATIONAL_FAILURE",
                retrieval_hits=0,
                latency_ms=max(0, int((time.monotonic() - started) * 1000)),
                failure_class=type(exc).__name__,
                error_code=exc.code,
            )

    def _revalidate_snapshot_access(
        self,
        *,
        stage: Literal["backend_read", "evidence_ingress"],
        snapshot_refs: tuple[KnowledgeBaseSnapshotRef, ...],
        scope_grant: AuthorizedScopeGrant | None,
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        auth_session_id: str | None,
        identity_version: str | None,
    ) -> None:
        if not snapshot_refs:
            return
        context_complete = bool(
            scope_grant is not None and source_bindings and auth_session_id and identity_version
        )
        if self._require_knowledge_base_access_revalidation and not context_complete:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_REALTIME_ACCESS_CONTEXT_UNAVAILABLE")
        revalidator = self._knowledge_base_access_revalidator
        if not context_complete or not callable(revalidator):
            return
        revalidator(
            stage=stage,
            snapshot_refs=snapshot_refs,
            scope_grant=scope_grant,
            source_bindings=source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
        )

    def _prepare_prompt(
        self,
        *,
        query: str,
        query_type: str,
        period_start: date | None,
        period_end: date | None,
        pack: EvidencePack,
        current_query: str | None,
        context_assembly_enabled: bool | None,
        observe_context_assembly: bool,
    ) -> tuple[str, EvidencePack, ContextAssemblyPlanV1 | None, bool, str]:
        resolved_query = query_with_resolved_period(
            query,
            period_start=period_start,
            period_end=period_end,
        )
        apply_assembly = (
            self._context_assembly_enabled
            if context_assembly_enabled is None
            else context_assembly_enabled
        )
        if not apply_assembly and not observe_context_assembly:
            return (
                build_grounded_prompt(resolved_query, pack, current_query=current_query),
                pack,
                None,
                False,
                "",
            )

        try:
            assert self._generation_config is not None
            assert self._context_config is not None
            assert self._query_policy is not None
            limits = resolve_generation_budget_limits(
                query_type=query_type,
                query_policy=self._query_policy,
                generation=self._generation_config,
                context=self._context_config,
            )
            empty_pack = pack.model_copy(update={"items": []})
            mandatory_prompt_tokens = estimate_tokens(
                build_grounded_prompt(resolved_query, empty_pack, current_query=current_query)
            )
            output_reserve = min(limits.desired_output_tokens, limits.hard_max_tokens)
            available_for_evidence = max(
                0,
                limits.model_context_limit_tokens
                - limits.safety_margin_tokens
                - output_reserve
                - mandatory_prompt_tokens,
            )
            configured_budget = _configured_evidence_budget(
                query_type=query_type,
                query_policy=self._query_policy,
                context=self._context_config,
            )
            if extract_identifiers(resolved_query):
                configured_budget = max(
                    configured_budget,
                    MAX_IDENTIFIER_CONTEXT_TOKENS,
                )
            evidence_budget = min(configured_budget, available_for_evidence)
            blocks = [
                AtomicContextBlockV1(
                    block_id=f"evidence:{index}",
                    token_count=estimate_tokens(f"[{index + 1}] {item.text}"),
                    priority=len(pack.items) - index,
                    ordinal=index,
                    required=index == 0,
                )
                for index, item in enumerate(pack.items)
            ]
            plan = assemble_atomic_context(
                stage="analysis_evidence",
                budget_tokens=evidence_budget,
                blocks=blocks,
            )
            selected_ids = set(plan.selected_block_ids)
            selected_items = [
                item for index, item in enumerate(pack.items) if f"evidence:{index}" in selected_ids
            ]
            selected_pack = pack.model_copy(
                update={
                    "items": selected_items,
                    "context_selected_count": len(selected_items),
                    "context_dropped_count": len(pack.items) - len(selected_items),
                    "context_tokens": plan.selected_tokens,
                    "context_selection_mode": "atomic_budget_v1",
                }
            )
        except EgressPolicyDenied:
            raise
        except Exception:
            if context_assembly_enabled is None:
                raise
            return (
                build_grounded_prompt(resolved_query, pack, current_query=current_query),
                pack,
                None,
                False,
                "BUDGET_V1_ASSEMBLY_FAILED",
            )
        if not apply_assembly:
            return (
                build_grounded_prompt(resolved_query, pack, current_query=current_query),
                pack,
                plan,
                False,
                "",
            )
        return (
            build_grounded_prompt(resolved_query, selected_pack, current_query=current_query),
            selected_pack,
            plan,
            True,
            "",
        )

    def _budget(self, *, query_type: str, prompt: str) -> GenerationBudget | None:
        if (
            self._generation_config is None
            or self._context_config is None
            or self._query_policy is None
        ):
            return None
        return build_generation_budget(
            query_type=query_type,
            prompt=prompt,
            query_policy=self._query_policy,
            generation=self._generation_config,
            context=self._context_config,
        )


def _snapshot_ref_for_kb(
    snapshot: AuthorizedKnowledgeBaseCatalogSnapshot | None,
    kb_id: str,
) -> KnowledgeBaseSnapshotRef | None:
    if snapshot is None:
        return None
    matches = tuple(item for item in snapshot.knowledge_bases if item.kb_id == kb_id)
    if len(matches) != 1:
        raise AuthorizedResourceRetrievalError(
            failed_resource_ids=(kb_id,),
            failure_types=("SnapshotScopeViolation",),
        )
    return matches[0]


def merge_evidence_packs(
    query: str,
    resource_packs: tuple[tuple[str, EvidencePack], ...],
    *,
    searched_resource_ids: tuple[str, ...] | None = None,
    failed_resource_ids: tuple[str, ...] = (),
    max_items: int = 20,
    require_knowledge_base_lineage: bool = False,
) -> EvidencePack:
    """Merge bounded per-resource retrievals without losing provenance."""

    if max_items <= 0:
        raise ValueError("max_items must be positive")
    resource_rankings: list[tuple[str, tuple[EvidenceItem, ...]]] = []
    for resource_id, pack in resource_packs:
        normalized_items: list[EvidenceItem] = []
        for item in pack.items:
            normalized = item.model_copy(
                update={
                    "kb_id": item.kb_id or resource_id,
                    "index_version": item.index_version or pack.index_version,
                }
            )
            normalized_items.append(normalized)
        resource_rankings.append((resource_id, tuple(normalized_items)))
    dedup_started = time.monotonic()
    unique_items: dict[tuple[str, ...], EvidenceItem] = {}
    protected_identities: set[tuple[str, ...]] = set()
    for _, ranked_items in resource_rankings:
        for item in ranked_items:
            identity = evidence_identity_key(
                item,
                require_lineage=require_knowledge_base_lineage,
            )
            unique_items.setdefault(identity, item)
            if identifier_match_fraction(query, item.text) > 0:
                protected_identities.add(identity)
    dedup_latency_ms = max(0, int((time.monotonic() - dedup_started) * 1000))
    # Upstream identifier retrieval is already bounded per KB. Protected rows
    # sit outside semantic quotas and therefore expand the effective context
    # just enough to keep every governed exact match.
    effective_max_items = max(max_items, len(protected_identities))
    rrf_started = time.monotonic()
    items = (
        reciprocal_rank_fusion(
            tuple(resource_rankings),
            max_items=effective_max_items,
            require_lineage=require_knowledge_base_lineage,
            protected_identities=protected_identities,
        )
        if resource_rankings
        else []
    )
    rrf_latency_ms = max(0, int((time.monotonic() - rrf_started) * 1000))
    selected_source_counts = Counter((item.kb_id, item.file_id) for item in items)
    searched_ids = list(
        searched_resource_ids
        if searched_resource_ids is not None
        else (resource_id for resource_id, _ in resource_packs)
    )
    searched_ids.extend(
        resource_id for resource_id in failed_resource_ids if resource_id not in searched_ids
    )
    hit_ids = [
        resource_id
        for resource_id, _ in resource_packs
        if any(item.kb_id == resource_id for item in items)
    ]
    packs = [pack for _, pack in resource_packs]
    fingerprints = {pack.embedding_fingerprint for pack in packs if pack.embedding_fingerprint}
    return EvidencePack(
        query=query,
        index_version=packs[0].index_version if len(packs) == 1 else None,
        items=items,
        table_fact_hits=sum(pack.table_fact_hits for pack in packs),
        vector_hits=sum(pack.vector_hits for pack in packs),
        reranked=any(pack.reranked for pack in packs),
        detected_company=next(
            (pack.detected_company for pack in packs if pack.detected_company),
            None,
        ),
        candidate_k=sum(pack.candidate_k for pack in packs),
        retrieved_count=sum(pack.retrieved_count for pack in packs),
        rerank_top_n=sum(pack.rerank_top_n for pack in packs),
        rerank_input_count=sum(pack.rerank_input_count for pack in packs),
        rerank_output_count=sum(pack.rerank_output_count for pack in packs),
        context_default_top_n=sum(pack.context_default_top_n for pack in packs),
        context_selected_count=len(items),
        context_dropped_count=sum(pack.context_dropped_count for pack in packs)
        + max(0, len(unique_items) - len(items)),
        context_tokens=sum(estimate_tokens(item.text) for item in items),
        context_selection_mode=(
            "multi_resource"
            if len(packs) > 1
            else (packs[0].context_selection_mode if packs else "")
        ),
        candidate_source_count=sum(pack.candidate_source_count for pack in packs),
        selected_source_count=len(selected_source_counts),
        max_chunks_per_source=max(selected_source_counts.values(), default=0),
        embedding_fingerprint=next(iter(fingerprints)) if len(fingerprints) == 1 else "",
        embedding_call_count=max((pack.embedding_call_count for pack in packs), default=0),
        embedding_latency_ms=max((pack.embedding_latency_ms for pack in packs), default=0),
        dense_latency_ms=sum(pack.dense_latency_ms for pack in packs),
        lexical_latency_ms=sum(pack.lexical_latency_ms for pack in packs),
        hybrid_latency_ms=sum(pack.hybrid_latency_ms for pack in packs),
        rerank_strategy="per_resource" if packs else "none",
        rerank_invocation_count=sum(pack.rerank_invocation_count for pack in packs),
        rerank_queue_wait_ms=sum(pack.rerank_queue_wait_ms for pack in packs),
        rerank_inference_ms=sum(pack.rerank_inference_ms for pack in packs),
        rrf_latency_ms=rrf_latency_ms,
        dedup_latency_ms=dedup_latency_ms,
        coverage_latency_ms=sum(pack.coverage_latency_ms for pack in packs),
        resource_traces=[
            ResourceRetrievalTraceV1(
                kb_id=resource_id,
                candidate_count=pack.retrieved_count,
                dense_latency_ms=pack.dense_latency_ms,
                lexical_latency_ms=pack.lexical_latency_ms,
                hybrid_latency_ms=pack.hybrid_latency_ms,
                total_latency_ms=pack.retrieval_total_latency_ms,
            )
            for resource_id, pack in resource_packs
        ],
        searched_resource_ids=searched_ids,
        hit_resource_ids=hit_ids,
        failed_resource_ids=list(failed_resource_ids),
        partial_result=bool(failed_resource_ids),
        unavailable_source_count=len(failed_resource_ids),
    )


def _configured_evidence_budget(
    *,
    query_type: str,
    query_policy: Mapping[str, Any],
    context: Mapping[str, Any],
) -> int:
    policy = query_policy.get(query_type)
    policy_mapping = policy if isinstance(policy, Mapping) else {}
    value = policy_mapping.get(
        "max_context_tokens",
        context.get("max_context_tokens", _DEFAULT_EVIDENCE_BUDGET_TOKENS),
    )
    if isinstance(value, bool):
        return _DEFAULT_EVIDENCE_BUDGET_TOKENS
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return _DEFAULT_EVIDENCE_BUDGET_TOKENS
    return parsed if parsed > 0 else _DEFAULT_EVIDENCE_BUDGET_TOKENS


def query_with_resolved_period(
    query: str,
    *,
    period_start: date | None,
    period_end: date | None,
) -> str:
    """Expose the governed date resolution to generation without rewriting retrieval."""

    if period_start is None and period_end is None:
        return query
    if period_start is None or period_end is None or period_end < period_start:
        raise ValueError("answer period must be a complete ordered range")
    if period_start == period_end:
        resolved = period_start.isoformat()
    else:
        resolved = f"{period_start.isoformat()} 至 {period_end.isoformat()}"
    return f"{query}\n系统已解析的时间范围：{resolved}。回答中的相对日期必须以此范围为准。"


def _generate_text(
    generator: Generator,
    prompt: str,
    pack: EvidencePack,
    *,
    budget: GenerationBudget | None,
    usage_sink: dict,
) -> str:
    if budget is None:
        return generator.generate(prompt, pack)
    try:
        return generator.generate(
            prompt,
            pack,
            max_tokens=budget.max_output_tokens,
            usage_sink=usage_sink,
        )
    except TypeError:
        return generator.generate(prompt, pack)


def _stream_generator_text(
    generator: Generator,
    prompt: str,
    pack: EvidencePack,
    *,
    budget: GenerationBudget | None,
    usage_sink: dict,
) -> Iterator[str]:
    stream_generate = getattr(generator, "stream_generate", None)
    if callable(stream_generate):
        if budget is None:
            yield from stream_generate(prompt, pack)
            return
        try:
            # Preserve the original public sink identity for provider adapters
            # and existing callers; continuation attempts use a separate sink
            # and are merged into this one afterwards.
            first_usage = usage_sink
            first_chunks: list[str] = []
            for chunk in stream_generate(
                prompt,
                pack,
                max_tokens=budget.max_output_tokens,
                usage_sink=first_usage,
            ):
                if not chunk:
                    continue
                text = str(chunk)
                first_chunks.append(text)
                yield text
            if not _is_length_finish(first_usage):
                return
            if budget.continuation_output_tokens > 0:
                continuation_usage: dict = {}
                continuation_chunks = [
                    str(chunk)
                    for chunk in stream_generate(
                        _continuation_prompt(prompt, "".join(first_chunks)),
                        pack,
                        max_tokens=budget.continuation_output_tokens,
                        usage_sink=continuation_usage,
                    )
                    if chunk
                ]
                usage_sink["initial_finish_reason"] = "length"
                usage_sink["continuation_count"] = 1
                _merge_generation_usage(usage_sink, continuation_usage)
                if continuation_chunks:
                    yield "\n"
                    yield from continuation_chunks
                if _is_length_finish(continuation_usage):
                    usage_sink["truncation_unresolved"] = True
                    yield _truncation_notice()
            else:
                usage_sink["truncation_unresolved"] = True
                yield _truncation_notice()
            return
        except TypeError:
            yield from stream_generate(prompt, pack)
        return
    yield from _chunk_text(
        _generate_text(generator, prompt, pack, budget=budget, usage_sink=usage_sink)
    )


def _continuation_prompt(prompt: str, partial_answer: str) -> str:
    bounded_partial = partial_answer[-12000:]
    return (
        f"{prompt}\n\n"
        "上一段回答因输出长度上限中止。请只续写尚未完成的内容，不要重复已经给出的段落，"
        "并确保最终结论完整。\n"
        f"上一段回答末尾：\n{bounded_partial}\n"
        "续写："
    )


def _is_length_finish(usage: Mapping[str, Any]) -> bool:
    return str(usage.get("finish_reason") or "").lower() in {
        "length",
        "max_tokens",
    }


def _truncation_notice() -> str:
    return "\n\n（回答已达到系统安全输出上限，仍有未展开内容；请缩小分析范围或继续追问。）"


def _merge_generation_usage(target: dict, update: Mapping[str, Any]) -> None:
    for key in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
        value = update.get(key)
        if isinstance(value, bool):
            continue
        try:
            parsed = int(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if parsed >= 0:
            target[key] = int(target.get(key) or 0) + parsed
    for key in ("finish_reason", "model"):
        value = update.get(key)
        if isinstance(value, str) and value:
            target[key] = value


def _chunk_text(text: str, *, chunk_size: int = 64) -> Iterator[str]:
    for start in range(0, len(text), chunk_size):
        yield text[start : start + chunk_size]


# A model may ignore the grounded prompt and declare that no information was
# found even though retrieval produced evidence.  Those phrases are a direct
# contradiction, not a legitimate refusal.  Detecting this deterministic class
# of error prevents the UI from showing a false negative while retaining the
# cited evidence for review.
_EVIDENCE_ANSWER_CONFLICT_RE = re.compile(
    r"^\s*(?:抱歉[，,：:\s]*)?(?:"
    r"未在知识库中找到|"
    r"知识库中(?:没有|未找到)(?:相关|对应)|"
    r"未找到(?:相关|对应)(?:信息|内容)|"
    r"无法(?:从|依据).{0,24}(?:知识库|资料|证据).{0,24}(?:回答|确定|提供)"
    r")"
)


def has_evidence_answer_conflict(text: str) -> bool:
    return bool(_EVIDENCE_ANSWER_CONFLICT_RE.search(text.replace("\n", "")))


def _evidence_fallback(pack: EvidencePack) -> str:
    identifiers = extract_identifiers(pack.query)
    matching = [item for item in pack.items if identifier_match_fraction(pack.query, item.text) > 0]
    if identifiers and matching:
        labels = "、".join(identifiers)
        excerpts = [_bounded_identifier_excerpt(item.text, identifiers) for item in matching[:2]]
        excerpts = [excerpt for excerpt in excerpts if excerpt]
        suffix = "\n" + "\n".join(f"- {excerpt}" for excerpt in excerpts) if excerpts else ""
        return (
            f"自动生成结果与知识库证据不一致，暂时不能给出可靠结论。"
            f"以下是与 {labels} 直接匹配的核对片段：{suffix}"
        )
    if pack.items:
        excerpt = _bounded_identifier_excerpt(pack.items[0].text, ())
        return (
            "检索到了相关资料，但自动生成结果与知识库证据不一致，暂时不能可靠作答。"
            f"以下仅展示最相关的核对片段：\n- {excerpt}"
        )
    return "自动生成结果与知识库证据不一致，暂时不能可靠作答。"


def _bounded_identifier_excerpt(
    text: str, identifiers: tuple[str, ...], *, max_chars: int = 240
) -> str:
    compact = " ".join(str(text).split())
    if not compact:
        return ""
    normalized = compact.upper()
    positions = [normalized.find(identifier) for identifier in identifiers]
    positions = [position for position in positions if position >= 0]
    start = max(0, min(positions, default=0) - 40)
    excerpt = compact[start : start + max_chars]
    if start > 0:
        excerpt = "…" + excerpt
    if start + max_chars < len(compact):
        excerpt += "…"
    return excerpt


def _controlled_cutover_stream(
    *,
    stream: AnswerStream,
    budget_chunks: Iterator[str],
    generator: Generator,
    legacy_prompt: str,
    legacy_pack: EvidencePack,
    legacy_budget: GenerationBudget | None,
    usage_sink: dict,
) -> Iterator[str]:
    """Run budget-v1 behind the existing buffer and fail back to Legacy."""

    try:
        yield from budget_chunks
    except EgressPolicyDenied:
        raise
    except Exception:
        stream.evidence = legacy_pack
        stream.context_assembly_applied = False
        stream.context_assembly_fallback_reason = "BUDGET_V1_GENERATION_FAILED"
        usage_sink.clear()
        usage_sink["context_assembly_fallback_reason"] = stream.context_assembly_fallback_reason
        yield from _stream_generator_text(
            generator,
            legacy_prompt,
            legacy_pack,
            budget=legacy_budget,
            usage_sink=usage_sink,
        )


def _validated_stream(
    chunks: Iterator[str], _evidence: EvidencePack, stream: AnswerStream
) -> Iterator[str]:
    """Validate a generated completion before it becomes visible to a user.

    A response is buffered only through this evidence-consistency boundary. If
    it claims no evidence exists while evidence does exist, it is replaced by a
    deterministic extractive answer.  This deliberately trades token-by-token
    delivery for a hard safety guarantee in that path; the surrounding SSE
    progress events continue to show retrieval and generation progress.
    """

    generated = [str(chunk) for chunk in chunks if chunk]
    text = "".join(generated)
    if has_evidence_answer_conflict(text):
        stream.evidence_answer_conflict = True
        yield from _chunk_text(_evidence_fallback(stream.evidence))
        return
    yield from generated


def _append_partial_result_limitation(
    chunks: Iterator[str],
    *,
    partial_result: bool,
) -> Iterator[str]:
    yield from chunks
    if partial_result:
        yield f"\n\n{_PARTIAL_RESULT_LIMITATION}"
