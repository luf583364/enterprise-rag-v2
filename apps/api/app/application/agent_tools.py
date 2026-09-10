"""Controlled adapters from an ExecutionPlan node to existing service boundaries."""

from __future__ import annotations

import inspect
from datetime import UTC, date, datetime
from collections.abc import Callable
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

import anyio
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.application.business_service import BusinessAnalyticsRequest
from app.application.execution_control_context import (
    ExecutionControlContext,
    ExecutionControlContextV2,
    ExecutionScopeViolation,
)
from app.application.tool_payload_adapters import (
    analytics_result_to_aggregate_metrics,
    db_result_to_business_records,
    evidence_pack_to_document_excerpts,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import (
    CapabilityRef,
    ToolPayload,
    ToolResultEnvelope as ToolResultEnvelopeV1,
)
from app.domain.agent_run.execution_result_v2 import ToolResultEnvelopeV2
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.agent_run.planning import ToolName
from app.domain.db.models import DbResultDTO
from app.domain.retrieval.evidence import EvidencePack
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1
from app.domain.retrieval.snapshot_validation import require_pack_matches_snapshot
from app.application.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.domain.query_routing.query_envelope import (
    ContractId,
    ContractModel,
    NonEmptyStr,
)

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
    source_ids: tuple[ContractId, ...] = Field(default=(), max_length=1)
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
        if (
            scope.grant.to_execution_ref() != self.control.binding.scope_grant_ref
            or node not in self.control.plan.nodes
            or node.tool_name != "knowledge_search"
        ):
            raise ExecutionScopeViolation("KNOWLEDGE_SKILL_NODE_SCOPE_MISMATCH")
        source = next(
            (item for item in scope.sources if node.knowledge_base_ids == (item.kb_id,)), None
        )
        if source is None or node.source_ids != (source.source_id,):
            raise ExecutionScopeViolation("KNOWLEDGE_SKILL_NODE_SCOPE_MISMATCH")
        return self.model_copy(
            update={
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
        return self

    @property
    def agent_run_id(self) -> str:
        return self.control.agent_run_id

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
                self.entity_refs
                if node.tool_name in {"business_lookup", "descriptive_analytics"}
                else ()
            ),
            knowledge_base_ids=(
                (scoped.knowledge_base_id,)
                if node.tool_name == "knowledge_search" and scoped.knowledge_base_id
                else ()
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


class BusinessLookupTool:
    tool_name: ToolName = "business_lookup"

    def __init__(self, service: Any) -> None:
        self._service = service

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        context.assert_node_authorized(node)
        result: DbResultDTO = await anyio.to_thread.run_sync(
            lambda: self._service.query(
                context.effective_query,
                role=context.role,
                request_id=context.agent_run_id,
            )
        )
        source_version = str(result.query_meta.get("query_id") or "catalog:unavailable")
        if result.warnings:
            return _envelope(
                node,
                context,
                status="denied" if "no_db_slots" in result.warnings else "failed",
                source_versions={"catalog": source_version},
                error_code=str(result.warnings[0]).upper(),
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
        )


class KnowledgeSearchTool:
    tool_name: ToolName = "knowledge_search"

    def __init__(
        self,
        service: Any,
        *,
        membership_verifier: Any | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._service = service
        self._membership_verifier = membership_verifier
        self._clock = clock

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        context.assert_node_authorized(node)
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
        pack: EvidencePack = await anyio.to_thread.run_sync(
            lambda: self._service.retrieve(
                context.effective_query,
                context.knowledge_base_id,
                period_start=context.period_start,
                period_end=context.period_end,
                **({"snapshot_ref": snapshot_ref, **retrieval_kwargs} if scope is not None else {}),
            )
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
    )


def _detail_source_version(response: Any) -> str:
    detail = getattr(response, "detail", None)
    return str(getattr(detail, "source_version", "analytics:unavailable"))


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value
