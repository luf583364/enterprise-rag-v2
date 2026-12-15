"""Controlled adapters from an ExecutionPlan node to existing service boundaries."""

from __future__ import annotations

from app.application.execution.read_only_skill_execution_control import (
    ReadOnlySkillExecutionControlV1,
)

import inspect
import logging
import time
from threading import BoundedSemaphore, Lock
from datetime import UTC, date, datetime
from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

import anyio
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.application.data_services.business_service import BusinessAnalyticsRequest
from app.application.execution.execution_control_context import (
    ExecutionControlContext,
    ExecutionControlContextV2,
    ExecutionScopeViolation,
)
from app.application.execution.tool_payload_adapters import (
    analytics_result_to_aggregate_metrics,
    db_result_to_business_records,
    evidence_pack_to_document_excerpts,
    evidence_pack_to_multi_kb_document_excerpts,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import (
    CapabilityRef,
    DocumentExcerptsPayload,
    ToolPayload,
    ToolResultEnvelope as ToolResultEnvelopeV1,
)
from app.domain.agent_run.execution_result_v2 import ToolResultEnvelopeV2
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.agent_run.planning import ToolName
from app.domain.db.models import DbResultDTO
from app.domain.db.policy import QueryPolicyError
from app.domain.db.result_status import DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN, classify_db_result
from app.domain.observability.sink import AuditPersistenceError
from app.domain.observability.sink import ObservabilitySink
from app.domain.observability.execution_evidence_trace import (
    FixedE0RetrievalSpanProjection,
    record_fixed_e0_retrieval_span,
)
from app.domain.retrieval.evidence import EvidencePack
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1
from app.domain.skill_runtime.knowledge_retrieval_contract import (
    KNOWLEDGE_MULTI_KB_RETRIEVAL_V1,
    ranking_stage_for_strategy,
    require_exact_multi_kb_node_scope,
)
from app.domain.retrieval.snapshot_validation import (
    require_lineage_matches_snapshot,
    require_pack_matches_snapshot,
)
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.domain.query_routing.query_envelope import (
    ContractId,
    ContractModel,
    NonEmptyStr,
)
from app.domain.query_routing.scope_grant import has_knowledge_record_composite_binding

ToolResultStatus = Literal["ok", "empty", "denied", "failed", "timeout", "cancelled"]

# Compatibility seam for EE-02～EE-04. The current authoritative executor still
# returns the legacy projection below; the versioned neutral contract is
# re-exported here so callers can migrate without importing an application DTO.
CanonicalToolResultEnvelope = ToolResultEnvelopeV1


class ToolExecutionContext(BaseModel):
    """Server-derived invocation data; it deliberately contains no tool parameters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    control: ExecutionControlContext
    effective_query: NonEmptyStr
    session_id: ContractId | None = None
    knowledge_base_id: ContractId | None = None
    source_ids: tuple[ContractId, ...] = Field(default=(), max_length=3)
    entity_refs: tuple[ContractId, ...] = ()
    document_ids: tuple[ContractId, ...] = ()
    attachment_refs: tuple[ContractId, ...] = ()
    period_start: date | None = None
    period_end: date | None = None

    knowledge_scope: KnowledgeSkillScopeV1 | None = None

    def for_node(self, node: ExecutionNode) -> "ToolExecutionContext":
        """Derive one invocation from the sealed selection, without widening it."""
        scope = self.knowledge_scope
        if scope is None:
            return self
        composite = has_knowledge_record_composite_binding(scope.grant)
        if composite:
            if (
                scope.grant.to_execution_ref() != self.control.binding.scope_grant_ref
                or node not in self.control.plan.nodes
                or self.control.plan.shape != "composite"
                or set(node.inputs) != {"query", "goal_id"}
                or not node.inputs["query"].strip()
                or not node.inputs["goal_id"].strip()
                or len(node.source_ids) != 1
            ):
                raise ExecutionScopeViolation("COMPOSITE_NODE_SCOPE_MISMATCH")
            if node.tool_name == "business_lookup":
                if node.knowledge_base_ids or node.document_ids or node.attachment_refs:
                    raise ExecutionScopeViolation("COMPOSITE_NODE_SCOPE_MISMATCH")
                self.control.assert_can_invoke(
                    node, source_ids=node.source_ids, entity_refs=node.entity_refs
                )
                return self.model_copy(
                    update={
                        "effective_query": node.inputs["query"],
                        "source_ids": node.source_ids,
                        "entity_refs": node.entity_refs,
                        "knowledge_base_id": None,
                        "document_ids": (),
                        "attachment_refs": (),
                        "knowledge_scope": None,
                    }
                )
        if (
            scope.grant.to_execution_ref() != self.control.binding.scope_grant_ref
            or node not in self.control.plan.nodes
            or node.tool_name != "knowledge_search"
        ):
            raise ExecutionScopeViolation("KNOWLEDGE_SKILL_NODE_SCOPE_MISMATCH")
        if node.inputs.get("knowledge_retrieval_contract") == KNOWLEDGE_MULTI_KB_RETRIEVAL_V1:
            if composite:
                raise ExecutionScopeViolation("MULTI_KB_NODE_SCOPE_MISMATCH")
            try:
                require_exact_multi_kb_node_scope(node, scope)
            except ValueError as exc:
                raise ExecutionScopeViolation("MULTI_KB_NODE_SCOPE_MISMATCH") from exc
            return self.model_copy(
                update={
                    "knowledge_base_id": None,
                    "source_ids": node.source_ids,
                    "entity_refs": (),
                    "document_ids": (),
                    "attachment_refs": (),
                }
            )
        source = next(
            (item for item in scope.sources if node.knowledge_base_ids == (item.kb_id,)), None
        )
        if source is None or node.source_ids != (source.source_id,):
            raise ExecutionScopeViolation("KNOWLEDGE_SKILL_NODE_SCOPE_MISMATCH")
        if composite and (
            node.document_ids != source.document_ids
            or node.attachment_refs
            or node.entity_refs
            or node.capability_id not in {None, "knowledge_search"}
        ):
            raise ExecutionScopeViolation("COMPOSITE_NODE_SCOPE_MISMATCH")
        return self.model_copy(
            update={
                **(
                    {"effective_query": node.inputs["query"], "entity_refs": ()}
                    if composite
                    else {}
                ),
                "knowledge_base_id": source.kb_id,
                "source_ids": (source.source_id,),
                "document_ids": node.document_ids,
                "attachment_refs": node.attachment_refs,
            }
        )

    @field_validator("source_ids", "entity_refs", "document_ids", "attachment_refs")
    @classmethod
    def _scope_sets_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("tool execution scope fields must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _period_is_ordered(self) -> "ToolExecutionContext":
        if (
            self.period_start is not None
            and self.period_end is not None
            and self.period_end < self.period_start
        ):
            raise ValueError("tool execution period_end cannot precede period_start")
        if len(self.source_ids) > 1 and (
            self.knowledge_scope is None
            or len(self.control.plan.nodes) != 1
            or self.control.plan.nodes[0].inputs.get("knowledge_retrieval_contract")
            != KNOWLEDGE_MULTI_KB_RETRIEVAL_V1
        ):
            raise ValueError("multi-source context requires a sealed multi-KB plan")
        return self

    @property
    def agent_run_id(self) -> str:
        return self.control.agent_run_id

    @property
    def request_id(self) -> str:
        return self.control.binding.request_ref.request_id

    @property
    def context_packet_id(self) -> str:
        return self.control.context_packet_id

    @property
    def role(self) -> str:
        return self.control.role

    def assert_node_authorized(
        self,
        node: ExecutionNode,
        *,
        at: datetime | None = None,
    ) -> None:
        scoped = self.for_node(node)
        self.control.assert_can_invoke(
            node,
            source_ids=scoped.source_ids,
            entity_refs=(
                scoped.entity_refs
                if node.tool_name in {"business_lookup", "descriptive_analytics"}
                else ()
            ),
            knowledge_base_ids=(
                node.knowledge_base_ids
                if node.inputs.get("knowledge_retrieval_contract")
                == KNOWLEDGE_MULTI_KB_RETRIEVAL_V1
                else (
                    (scoped.knowledge_base_id,)
                    if node.tool_name == "knowledge_search" and scoped.knowledge_base_id
                    else ()
                )
            ),
            document_ids=scoped.document_ids,
            attachment_refs=scoped.attachment_refs,
            at=at,
        )


class ToolExecutionContextV2(BaseModel):
    """Native-V2 invocation data bound to the full governed control closure."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    control: ExecutionControlContextV2
    effective_query: NonEmptyStr
    session_id: ContractId | None = None
    knowledge_base_id: ContractId | None = None
    source_ids: tuple[ContractId, ...] = Field(default=(), max_length=1)
    entity_refs: tuple[ContractId, ...] = ()
    document_ids: tuple[ContractId, ...] = ()
    attachment_refs: tuple[ContractId, ...] = ()
    period_start: date | None = None
    period_end: date | None = None

    @field_validator("source_ids", "entity_refs", "document_ids", "attachment_refs")
    @classmethod
    def _scope_sets_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("tool execution scope fields must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _period_is_ordered(self) -> "ToolExecutionContextV2":
        if (
            self.period_start is not None
            and self.period_end is not None
            and self.period_end < self.period_start
        ):
            raise ValueError("tool execution period_end cannot precede period_start")
        return self

    @property
    def agent_run_id(self) -> str:
        return self.control.binding.request_ref.agent_run_id

    @property
    def request_id(self) -> str:
        return self.control.binding.request_ref.request_id

    @property
    def context_packet_id(self) -> str:
        return self.control.binding.request_ref.context_packet_id

    @property
    def role(self) -> str:
        return self.control.binding.role

    def assert_node_authorized(
        self,
        node: ExecutionNode,
        *,
        at: datetime | None = None,
    ) -> None:
        self.control.assert_can_invoke(
            node,
            source_ids=self.source_ids,
            entity_refs=(
                self.entity_refs
                if node.tool_name in {"business_lookup", "descriptive_analytics"}
                else ()
            ),
            knowledge_base_ids=(
                (self.knowledge_base_id,)
                if node.tool_name == "knowledge_search" and self.knowledge_base_id
                else ()
            ),
            document_ids=self.document_ids,
            attachment_refs=self.attachment_refs,
            at=at,
        )


class ReadOnlySkillToolExecutionContextV1(ToolExecutionContextV2):
    """Native V2 Tool boundary with an E0 closure, without an analytics QuerySpec."""

    control: ReadOnlySkillExecutionControlV1


class ToolResultEnvelope(BaseModel):
    """A non-user-facing result that keeps source, permission and error provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_call_id: str = Field(default_factory=lambda: str(uuid4()))
    agent_run_id: str
    context_packet_id: str
    node_id: str
    tool_name: ToolName
    status: ToolResultStatus
    source_versions: dict[str, str] = Field(default_factory=dict)
    data_as_of: datetime | None = None
    permission_scope: str
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None
    payload: dict[str, Any] | None = None
    typed_payload: ToolPayload | None = None
    error_code: str | None = None
    limitation_codes: tuple[str, ...] = ()
    duration_ms: int = Field(default=0, ge=0)
    started_at: datetime | None = None
    completed_at: datetime | None = None

    @model_validator(mode="after")
    def _execution_timestamps_are_paired(self) -> "ToolResultEnvelope":
        if (self.started_at is None) != (self.completed_at is None):
            raise ValueError("tool execution timestamps must be provided together")
        for value in (self.started_at, self.completed_at):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("tool execution timestamps must be timezone-aware")
        if (
            self.started_at is not None
            and self.completed_at is not None
            and self.completed_at < self.started_at
        ):
            raise ValueError("tool completed_at cannot precede started_at")
        return self


class AgentTool(Protocol):
    tool_name: ToolName

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope: ...


@runtime_checkable
class AgentToolV2(Protocol):
    """Native V2 tool boundary; control fields remain server supplied."""

    tool_name: ToolName
    capability_ref: CapabilityRef

    async def execute_v2(
        self,
        node: ExecutionNode,
        context: ToolExecutionContextV2,
        typed_input: ContractModel,
        runtime_lineage_ref: RuntimeLineageRefV1,
        cancellation: ExecutionCancellation,
        *,
        idempotency_key: str,
        execution_round: int,
        superstep: int,
    ) -> ToolResultEnvelopeV2: ...


class DescriptiveAnalyticsTool:
    tool_name: ToolName = "descriptive_analytics"

    def __init__(self, service: Any) -> None:
        self._service = service

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        context.assert_node_authorized(node)
        response = await _maybe_await(
            self._service.analyze(
                BusinessAnalyticsRequest(
                    message=context.effective_query,
                    session_id=context.session_id or context.agent_run_id,
                ),
                role=context.role,
                request_id=context.agent_run_id,
            )
        )
        result = response.result
        if result is None:
            warnings = set(getattr(response, "warnings", []))
            status: ToolResultStatus = "denied" if "access_denied" in warnings else "empty"
            if "analytics_execution_failed" in warnings:
                status = "failed"
            return _envelope(
                node,
                context,
                status=status,
                source_versions={"analytics": _detail_source_version(response)},
                error_code=next(iter(warnings), "ANALYTICS_RESULT_EMPTY").upper(),
            )
        typed_payload = analytics_result_to_aggregate_metrics(result)
        if not typed_payload.metrics:
            return _envelope(
                node,
                context,
                status="empty",
                source_versions={"analytics": _detail_source_version(response)},
                data_as_of=result.data_as_of,
            )
        return _envelope(
            node,
            context,
            status="ok",
            source_versions={"analytics": _detail_source_version(response)},
            data_as_of=result.data_as_of,
            payload={
                "result": result.model_dump(mode="json"),
                "source": response.source.model_dump(mode="json"),
                "warnings": list(response.warnings),
            },
            typed_payload=typed_payload,
        )


class _DatabaseQueryPermit:
    """Hold capacity until the worker finishes, even if its caller times out."""

    def __init__(self, slots: BoundedSemaphore):
        self._slots = slots
        self._lock = Lock()
        self.acquired = slots.acquire(blocking=False)
        self._started = False
        self._released = not self.acquired

    def run(self, operation):
        with self._lock:
            if self._released:
                raise QueryPolicyError("db_query_cancelled", "query was cancelled before execution")
            self._started = True
        try:
            return operation()
        finally:
            with self._lock:
                self._release()

    def release_if_unstarted(self):
        with self._lock:
            if not self._started:
                self._release()

    def _release(self):
        if not self._released:
            self._released = True
            self._slots.release()


class BusinessLookupTool:
    tool_name: ToolName = "business_lookup"

    def __init__(self, service: Any, *, query_slots: BoundedSemaphore | None = None) -> None:
        self._service = service
        self._query_slots = query_slots

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        context.assert_node_authorized(node)
        permit = _DatabaseQueryPermit(self._query_slots) if self._query_slots is not None else None
        if permit is not None and not permit.acquired:
            return _envelope(
                node, context, status="failed", error_code="DATABASE_CONCURRENCY_LIMIT"
            )

        def query():
            return self._service.query(
                context.effective_query,
                role=context.role,
                request_id=context.agent_run_id,
            )

        try:
            result: DbResultDTO = await anyio.to_thread.run_sync(
                query if permit is None else lambda: permit.run(query),
                # The query's synchronous driver may be waiting on its pool or
                # socket. Respect the scheduler deadline; the worker retains
                # its read-only guards and audit, but its late result is ignored.
                abandon_on_cancel=permit is not None,
            )
        except AuditPersistenceError as exc:
            return _envelope(node, context, status="failed", error_code=exc.code.upper())
        except QueryPolicyError as exc:
            # A live guard can revoke access after SQL. Its audited refusal
            # uses the same DTO disposition as a refusal before SQL.
            result = DbResultDTO(warnings=[exc.code])
        finally:
            if permit is not None:
                permit.release_if_unstarted()
        source_version = str(result.query_meta.get("query_id") or "catalog:unavailable")
        disposition = classify_db_result(result)
        if disposition.status in {"denied", "failed"}:
            return _envelope(
                node,
                context,
                status=disposition.status,
                source_versions={"catalog": source_version},
                error_code=disposition.error_code,
            )
        if result.is_empty:
            return _envelope(
                node,
                context,
                status="empty",
                source_versions={"catalog": source_version},
            )
        return _envelope(
            node,
            context,
            status="ok",
            source_versions={"catalog": source_version},
            payload={
                "columns": list(result.columns),
                "rows": [list(row) for row in result.rows],
                "missing_fields": list(result.missing_fields),
            },
            typed_payload=db_result_to_business_records(result),
            limitation_codes=(DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN, *disposition.limitation_codes),
        )


class KnowledgeSearchTool:
    tool_name: ToolName = "knowledge_search"

    def __init__(
        self,
        service: Any,
        *,
        membership_verifier: Any | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        observability_sink: ObservabilitySink | None = None,
    ) -> None:
        self._service = service
        self._membership_verifier = membership_verifier
        self._clock = clock
        self._observability_sink = observability_sink

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        context.assert_node_authorized(node)
        if node.inputs.get("knowledge_retrieval_contract") == KNOWLEDGE_MULTI_KB_RETRIEVAL_V1:
            return await self._execute_multi_kb(node, context)
        if context.knowledge_base_id is None:
            raise ValueError("knowledge search requires a scope-bound knowledge_base_id")
        if context.document_ids or context.attachment_refs:
            raise ExecutionScopeViolation("DOCUMENT_FILTER_NOT_ENFORCED")
        scope = context.knowledge_scope
        retrieval_kwargs = {}
        snapshot_ref = None
        if scope is not None:
            scope.require_current(self._clock())
            snapshot_ref = next(
                ref
                for ref in scope.snapshot.knowledge_bases
                if ref.kb_id == context.knowledge_base_id
            )
            retrieval_kwargs = {
                "scope_grant": scope.grant,
                "source_bindings": tuple(
                    KnowledgeBaseSourceBinding(**item.model_dump())
                    for item in scope.sources
                    if item.kb_id == context.knowledge_base_id
                ),
                "auth_session_id": scope.auth_session_id,
                "identity_version": scope.identity_version,
            }
        retrieval_started_at = self._clock()
        retrieval_started = time.monotonic()
        resource_ordinal = (
            next(
                index
                for index, source in enumerate(scope.sources)
                if source.kb_id == context.knowledge_base_id
            )
            if scope is not None
            else None
        )
        try:
            pack: EvidencePack = await anyio.to_thread.run_sync(
                lambda: self._service.retrieve(
                    context.effective_query,
                    context.knowledge_base_id,
                    period_start=context.period_start,
                    period_end=context.period_end,
                    **(
                        {"snapshot_ref": snapshot_ref, **retrieval_kwargs}
                        if scope is not None
                        else {}
                    ),
                )
            )
        except BaseException:
            if scope is not None and resource_ordinal is not None:
                record_fixed_e0_retrieval_span(
                    self._observability_sink,
                    trace_id=context.control.binding.request_ref.trace_id,
                    release_id=context.control.binding.runtime_ref.release_id,
                    projection=FixedE0RetrievalSpanProjection(
                        stage="resource",
                        selected_kb_count=len(scope.sources),
                        resource_ordinal=resource_ordinal,
                    ),
                    started_at=retrieval_started_at,
                    completed_at=self._clock(),
                    duration_ms=max(0, int((time.monotonic() - retrieval_started) * 1000)),
                    status="error",
                )
            raise
        if scope is not None and resource_ordinal is not None:
            record_fixed_e0_retrieval_span(
                self._observability_sink,
                trace_id=context.control.binding.request_ref.trace_id,
                release_id=context.control.binding.runtime_ref.release_id,
                projection=FixedE0RetrievalSpanProjection(
                    stage="resource",
                    selected_kb_count=len(scope.sources),
                    resource_ordinal=resource_ordinal,
                    candidate_count=(
                        pack.retrieved_count if pack.retrieved_count or not pack.items else None
                    ),
                    selected_count=len(pack.items),
                    dense_ms=pack.dense_latency_ms,
                    lexical_ms=pack.lexical_latency_ms,
                    hybrid_ms=pack.hybrid_latency_ms,
                    retrieval_ms=pack.retrieval_total_latency_ms,
                    rerank_calls=(
                        pack.rerank_invocation_count
                        if pack.rerank_strategy == "per_resource"
                        else None
                    ),
                    rerank_queue_wait_ms=(
                        pack.rerank_queue_wait_ms
                        if pack.rerank_strategy == "per_resource"
                        else None
                    ),
                    rerank_inference_ms=(
                        pack.rerank_inference_ms if pack.rerank_strategy == "per_resource" else None
                    ),
                    coverage_ms=(
                        pack.coverage_latency_ms if pack.rerank_strategy == "per_resource" else None
                    ),
                ),
                started_at=retrieval_started_at,
                completed_at=self._clock(),
                duration_ms=max(0, int((time.monotonic() - retrieval_started) * 1000)),
            )
        if snapshot_ref is not None:
            require_pack_matches_snapshot(pack, snapshot_ref)
            if pack.items:
                if self._membership_verifier is None:
                    raise ExecutionScopeViolation("KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE")
                await anyio.to_thread.run_sync(
                    lambda: self._membership_verifier.require_membership(
                        tuple(item.knowledge_base_lineage for item in pack.items)
                    )
                )
            await anyio.to_thread.run_sync(
                lambda: self._service.revalidate_snapshot_access(
                    stage="evidence_ingress", snapshot_refs=(snapshot_ref,), **retrieval_kwargs
                )
            )
            if pack.partial_result or pack.failed_resource_ids:
                raise ExecutionScopeViolation("KNOWLEDGE_SKILL_RETRIEVAL_INCOMPLETE")
        if not pack.items:
            return _envelope(
                node,
                context,
                status="empty",
                source_versions={"embedding": pack.embedding_fingerprint or "unavailable"},
            )
        return _envelope(
            node,
            context,
            status="ok",
            source_versions={"embedding": pack.embedding_fingerprint or "unavailable"},
            # Retrieval currently does not expose an authoritative document
            # freshness timestamp. Evidence assembly must treat this as unknown.
            data_as_of=None,
            payload={"citations": [item.model_dump(mode="json") for item in pack.items]},
            typed_payload=evidence_pack_to_document_excerpts(
                pack,
                expected_knowledge_base_id=context.knowledge_base_id,
            ),
        )

    async def _execute_multi_kb(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        scope = context.knowledge_scope
        if scope is None:
            raise ExecutionScopeViolation("MULTI_KB_SCOPE_UNAVAILABLE")
        stage = require_exact_multi_kb_node_scope(node, scope)
        if stage != ranking_stage_for_strategy(self._service.multi_kb_rerank_strategy):
            raise ValueError("MULTI_KB_RERANK_STRATEGY_MISMATCH")
        pack = await self.retrieve_scoped(
            scope=scope,
            query=context.effective_query,
            period_start=context.period_start,
            period_end=context.period_end,
            trace_id=context.control.binding.request_ref.trace_id,
            release_id=context.control.binding.runtime_ref.release_id,
        )
        return _envelope(
            node,
            context,
            status="ok" if pack.items else "empty",
            source_versions={"embedding": pack.embedding_fingerprint or "unavailable"},
            **(
                {
                    "payload": {"citations": [item.model_dump(mode="json") for item in pack.items]},
                    "typed_payload": evidence_pack_to_multi_kb_document_excerpts(
                        pack,
                        snapshot_refs=scope.snapshot.knowledge_bases,
                    ),
                }
                if pack.items
                else {}
            ),
        )

    async def retrieve_scoped(
        self,
        *,
        scope: KnowledgeSkillScopeV1,
        query: str,
        period_start: date | None,
        period_end: date | None,
        trace_id: str,
        release_id: str,
        serial_resources: bool = False,
        document_selection: Mapping[str, str] | None = None,
        product_identity=None,
        cancellation: ExecutionCancellation | None = None,
        required_subjects: tuple[str, ...] = (),
    ) -> EvidencePack:
        """Shared retrieval capability for legacy and exact Goal scopes; no answer orchestration."""

        def require_active() -> None:
            if cancellation is not None and cancellation.is_cancelled:
                raise RuntimeError("EXECUTION_CANCELLED")

        require_active()
        stage = ranking_stage_for_strategy(self._service.multi_kb_rerank_strategy)
        scope.require_current(self._clock())
        sources = scope.sources
        if product_identity is not None:
            if not product_identity.enabled or not set(product_identity.knowledge_base_ids) <= {
                s.kb_id for s in sources
            }:
                raise ExecutionScopeViolation("PRODUCT_KNOWLEDGE_SCOPE_DENIED")
            sources = tuple(s for s in sources if s.kb_id in product_identity.knowledge_base_ids)
        if document_selection is not None:
            allowed = {source.kb_id: source.document_ids for source in sources}
            if not document_selection or any(
                kb not in allowed
                or not isinstance(document, str)
                or not document
                or allowed[kb]
                and document not in allowed[kb]
                for kb, document in document_selection.items()
            ):
                raise ExecutionScopeViolation("GOAL_DOCUMENT_SELECTION_INVALID")
            sources = tuple(source for source in sources if source.kb_id in document_selection)
        refs = {ref.kb_id: ref for ref in scope.snapshot.knowledge_bases}
        sections = product_identity.sections if product_identity is not None else ()
        for section in sections:
            source = next((source for source in sources if source.kb_id == section.kb_id), None)
            if source is None:
                raise ExecutionScopeViolation("PRODUCT_KNOWLEDGE_SCOPE_DENIED")
            if refs[source.kb_id].release_id != section.release_id:
                raise ExecutionScopeViolation("PRODUCT_SECTION_VERSION_CHANGED")
            if source.document_ids and section.document_id not in source.document_ids:
                raise ExecutionScopeViolation("PRODUCT_KNOWLEDGE_SCOPE_DENIED")
            if (
                document_selection is not None
                and document_selection.get(source.kb_id) != section.document_id
            ):
                raise ExecutionScopeViolation("PRODUCT_KNOWLEDGE_SCOPE_DENIED")
        snapshot_refs = tuple(refs[source.kb_id] for source in sources)
        bindings = tuple(KnowledgeBaseSourceBinding(**source.model_dump()) for source in sources)
        # The guard's canonical tuple is sorted; retrieval itself keeps route order.
        guard_bindings = tuple(
            sorted(bindings, key=lambda item: (item.source_id, item.kb_id, item.document_ids))
        )
        common = {
            "scope_grant": scope.grant,
            "auth_session_id": scope.auth_session_id,
            "identity_version": scope.identity_version,
        }
        # Validate the whole selected set before a request-scoped embedding is sent.
        await anyio.to_thread.run_sync(
            lambda: self._service.revalidate_snapshot_access(
                stage="backend_read",
                snapshot_refs=snapshot_refs,
                source_bindings=guard_bindings,
                **common,
            )
        )
        require_active()
        embedding_started_at = self._clock()
        embedding_started = time.monotonic()
        request_context = await anyio.to_thread.run_sync(
            lambda: self._service.prepare_request_context(query)
        )
        record_fixed_e0_retrieval_span(
            self._observability_sink,
            trace_id=trace_id,
            release_id=release_id,
            projection=FixedE0RetrievalSpanProjection(
                stage="request_embedding",
                selected_kb_count=len(sources),
                strategy="global" if stage == "retrieval_finalized" else "per_resource",
                embedding_calls=request_context.embedding_call_count,
                embedding_ms=request_context.embedding_latency_ms,
            ),
            started_at=embedding_started_at,
            completed_at=self._clock(),
            duration_ms=max(0, int((time.monotonic() - embedding_started) * 1000)),
        )
        reads = tuple(
            (ordinal, section)
            for ordinal, source in enumerate(sources)
            for section in (
                tuple(section for section in sections if section.kb_id == source.kb_id)
                if sections
                else (None,)
            )
        )
        results: list[Any] = [None] * len(reads)
        subject_options = {"required_subjects": required_subjects} if required_subjects else {}

        async def retrieve_one(read_index: int) -> None:
            require_active()
            ordinal, section = reads[read_index]
            source = sources[ordinal]
            snapshot_ref = snapshot_refs[ordinal]
            kwargs = {
                "period_start": period_start,
                "period_end": period_end,
                "snapshot_ref": snapshot_ref,
                "source_bindings": (bindings[ordinal],),
                "request_context": request_context,
                **common,
            }
            if document_selection is not None:
                kwargs["metadata_filter"] = {"file_id": document_selection[source.kb_id]}
            if section is not None:
                kwargs.setdefault("metadata_filter", {}).update(
                    file_id=section.document_id,
                    revision_id=section.revision_id,
                    revision_content_hash=section.content_hash,
                    source_span_in=section.source_spans,
                )
            elif product_identity is not None:
                kwargs.setdefault("metadata_filter", {}).update(
                    product_master_id=product_identity.product_master_id,
                    document_validity_status="active",
                )
            if stage == "evidence_fusion":
                kwargs["revalidate_before_rerank"] = True
                kwargs.update(subject_options)
            method = (
                self._service.retrieve_raw
                if stage == "retrieval_finalized"
                else self._service.retrieve
            )
            started_at = self._clock()
            started = time.monotonic()
            pack = None
            failed = True
            try:
                result = await anyio.to_thread.run_sync(
                    lambda: method(query, source.kb_id, **kwargs)
                )
                pack = result.pack if stage == "retrieval_finalized" else result
                require_pack_matches_snapshot(pack, snapshot_ref)
                if section is not None and any(
                    item.file_id != section.document_id
                    or item.source_span not in section.source_spans
                    or item.knowledge_base_lineage is None
                    or item.knowledge_base_lineage.document_revision_id != section.revision_id
                    or item.knowledge_base_lineage.content_hash != section.content_hash
                    for item in pack.items
                ):
                    raise ExecutionScopeViolation("PRODUCT_SECTION_RESULT_OUTSIDE_SCOPE")
                logging.getLogger(__name__).info(
                    "knowledge retrieval stage=%s trace_id=%s kb_id=%s release_id=%s chunks=%s",
                    stage,
                    trace_id,
                    source.kb_id,
                    snapshot_ref.release_id,
                    [
                        i.knowledge_base_lineage.chunk_id
                        for i in pack.items
                        if i.knowledge_base_lineage
                    ],
                )
                if document_selection is not None and any(
                    item.kb_id != source.kb_id or item.file_id != document_selection[source.kb_id]
                    for item in pack.items
                ):
                    raise ExecutionScopeViolation("GOAL_RETRIEVAL_RESULT_OUTSIDE_SCOPE")
                if pack.partial_result or pack.failed_resource_ids:
                    raise ExecutionScopeViolation("KNOWLEDGE_SKILL_RETRIEVAL_INCOMPLETE")
                results[read_index] = result
                failed = False
            finally:
                record_fixed_e0_retrieval_span(
                    self._observability_sink,
                    trace_id=trace_id,
                    release_id=release_id,
                    projection=FixedE0RetrievalSpanProjection(
                        stage="resource",
                        selected_kb_count=len(sources),
                        strategy="global" if stage == "retrieval_finalized" else "per_resource",
                        resource_ordinal=ordinal,
                        candidate_count=(pack.retrieved_count or len(pack.items)) if pack else None,
                        selected_count=len(pack.items) if pack else None,
                        dense_ms=pack.dense_latency_ms if pack else None,
                        lexical_ms=pack.lexical_latency_ms if pack else None,
                        hybrid_ms=pack.hybrid_latency_ms if pack else None,
                        retrieval_ms=pack.retrieval_total_latency_ms if pack else None,
                        rerank_calls=pack.rerank_invocation_count
                        if pack and stage == "evidence_fusion"
                        else None,
                        rerank_queue_wait_ms=pack.rerank_queue_wait_ms
                        if pack and stage == "evidence_fusion"
                        else None,
                        rerank_inference_ms=pack.rerank_inference_ms
                        if pack and stage == "evidence_fusion"
                        else None,
                        coverage_ms=pack.coverage_latency_ms
                        if pack and stage == "evidence_fusion"
                        else None,
                    ),
                    started_at=started_at,
                    completed_at=self._clock(),
                    duration_ms=max(0, int((time.monotonic() - started) * 1000)),
                    status="error" if failed else "ok",
                )

        try:
            if serial_resources:
                for ordinal in range(len(reads)):
                    await retrieve_one(ordinal)
            else:
                async with anyio.create_task_group() as group:
                    for ordinal in range(len(reads)):
                        group.start_soon(retrieve_one, ordinal)
        except ExceptionGroup as exc:
            if len(exc.exceptions) == 1:
                raise exc.exceptions[0] from exc
            raise
        require_active()
        if stage == "retrieval_finalized":
            # Raw recall may outlive a grant; reopen the exact selected set
            # immediately before sending those candidates to the model.
            await anyio.to_thread.run_sync(
                lambda: self._service.revalidate_snapshot_access(
                    stage="backend_read",
                    snapshot_refs=snapshot_refs,
                    source_bindings=guard_bindings,
                    **common,
                )
            )
            require_active()
            rerank_started_at = self._clock()
            rerank_started = time.monotonic()
            pack = await anyio.to_thread.run_sync(
                lambda: self._service.finalize_multi_kb(
                    query,
                    tuple(results),
                    searched_resource_ids=tuple(source.kb_id for source in sources),
                    failed_resource_ids=(),
                    require_knowledge_base_lineage=True,
                    **subject_options,
                )
            )
            record_fixed_e0_retrieval_span(
                self._observability_sink,
                trace_id=trace_id,
                release_id=release_id,
                projection=FixedE0RetrievalSpanProjection(
                    stage="global_rerank",
                    selected_kb_count=len(sources),
                    strategy="global",
                    candidate_count=pack.rerank_input_count,
                    selected_count=len(pack.items),
                    rerank_calls=pack.rerank_invocation_count,
                    rerank_queue_wait_ms=pack.rerank_queue_wait_ms,
                    rerank_inference_ms=pack.rerank_inference_ms,
                    rrf_ms=pack.rrf_latency_ms,
                    dedup_ms=pack.dedup_latency_ms,
                    coverage_ms=pack.coverage_latency_ms,
                ),
                started_at=rerank_started_at,
                completed_at=self._clock(),
                duration_ms=max(0, int((time.monotonic() - rerank_started) * 1000)),
            )
        else:
            packs = tuple(results)
            pack = EvidencePack(
                query=query,
                items=[item for local in packs for item in local.items],
                embedding_fingerprint=request_context.embedding_fingerprint,
                embedding_call_count=request_context.embedding_call_count,
                embedding_latency_ms=request_context.embedding_latency_ms,
                rerank_strategy="per_resource",
                rerank_invocation_count=sum(local.rerank_invocation_count for local in packs),
                searched_resource_ids=[source.kb_id for source in sources],
            )
        if pack.partial_result or pack.failed_resource_ids:
            raise ExecutionScopeViolation("KNOWLEDGE_SKILL_RETRIEVAL_INCOMPLETE")
        if sections:
            by_document = {(section.kb_id, section.document_id): section for section in sections}
            for item in pack.items:
                section = by_document.get((item.kb_id, item.file_id))
                if (
                    section is None
                    or item.source_span not in section.source_spans
                    or item.knowledge_base_lineage is None
                    or item.knowledge_base_lineage.document_revision_id != section.revision_id
                    or item.knowledge_base_lineage.content_hash != section.content_hash
                ):
                    raise ExecutionScopeViolation("PRODUCT_SECTION_RESULT_OUTSIDE_SCOPE")
        if pack.items:
            if self._membership_verifier is None:
                raise ExecutionScopeViolation("KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE")
            await anyio.to_thread.run_sync(
                lambda: self._membership_verifier.require_membership(
                    tuple(item.knowledge_base_lineage for item in pack.items)
                )
            )
        await anyio.to_thread.run_sync(
            lambda: self._service.revalidate_snapshot_access(
                stage="evidence_ingress",
                snapshot_refs=snapshot_refs,
                source_bindings=guard_bindings,
                **common,
            )
        )
        require_active()
        return pack

    async def revalidate_retained_excerpts(
        self,
        scope: KnowledgeSkillScopeV1,
        payload: DocumentExcerptsPayload,
    ) -> None:
        refs = {ref.kb_id: ref for ref in scope.snapshot.knowledge_bases}
        sources = {source.kb_id: source for source in scope.sources}
        lineages = []
        if not payload.excerpts:
            raise ExecutionScopeViolation("GOAL_MEMBERSHIP_RECEIPT_MISSING")
        for excerpt in payload.excerpts:
            lineage = excerpt.knowledge_base_lineage
            source = sources.get(excerpt.knowledge_base_id)
            ref = refs.get(excerpt.knowledge_base_id)
            if (
                lineage is None
                or source is None
                or ref is None
                or source.document_ids
                and excerpt.file_id not in source.document_ids
            ):
                raise ExecutionScopeViolation("GOAL_RETRIEVAL_RESULT_OUTSIDE_SCOPE")
            require_lineage_matches_snapshot(lineage, ref)
            lineages.append(lineage)
        if self._membership_verifier is None:
            raise ExecutionScopeViolation("KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE")

        def revalidate():
            self.revalidate_scope(scope)
            self._membership_verifier.require_membership(tuple(lineages))
            self.revalidate_scope(scope)

        await anyio.to_thread.run_sync(revalidate)

    def revalidate_scope(self, scope: KnowledgeSkillScopeV1) -> None:
        scope.require_current(self._clock())
        self._service.revalidate_snapshot_access(
            stage="backend_read",
            snapshot_refs=scope.snapshot.knowledge_bases,
            source_bindings=tuple(
                sorted(
                    (KnowledgeBaseSourceBinding(**source.model_dump()) for source in scope.sources),
                    key=lambda item: (item.source_id, item.kb_id, item.document_ids),
                )
            ),
            scope_grant=scope.grant,
            auth_session_id=scope.auth_session_id,
            identity_version=scope.identity_version,
        )


class ReportGenerateTool:
    tool_name: ToolName = "report_generate"

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        context.assert_node_authorized(node)
        return _envelope(
            node,
            context,
            status="denied",
            error_code="REPORT_REQUIRES_VERIFIED_SNAPSHOT",
        )


def _envelope(
    node: ExecutionNode,
    context: ToolExecutionContext,
    *,
    status: ToolResultStatus,
    source_versions: dict[str, str] | None = None,
    data_as_of: datetime | None = None,
    payload: dict[str, Any] | None = None,
    typed_payload: ToolPayload | None = None,
    error_code: str | None = None,
    limitation_codes: tuple[str, ...] = (),
) -> ToolResultEnvelope:
    return ToolResultEnvelope(
        agent_run_id=context.agent_run_id,
        context_packet_id=context.context_packet_id,
        node_id=node.node_id,
        tool_name=node.tool_name,
        status=status,
        source_versions=source_versions or {},
        data_as_of=data_as_of,
        permission_scope=context.role,
        entity_refs=list(context.entity_refs),
        period_start=context.period_start,
        period_end=context.period_end,
        payload=payload,
        typed_payload=typed_payload,
        error_code=error_code,
        limitation_codes=limitation_codes,
    )


def _detail_source_version(response: Any) -> str:
    detail = getattr(response, "detail", None)
    return str(getattr(detail, "source_version", "analytics:unavailable"))


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value
