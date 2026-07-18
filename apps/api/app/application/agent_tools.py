"""Controlled adapters from an ExecutionPlan node to existing service boundaries."""

from __future__ import annotations

import inspect
from datetime import date, datetime
from typing import Any, Literal, Protocol
from uuid import uuid4

import anyio
from pydantic import BaseModel, ConfigDict, Field

from app.application.business_service import BusinessAnalyticsRequest
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.planning import ToolName
from app.domain.db.models import DbResultDTO
from app.domain.retrieval.evidence import EvidencePack

ToolResultStatus = Literal["ok", "empty", "denied", "failed", "timeout"]


class ToolExecutionContext(BaseModel):
    """Server-derived invocation data; it deliberately contains no tool parameters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_run_id: str
    context_packet_id: str
    effective_query: str
    role: str
    session_id: str | None = None
    knowledge_base_id: str = "kb_default"
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None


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
    error_code: str | None = None


class AgentTool(Protocol):
    tool_name: ToolName

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope: ...


class DescriptiveAnalyticsTool:
    tool_name: ToolName = "descriptive_analytics"

    def __init__(self, service: Any) -> None:
        self._service = service

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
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
        )


class BusinessLookupTool:
    tool_name: ToolName = "business_lookup"

    def __init__(self, service: Any) -> None:
        self._service = service

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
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
        )


class KnowledgeSearchTool:
    tool_name: ToolName = "knowledge_search"

    def __init__(self, service: Any) -> None:
        self._service = service

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        pack: EvidencePack = await anyio.to_thread.run_sync(
            lambda: self._service.retrieve(context.effective_query, context.knowledge_base_id)
        )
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
        )


class ReportGenerateTool:
    tool_name: ToolName = "report_generate"

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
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
        entity_refs=context.entity_refs,
        period_start=context.period_start,
        period_end=context.period_end,
        payload=payload,
        error_code=error_code,
    )


def _detail_source_version(response: Any) -> str:
    detail = getattr(response, "detail", None)
    return str(getattr(detail, "source_version", "analytics:unavailable"))


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value
