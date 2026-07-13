"""Business Workspace lookup and descriptive analytics over the Smoke Dataset."""

from __future__ import annotations

import re
import sqlite3
import time
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import anyio
from pydantic import BaseModel, Field

from app.domain.analytics.narrative import (
    CAUSAL_BOUNDARY_MESSAGE,
    NarrativeGenerator,
    NarrativeMode,
)
from app.domain.analytics.planner import (
    AnalyticsPlanner,
    AnalyticsRouterDecision,
)
from app.domain.analytics.query_builder import (
    AnalyticsAccessDenied,
    build_analytics_query,
    build_lookup_query,
    restrict_plan_for_role,
)
from app.domain.analytics.statistical import (
    StructuredAnalysisResult,
    analyze_rows,
    apply_structured_result_policy,
)
from app.domain.db.result_formatter import format_result
from app.domain.db.result_policy import apply_result_policy
from app.domain.db.sql_builder import SqlQuery
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import NullSink, ObservabilitySink
from app.domain.retrieval.evidence import EvidencePack
from app.domain.workspace.models import BusinessCapability
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.events import (
    AnswerDeltaEvent,
    DoneEvent,
    StartEvent,
    TableEvent,
    WarningEvent,
)

_DEFAULT_SMOKE_DB = Path(__file__).resolve().parents[2] / "data" / "sales_smoke.db"
_CAPABILITY_NOT_READY_TEXT = "该业务能力尚未开放，当前无法处理此类请求。"
_CLARIFY_TEXT = "请补充您希望处理的业务问题，例如订单、销售统计或报表需求。"
_GENERAL_CHAT_FALLBACK = "业务工作区当前支持通用对话、Smoke 业务查询和描述性分析。"
_ACCESS_DENIED_TEXT = "当前角色无权访问所请求的业务字段。"
_ANALYTICS_UNAVAILABLE_TEXT = "描述性分析暂时不可用，请稍后重试。"
_ORDER_ID_RE = re.compile(r"\b(?:SM\d{10,}|RD\d{8,16})\b", re.IGNORECASE)


class BusinessAnalyticsRequest(BaseModel):
    message: str
    session_id: str = "default"
    narrative_mode: NarrativeMode = "template"


class BusinessAnalyticsResponse(BaseModel):
    decision: AnalyticsRouterDecision
    result: StructuredAnalysisResult | None = None
    narrative: str
    narrative_mode: NarrativeMode = "template"
    fallback_used: bool = False
    warnings: list[str] = Field(default_factory=list)


class BusinessCapabilityRouter:
    def resolve(self, message: str) -> BusinessCapability:
        normalized = message.strip().lower()
        if len(normalized) <= 1:
            return "clarify"
        if any(token in normalized for token in ("月报", "周报", "报表", "报告", "report")):
            return "report_generation"
        if any(
            token in normalized
            for token in (
                "销售额",
                "销量",
                "订单数",
                "客单价",
                "趋势",
                "同比",
                "环比",
                "排名",
                "占比",
                "统计",
                "分析",
                "top",
                "为什么",
                "为何",
            )
        ):
            return "descriptive_analytics"
        if _ORDER_ID_RE.search(message) or any(
            token in normalized for token in ("订单", "运单", "查询", "查一下", "lookup")
        ):
            return "business_lookup"
        return "general_chat"


class BusinessService:
    def __init__(
        self,
        *,
        generator: Any | None = None,
        database_path: Path | str = _DEFAULT_SMOKE_DB,
        observability_sink: ObservabilitySink | None = None,
        release_id: str | None = None,
        planner: AnalyticsPlanner | None = None,
        narrative_llm: Callable[[str], str] | None = None,
        narrative_mode: NarrativeMode = "template",
    ) -> None:
        self._generator = generator
        self._database_path = Path(database_path).resolve()
        self._sink = observability_sink or NullSink()
        self._release_id = release_id
        self._planner = planner or AnalyticsPlanner()
        self._router = BusinessCapabilityRouter()
        self._narrative = NarrativeGenerator(narrative_llm or self._generator_callable())
        self._narrative_mode = narrative_mode

    async def stream(
        self, request: ChatRequest, *, role: str = "system"
    ) -> AsyncIterator[BaseModel]:
        request_id = str(uuid.uuid4())
        started = time.monotonic()
        yield StartEvent(
            request_id=request_id,
            session_id=request.session_id,
            timestamp=_utc_now_iso(),
        )

        capability = self._router.resolve(request.message)
        if capability == "descriptive_analytics":
            response = await self.analyze(
                BusinessAnalyticsRequest(
                    message=request.message,
                    session_id=request.session_id,
                    narrative_mode=self._narrative_mode,
                ),
                role=role,
                request_id=request_id,
            )
            for warning in response.warnings:
                yield WarningEvent(code=warning, message=_warning_text(warning))
            if response.result is not None:
                for table in response.result.tables:
                    yield TableEvent(
                        columns=list(table["columns"]),
                        rows=[list(row) for row in table["rows"]],
                        table_name=str(table.get("title") or "分析结果"),
                    )
            yield AnswerDeltaEvent(content=response.narrative)
        elif capability == "business_lookup":
            async for event in self._stream_lookup(
                request.message, role=role, request_id=request_id
            ):
                yield event
        elif capability == "report_generation":
            yield WarningEvent(code="capability_not_ready", message=_CAPABILITY_NOT_READY_TEXT)
            yield AnswerDeltaEvent(content=_CAPABILITY_NOT_READY_TEXT)
        elif capability == "clarify":
            yield AnswerDeltaEvent(content=_CLARIFY_TEXT)
        else:
            async for content in self._general_chat(request):
                yield AnswerDeltaEvent(content=content)

        yield DoneEvent(request_id=request_id, latency_ms=_elapsed_ms(started))

    async def analyze(
        self,
        request: BusinessAnalyticsRequest,
        *,
        role: str,
        request_id: str | None = None,
    ) -> BusinessAnalyticsResponse:
        audit_request_id = request_id or str(uuid.uuid4())
        started = time.monotonic()
        decision = self._planner.decide(request.message, role=role)
        if decision.reason == "causal_question_boundary":
            return BusinessAnalyticsResponse(
                decision=decision,
                narrative=CAUSAL_BOUNDARY_MESSAGE,
                narrative_mode=request.narrative_mode,
            )
        if decision.plan is None:
            return BusinessAnalyticsResponse(
                decision=decision,
                narrative=_CLARIFY_TEXT,
                narrative_mode=request.narrative_mode,
                warnings=["analytics_plan_missing"],
            )

        try:
            permitted_plan, denied_fields = restrict_plan_for_role(decision.plan, role=role)
            query = build_analytics_query(permitted_plan)
            rows = await anyio.to_thread.run_sync(self._execute_governed_query, query)
            result = analyze_rows(
                permitted_plan,
                columns=query.columns,
                rows=rows,
                source_query_id=query.query_id,
            )
            result = apply_structured_result_policy(result, plan=permitted_plan, role=role)
            narrative = self._narrative.generate(
                result, permitted_plan, mode=request.narrative_mode
            )
        except AnalyticsAccessDenied as exc:
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    db_slot="sales_smoke",
                    query_id=decision.plan.plan_id,
                    release_id=self._release_id,
                    query_type="descriptive_analytics",
                    slot_keys=list(decision.plan.filters),
                    row_count=0,
                    outcome="denied",
                    reason="access_denied:" + ",".join(exc.denied_fields),
                    latency_ms=_elapsed_ms(started),
                )
            )
            return BusinessAnalyticsResponse(
                decision=decision,
                narrative=_ACCESS_DENIED_TEXT,
                narrative_mode=request.narrative_mode,
                warnings=["access_denied"],
            )
        except Exception:
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    db_slot="sales_smoke",
                    query_id=decision.plan.plan_id,
                    release_id=self._release_id,
                    query_type="descriptive_analytics",
                    slot_keys=list(decision.plan.filters),
                    row_count=0,
                    outcome="error",
                    reason="analytics_execution_failed",
                    latency_ms=_elapsed_ms(started),
                )
            )
            return BusinessAnalyticsResponse(
                decision=decision,
                narrative=_ANALYTICS_UNAVAILABLE_TEXT,
                narrative_mode=request.narrative_mode,
                warnings=["analytics_execution_failed"],
            )

        warnings = ["field_access_filtered"] if denied_fields else []
        self._record_audit(
            AuditRecord(
                request_id=audit_request_id,
                db_slot="sales_smoke",
                query_id=query.query_id,
                release_id=self._release_id,
                query_type="descriptive_analytics",
                slot_keys=list(permitted_plan.filters),
                row_count=result.row_count,
                outcome="ok",
                reason="field_access_filtered" if denied_fields else "ok",
                latency_ms=_elapsed_ms(started),
            )
        )
        return BusinessAnalyticsResponse(
            decision=decision,
            result=result,
            narrative=narrative.text,
            narrative_mode=request.narrative_mode,
            fallback_used=narrative.fallback_used,
            warnings=warnings,
        )

    async def chat_response(self, request: ChatRequest, *, role: str) -> ChatResponse:
        answer_parts: list[str] = []
        table = None
        request_id = ""
        async for event in self.stream(request, role=role):
            if isinstance(event, AnswerDeltaEvent):
                answer_parts.append(event.content)
            elif isinstance(event, TableEvent):
                table = event.model_dump(mode="json")
            elif isinstance(event, DoneEvent):
                request_id = event.request_id
        return ChatResponse(answer="".join(answer_parts), table=table, request_id=request_id)

    async def _stream_lookup(
        self, message: str, *, role: str, request_id: str
    ) -> AsyncIterator[BaseModel]:
        started = time.monotonic()
        match = _ORDER_ID_RE.search(message)
        if match is None:
            yield AnswerDeltaEvent(content="请提供完整订单号后再查询。")
            return
        try:
            query = build_lookup_query(match.group(0).upper(), role=role)
            rows = await anyio.to_thread.run_sync(self._execute_governed_query, query)
            result = apply_result_policy(
                format_result(query, rows, requested_fields=query.columns), query
            )
        except AnalyticsAccessDenied as exc:
            self._record_audit(
                AuditRecord(
                    request_id=request_id,
                    db_slot="sales_smoke",
                    query_id="sales_smoke_lookup",
                    release_id=self._release_id,
                    query_type="business_lookup",
                    slot_keys=["order_id"],
                    outcome="denied",
                    reason="access_denied:" + ",".join(exc.denied_fields),
                    latency_ms=_elapsed_ms(started),
                )
            )
            yield WarningEvent(code="access_denied", message=_ACCESS_DENIED_TEXT)
            yield AnswerDeltaEvent(content=_ACCESS_DENIED_TEXT)
            return
        self._record_audit(
            AuditRecord(
                request_id=request_id,
                db_slot="sales_smoke",
                query_id=query.query_id,
                release_id=self._release_id,
                query_type="business_lookup",
                slot_keys=["order_id"],
                row_count=len(result.rows),
                outcome="ok",
                reason="ok",
                latency_ms=_elapsed_ms(started),
            )
        )
        if not result.rows:
            yield AnswerDeltaEvent(content="未找到该订单。")
            return
        yield TableEvent(columns=result.columns, rows=result.rows, table_name="订单查询")
        yield AnswerDeltaEvent(content=f"查询到 {len(result.rows)} 条订单记录。")

    def _execute_governed_query(self, query: SqlQuery) -> list[list[Any]]:
        uri = f"file:{self._database_path.as_posix()}?mode=ro"
        with sqlite3.connect(uri, uri=True) as connection:
            return [list(row) for row in connection.execute(query.sql, query.params).fetchall()]

    def _record_audit(self, record: AuditRecord) -> None:
        try:
            self._sink.record_audit(record)
        except Exception:
            return None

    def _generator_callable(self) -> Callable[[str], str] | None:
        if self._generator is None:
            return None

        def call(prompt: str) -> str:
            evidence = EvidencePack(query="business_analytics_narrative", items=[])
            return str(self._generator.generate(prompt, evidence))

        return call

    async def _general_chat(self, request: ChatRequest) -> AsyncIterator[str]:
        if self._generator is None:
            yield _GENERAL_CHAT_FALLBACK
            return
        prompt = "你是企业智能助手的业务工作区通用对话模式。不要查询知识库或数据库。\n" + (
            f"user: {request.message}"
        )
        evidence = EvidencePack(query=request.message, items=[])
        try:
            stream_generate = getattr(self._generator, "stream_generate", None)
            if callable(stream_generate):
                for chunk in stream_generate(prompt, evidence):
                    if chunk:
                        yield str(chunk)
                        await anyio.lowlevel.checkpoint()
                return
            text = await anyio.to_thread.run_sync(self._generator.generate, prompt, evidence)
            if text:
                yield str(text)
        except Exception:
            yield "当前模型服务暂时不可用，请稍后再试。"


def _warning_text(code: str) -> str:
    return {
        "access_denied": _ACCESS_DENIED_TEXT,
        "analytics_execution_failed": _ANALYTICS_UNAVAILABLE_TEXT,
        "analytics_plan_missing": _CLARIFY_TEXT,
        "field_access_filtered": "部分无权限字段已由后端过滤。",
    }.get(code, code)


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _utc_now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
