"""Business Workspace lookup and descriptive analytics over the Smoke Dataset."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import anyio
from pydantic import BaseModel, Field

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.legacy_authorization_policy_adapter import (
    AnalyticsDataPolicy,
    LEGACY_AUTHORIZATION_POLICY,
)

from app.domain.analytics.narrative import (
    CAUSAL_BOUNDARY_MESSAGE,
    NarrativeGenerator,
    NarrativeMode,
)
from app.domain.analytics.analysis_trace import build_analysis_trace
from app.domain.analytics.conversation_context import (
    ClarificationOption,
    clarification_options,
    resolve_follow_up,
)
from app.domain.analytics.enrichment import EnrichmentConfig, KnowledgeEnricher
from app.domain.analytics.planner import (
    AnalyticsQueryPlan,
    AnalyticsPlanner,
    AnalyticsRouterDecision,
)
from app.domain.analytics.query_builder import (
    AnalyticsAccessDenied,
    build_analytics_query,
    build_lookup_query,
    restrict_plan_for_role,
)
from app.domain.analytics.query_budget import (
    QueryBudget,
    QueryBudgetExceeded,
    budget_message,
    enforce_plan_budget,
    enforce_row_budget,
)
from app.domain.analytics.product_identity import ProductIdentity
from app.domain.analytics.product_knowledge_binding import (
    ProductBindingResolution,
    ProductKnowledgeRegistry,
)
from app.domain.analytics.source_version import file_source_version
from app.domain.analytics.statistical import (
    StructuredAnalysisResult,
    analyze_rows,
    apply_structured_result_policy,
)
from app.domain.db.result_formatter import format_result
from app.domain.db.models import DbResultDTO
from app.domain.db.result_policy import apply_result_policy
from app.domain.db.sql_builder import SqlQuery
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import NullSink, ObservabilitySink
from app.domain.generation.answer_presentation import CHAT_PRESENTATION_GUIDANCE
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.retrieval.evidence import EvidencePack
from app.domain.workspace.models import BusinessCapability
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.events import (
    ErrorEvent,
    AnswerDeltaEvent,
    DoneEvent,
    StartEvent,
    TableEvent,
    TableSourceMeta,
    WarningEvent,
)

_DEFAULT_SMOKE_DB = Path(__file__).resolve().parents[3] / "data" / "sales_smoke.db"
_CAPABILITY_NOT_READY_TEXT = "该业务能力尚未开放，当前无法处理此类请求。"
_CLARIFY_TEXT = "请补充您希望处理的业务问题，例如订单、销售统计或报表需求。"
_GENERAL_CHAT_FALLBACK = "业务工作区当前支持通用对话、Smoke 业务查询和描述性分析。"
_ACCESS_DENIED_TEXT = "当前角色无权访问所请求的业务字段。"
_ANALYTICS_UNAVAILABLE_TEXT = "描述性分析暂时不可用，请稍后重试。"
_UNBOUND_LEGACY_SOURCE = "legacy_business_source_unbound"
_UNBOUND_LEGACY_SOURCE_TEXT = (
    "此历史分析入口尚未接入当前数据授权，暂时无法返回业务数据。请通过智能对话使用已授权的数据来源。"
)
_ORDER_ID_RE = re.compile(r"\b(?:SM\d{10,}|RD\d{8,16})\b", re.IGNORECASE)
_READABLE_REPORT_TOKENS = ("\u6708\u62a5", "\u5468\u62a5", "\u62a5\u8868", "\u62a5\u544a", "report")
_READABLE_REPORT_ACTION_TOKENS = (
    "\u751f\u6210",
    "\u5236\u4f5c",
    "\u7f16\u5236",
    "\u5bfc\u51fa",
    "\u51fa\u5177",
    "\u505a\u4e00\u4efd",
    "\u6574\u7406\u6210",
)
_READABLE_ANALYTICS_TOKENS = (
    "\u9500\u552e\u989d",
    "\u9500\u91cf",
    "\u9500\u552e\u6570\u91cf",
    "\u8ba2\u5355\u6570",
    "\u5ba2\u5355\u4ef7",
    "\u8ba2\u5355\u91d1\u989d",
    "\u8d8b\u52bf",
    "\u540c\u6bd4",
    "\u73af\u6bd4",
    "\u6392\u540d",
    "\u5360\u6bd4",
    "\u7edf\u8ba1",
    "\u5206\u6790",
    "\u4e3a\u4ec0\u4e48",
    "\u4e3a\u4f55",
)
_READABLE_LOOKUP_TOKENS = (
    "\u8ba2\u5355",
    "\u8fd0\u5355",
    "\u67e5\u8be2",
    "\u67e5\u4e00\u4e2a",
    "lookup",
)


class BusinessAnalyticsRequest(BaseModel):
    message: str
    session_id: str = "default"
    narrative_mode: NarrativeMode = "template"
    routing_trace_id: UUID | None = None


class AnalyticsSourceMetadata(BaseModel):
    source_profile: Literal["smoke", "validation_snapshot"] = "smoke"
    source_name: str = "Sales Smoke Dataset"
    production_binding_enabled: bool = False
    limitations: list[str] = Field(default_factory=list)


class AnalysisDetailSummary(BaseModel):
    detail_id: str
    plan_id: str
    source_version: str
    data_as_of: datetime
    total_rows: int
    columns: list[str]
    page_size: int = 50


class AnalysisDetailPage(AnalysisDetailSummary):
    offset: int
    limit: int
    rows: list[list[Any]]


class FrozenAnalysisPayload(BaseModel):
    plan: AnalyticsQueryPlan
    result: StructuredAnalysisResult
    narrative: str
    detail: AnalysisDetailPage
    source: AnalyticsSourceMetadata
    trace_id: str
    role: str


class AnalyticsCapabilitiesResponse(BaseModel):
    metric_ids: list[str]
    dimension_ids: list[str]
    time_expressions: list[str]
    recommended_questions: list[str]
    source: AnalyticsSourceMetadata


class BusinessAnalyticsResponse(BaseModel):
    decision: AnalyticsRouterDecision
    result: StructuredAnalysisResult | None = None
    narrative: str
    narrative_mode: NarrativeMode = "template"
    fallback_used: bool = False
    warnings: list[str] = Field(default_factory=list)
    source: AnalyticsSourceMetadata = Field(default_factory=AnalyticsSourceMetadata)
    detail: AnalysisDetailSummary | None = None
    clarifications: list[ClarificationOption] = Field(default_factory=list)
    trace_id: str | None = None


@dataclass(frozen=True)
class _DetailHandle:
    summary: AnalysisDetailSummary
    role: str
    actor_id: str | None
    authorization_revision: int | None
    rows: tuple[tuple[Any, ...], ...]
    plan: AnalyticsQueryPlan
    result: StructuredAnalysisResult
    narrative: str
    trace_id: str


@dataclass(frozen=True)
class _ConversationHandle:
    plan: AnalyticsQueryPlan
    updated_at: float


@dataclass(frozen=True)
class _BusinessAccess:
    role: str
    actor_id: str | None
    authorization_revision: int | None


def _resolve_business_access(
    *,
    actor: AuthorizationContext | None,
    role: str | None,
) -> _BusinessAccess:
    if actor is not None and role is not None:
        raise ValueError("business access accepts actor or role, not both")
    if actor is not None:
        policy = LEGACY_AUTHORIZATION_POLICY.analytics_data_policy(actor)
        if policy is AnalyticsDataPolicy.FULL:
            resolved_role = LEGACY_AUTHORIZATION_POLICY.legacy_role(actor)
        elif policy is AnalyticsDataPolicy.SUMMARY:
            resolved_role = "viewer"
        else:
            resolved_role = "denied"
        return _BusinessAccess(
            role=resolved_role,
            actor_id=actor.actor_id,
            authorization_revision=actor.authorization_revision,
        )
    normalized_role = str(role or "").strip()
    if not normalized_role:
        raise ValueError("business access requires a server authorization context")
    return _BusinessAccess(
        role=normalized_role,
        actor_id=None,
        authorization_revision=None,
    )


class BusinessCapabilityRouter:
    def resolve(self, message: str) -> BusinessCapability:
        normalized = message.strip().lower()
        if len(normalized) <= 1:
            return "clarify"
        if any(token in normalized for token in _READABLE_REPORT_TOKENS) and any(
            token in normalized for token in _READABLE_REPORT_ACTION_TOKENS
        ):
            return "report_generation"
        if any(token in normalized for token in _READABLE_ANALYTICS_TOKENS):
            return "descriptive_analytics"
        if _ORDER_ID_RE.search(message) or any(
            token in normalized for token in _READABLE_LOOKUP_TOKENS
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
        retrieval_service: Any | None = None,
        enrichment_config: EnrichmentConfig | Mapping[str, Any] | None = None,
        product_registry: ProductKnowledgeRegistry | None = None,
        source_profile: Literal["smoke", "validation_snapshot"] = "smoke",
        source_name: str = "Sales Smoke Dataset",
        source_limitations: list[str] | None = None,
        query_budget: QueryBudget | None = None,
        compact_date_range_enabled: bool = False,
        relative_time_enabled: bool = False,
        source_reference_date: date | None = None,
        enterprise_resource_authorization_enabled: bool = False,
    ) -> None:
        self._generator = generator
        self._database_path = Path(database_path).resolve()
        self._sink = observability_sink or NullSink()
        self._release_id = release_id
        self._enterprise_resource_authorization_enabled = enterprise_resource_authorization_enabled
        self._source_reference_date = source_reference_date or resolve_source_reference_date(
            self._database_path
        )
        self._relative_time_enabled = relative_time_enabled
        planner_environment: Literal["smoke", "validation_snapshot"] = source_profile
        self._planner = planner or AnalyticsPlanner(
            reference_date=self._source_reference_date,
            environment=planner_environment,
            compact_date_range_enabled=compact_date_range_enabled,
            relative_time_enabled=relative_time_enabled,
        )
        self._router = BusinessCapabilityRouter()
        self._narrative = NarrativeGenerator(narrative_llm or self._generator_callable())
        self._narrative_mode = narrative_mode
        self._retrieval_service = retrieval_service
        self._product_registry = product_registry or ProductKnowledgeRegistry()
        self._source = AnalyticsSourceMetadata(
            source_profile=source_profile,
            source_name=source_name,
            limitations=source_limitations or [],
        )
        self._query_budget = query_budget or QueryBudget()
        self._source_semaphore = threading.BoundedSemaphore(self._query_budget.source_concurrency)
        self._source_version = file_source_version(self._database_path)
        self._detail_handles: OrderedDict[str, _DetailHandle] = OrderedDict()
        self._conversation_contexts: OrderedDict[tuple[str, str, str, str], _ConversationHandle] = (
            OrderedDict()
        )
        config = (
            enrichment_config
            if isinstance(enrichment_config, EnrichmentConfig)
            else EnrichmentConfig.model_validate(enrichment_config or {})
        )
        self._enricher = KnowledgeEnricher(
            config,
            retrieve_citations=(
                self._retrieve_knowledge_citations if retrieval_service is not None else None
            ),
        )

    def capabilities(
        self,
        *,
        actor: AuthorizationContext | None = None,
        role: str | None = None,
    ) -> AnalyticsCapabilitiesResponse:
        access = _resolve_business_access(actor=actor, role=role)
        role = access.role
        if self._enterprise_resource_authorization_enabled:
            return AnalyticsCapabilitiesResponse(
                metric_ids=[],
                dimension_ids=[],
                time_expressions=[],
                recommended_questions=[],
                source=self._source.model_copy(
                    update={
                        "limitations": [*self._source.limitations, _UNBOUND_LEGACY_SOURCE_TEXT],
                    }
                ),
            )
        metrics = (
            ["order_count"]
            if role == "viewer"
            else [
                "sales_amount_total",
                "order_count",
                "avg_order_value",
                "sales_quantity_total",
            ]
        )
        dimensions = ["time"]
        if self._source.source_profile == "smoke" and role != "viewer":
            dimensions.extend(["customer", "product", "region"])
        year = self._source_reference_date.year
        metric_phrase = "订单数" if metrics == ["order_count"] else "销售额"
        questions = [
            f"{year}年{metric_phrase}是多少？",
            f"按月分析{year}年{metric_phrase}趋势",
            f"{year}年第一季度订单数是多少？",
            f"对比{max(year - 1, 1)}年和{year}年{metric_phrase}",
        ]
        time_expressions = ["年", "半年", "季度", "月", "最近N个月", "自定义日期范围"]
        if self._relative_time_enabled:
            time_expressions.extend(
                [
                    "今天/昨天",
                    "本周/上周",
                    "本月/上个月",
                    "本季度/上季度",
                    "去年/前年",
                    "过去N天/月/年",
                ]
            )
            questions.append("生成上个月销售报表")
        return AnalyticsCapabilitiesResponse(
            metric_ids=metrics,
            dimension_ids=dimensions,
            time_expressions=time_expressions,
            recommended_questions=questions,
            source=self._source,
        )

    async def stream(
        self,
        request: ChatRequest,
        *,
        role: str,
        context_packet: Any | None = None,
        request_id: str | None = None,
        capability_result_observer: Callable[[str, Any, int], None] | None = None,
    ) -> AsyncIterator[BaseModel]:
        # Batch 1 only transports the shared packet across the workspace
        # boundary. Business planning consumes it in the next Batch 1 task.
        del context_packet
        request_id = request_id or str(uuid.uuid4())
        workspace_trace_id = str(request.routing_trace_id) if request.routing_trace_id else None
        started = time.monotonic()
        yield StartEvent(
            request_id=request_id,
            session_id=request.session_id,
            timestamp=_utc_now_iso(),
        )

        capability = self._router.resolve(request.message)
        if capability == "descriptive_analytics":
            capability_started = time.monotonic()
            response = await self.analyze(
                BusinessAnalyticsRequest(
                    message=request.message,
                    session_id=request.session_id,
                    narrative_mode=self._narrative_mode,
                    routing_trace_id=request.routing_trace_id,
                ),
                role=role,
                request_id=request_id,
            )
            if response.result is not None and capability_result_observer is not None:
                try:
                    capability_result_observer(
                        "descriptive_analytics",
                        response.result,
                        _elapsed_ms(capability_started),
                    )
                except Exception:
                    pass
            for warning in response.warnings:
                yield WarningEvent(code=warning, message=_warning_text(warning))
            if response.result is not None:
                for table in response.result.tables:
                    yield TableEvent(
                        columns=list(table["columns"]),
                        rows=[list(row) for row in table["rows"]],
                        table_name=str(table.get("title") or "分析结果"),
                        source=TableSourceMeta(
                            source_kind="analytics",
                            source_profile=self._source.source_profile,
                            source_id=self._source.source_profile,
                            source_name=self._source.source_name,
                        ),
                    )
            yield AnswerDeltaEvent(content=response.narrative)
        elif capability == "business_lookup":
            async for event in self._stream_lookup(
                request.message,
                role=role,
                request_id=request_id,
                workspace_trace_id=workspace_trace_id,
                capability_result_observer=capability_result_observer,
            ):
                yield event
        elif capability == "report_generation":
            yield WarningEvent(code="capability_not_ready", message=_CAPABILITY_NOT_READY_TEXT)
            yield AnswerDeltaEvent(content=_CAPABILITY_NOT_READY_TEXT)
        elif capability == "clarify":
            yield AnswerDeltaEvent(content=_CLARIFY_TEXT)
        else:
            try:
                async for content in self._general_chat(request):
                    yield AnswerDeltaEvent(content=content)
            except EgressPolicyDenied:
                raise
            except Exception:
                yield ErrorEvent(
                    code="BUSINESS_CHAT_GENERATION_FAILED",
                    message="本次回答未生成完整，请稍后再试。",
                )

        yield DoneEvent(request_id=request_id, latency_ms=_elapsed_ms(started))

    async def analyze(
        self,
        request: BusinessAnalyticsRequest,
        *,
        actor: AuthorizationContext | None = None,
        role: str | None = None,
        request_id: str | None = None,
    ) -> BusinessAnalyticsResponse:
        access = _resolve_business_access(actor=actor, role=role)
        role = access.role
        audit_request_id = request_id or str(uuid.uuid4())
        workspace_trace_id = str(request.routing_trace_id) if request.routing_trace_id else None
        started = time.monotonic()
        if self._enterprise_resource_authorization_enabled:
            self._record_compatibility_denial("descriptive_analytics", audit_request_id)
            return BusinessAnalyticsResponse(
                decision=AnalyticsRouterDecision(
                    capability="descriptive_analytics",
                    confidence="rule",
                    plan=None,
                    reason=_UNBOUND_LEGACY_SOURCE,
                ),
                narrative=_UNBOUND_LEGACY_SOURCE_TEXT,
                narrative_mode=request.narrative_mode,
                warnings=["access_denied"],
                source=self._source,
                trace_id=audit_request_id,
            )
        decision = self._planner.decide(request.message, role=role)
        if decision.reason == "causal_question_boundary":
            return BusinessAnalyticsResponse(
                decision=decision,
                narrative=CAUSAL_BOUNDARY_MESSAGE,
                narrative_mode=request.narrative_mode,
                source=self._source,
                trace_id=audit_request_id,
            )
        actor_scope = access.actor_id or f"legacy-role:{role}"
        context_key = (actor_scope, request.session_id, role, self._source_version)
        previous = self._active_context(context_key)
        if decision.plan is None and decision.reason in {
            "missing_year",
            "missing_time_range",
            "no_analytics_signal",
        }:
            resolution = resolve_follow_up(
                request.message,
                previous_plan=previous.plan if previous else None,
                reference_date=self._source_reference_date,
                relative_time_enabled=self._relative_time_enabled,
            )
            if resolution.plan is not None:
                derived = resolution.plan.model_copy(
                    update={
                        "plan_id": f"analytics-{uuid.uuid4().hex[:12]}",
                        "requested_by_role": role,
                    },
                    deep=True,
                )
                decision = self._planner.validate_derived_plan(derived, reason=resolution.reason)
        if decision.plan is None:
            return BusinessAnalyticsResponse(
                decision=decision,
                narrative=_CLARIFY_TEXT,
                narrative_mode=request.narrative_mode,
                warnings=["analytics_plan_missing"],
                source=self._source,
                clarifications=clarification_options(
                    decision.reason,
                    reference_date=self._source_reference_date,
                    has_context=previous is not None,
                ),
                trace_id=audit_request_id,
            )

        decision, product_resolution = self._bind_product_identity(decision, request.message)
        if decision.plan is None:
            return BusinessAnalyticsResponse(
                decision=decision,
                narrative="当前数据源尚未开放该产品维度，已停止知识检索。",
                narrative_mode=request.narrative_mode,
                warnings=[decision.reason, product_resolution.reason],
                source=self._source,
                clarifications=clarification_options(
                    decision.reason,
                    reference_date=self._source_reference_date,
                    has_context=previous is not None,
                ),
                trace_id=audit_request_id,
            )
        product_binding = (
            product_resolution.identity if product_resolution.status == "resolved" else None
        )

        try:
            permitted_plan, denied_fields = restrict_plan_for_role(decision.plan, role=role)
            enforce_plan_budget(permitted_plan, self._query_budget)
            query = build_analytics_query(permitted_plan)
            rows = await anyio.to_thread.run_sync(self._execute_governed_query, query)
            enforce_row_budget(len(rows), self._query_budget)
            result = analyze_rows(
                permitted_plan,
                columns=query.columns,
                rows=rows,
                source_query_id=query.query_id,
                data_as_of=datetime.combine(
                    self._source_reference_date,
                    datetime_time.max,
                    tzinfo=timezone(timedelta(hours=8), name="Asia/Shanghai"),
                ),
            )
            result = apply_structured_result_policy(result, plan=permitted_plan, role=role)
            narrative = self._narrative.generate(
                result,
                permitted_plan,
                mode=request.narrative_mode,
                source_name=self._source.source_name,
            )
            result = self._enricher.enrich(
                result,
                permitted_plan,
                product_binding=product_binding,
            )
            if self._enricher.config.enabled:
                result = result.model_copy(
                    update={
                        "analysis_trace": build_analysis_trace(
                            permitted_plan,
                            result,
                            product_binding_status=product_resolution.status,
                        )
                    }
                )
            detail = self._register_detail(
                permitted_plan,
                role=role,
                actor_id=access.actor_id,
                authorization_revision=access.authorization_revision,
                query=query,
                rows=rows,
                data_as_of=result.data_as_of,
                result=result,
                narrative=narrative.text,
                trace_id=audit_request_id,
            )
        except QueryBudgetExceeded as exc:
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    workspace_trace_id=workspace_trace_id,
                    db_slot="sales_smoke",
                    query_id=decision.plan.plan_id,
                    release_id=self._release_id,
                    query_type="descriptive_analytics",
                    slot_keys=list(decision.plan.filters),
                    row_count=0,
                    outcome="denied",
                    reason=exc.code,
                    latency_ms=_elapsed_ms(started),
                )
            )
            return BusinessAnalyticsResponse(
                decision=decision,
                narrative=budget_message(exc),
                narrative_mode=request.narrative_mode,
                warnings=["query_budget_exceeded", exc.code],
                source=self._source,
                trace_id=audit_request_id,
            )
        except AnalyticsAccessDenied as exc:
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    workspace_trace_id=workspace_trace_id,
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
                source=self._source,
                trace_id=audit_request_id,
            )
        except Exception:
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    workspace_trace_id=workspace_trace_id,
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
                source=self._source,
                trace_id=audit_request_id,
            )

        warnings = ["field_access_filtered"] if denied_fields else []
        if "product" in permitted_plan.dimension_ids and product_resolution.status != "resolved":
            warnings.append(product_resolution.reason)
        enrichment = result.knowledge_enrichment
        if enrichment is not None and enrichment.status != "available":
            warnings.append(f"knowledge_enrichment_{enrichment.status}")
        self._remember_context(context_key, permitted_plan)
        self._record_audit(
            AuditRecord(
                request_id=audit_request_id,
                workspace_trace_id=workspace_trace_id,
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
            source=self._source,
            detail=detail,
            trace_id=audit_request_id,
        )

    def _active_context(
        self,
        key: tuple[str, str, str, str],
    ) -> _ConversationHandle | None:
        handle = self._conversation_contexts.get(key)
        if handle is None:
            return None
        if time.monotonic() - handle.updated_at > 1800:
            del self._conversation_contexts[key]
            return None
        self._conversation_contexts.move_to_end(key)
        return handle

    def _bind_product_identity(
        self,
        decision: AnalyticsRouterDecision,
        message: str,
    ) -> tuple[AnalyticsRouterDecision, ProductBindingResolution]:
        plan = decision.plan
        if plan is None:
            return decision, ProductBindingResolution(
                status="not_found",
                reason="product_identity_not_requested",
            )
        if plan.product_master_id:
            identity = self._product_registry.by_master_id(plan.product_master_id)
            if identity is not None and identity.enabled:
                return decision, ProductBindingResolution(
                    status="resolved",
                    identity=identity,
                    candidate_ids=[identity.product_master_id],
                    reason="product_identity_enabled",
                )
        resolution = self._product_registry.resolve(message)
        if resolution.status != "resolved" or resolution.identity is None:
            return decision, resolution
        identity = resolution.identity
        bound = plan.model_copy(
            update={
                "dimension_ids": list(dict.fromkeys([*plan.dimension_ids, "product"])),
                "product_master_id": identity.product_master_id,
                "source_product_ids": list(identity.source_product_ids),
            },
            deep=True,
        )
        validated = self._planner.validate_derived_plan(bound, reason=decision.reason)
        return validated, resolution

    def _remember_context(
        self,
        key: tuple[str, str, str, str],
        plan: AnalyticsQueryPlan,
    ) -> None:
        self._conversation_contexts[key] = _ConversationHandle(
            plan=plan.model_copy(deep=True),
            updated_at=time.monotonic(),
        )
        self._conversation_contexts.move_to_end(key)
        while len(self._conversation_contexts) > 256:
            self._conversation_contexts.popitem(last=False)

    def get_details(
        self,
        detail_id: str,
        *,
        actor: AuthorizationContext | None = None,
        role: str | None = None,
        offset: int = 0,
        limit: int = 50,
        request_id: str | None = None,
    ) -> AnalysisDetailPage:
        """Read an immutable, role-bound projection; never reinterpret client filters."""

        self._require_bound_compatibility_source("descriptive_analytics_detail", request_id)
        access = _resolve_business_access(actor=actor, role=role)
        role = access.role
        started = time.monotonic()
        handle = self._detail_handles.get(detail_id)
        if handle is None:
            self._record_detail_audit(
                request_id=request_id,
                detail_id=detail_id,
                role=role,
                outcome="denied",
                reason="detail_not_found",
                row_count=0,
                started=started,
            )
            raise KeyError(detail_id)
        if handle.role != role:
            self._record_detail_audit(
                request_id=request_id,
                detail_id=detail_id,
                role=role,
                outcome="denied",
                reason="detail_role_mismatch",
                row_count=0,
                started=started,
            )
            raise AnalyticsAccessDenied(
                "detail handle belongs to a different role",
                denied_fields=handle.summary.columns,
            )
        if handle.actor_id is not None and handle.actor_id != access.actor_id:
            self._record_detail_audit(
                request_id=request_id,
                detail_id=detail_id,
                role=role,
                outcome="denied",
                reason="detail_actor_mismatch",
                row_count=0,
                started=started,
            )
            raise AnalyticsAccessDenied(
                "detail handle belongs to a different actor",
                denied_fields=handle.summary.columns,
            )
        if (
            handle.authorization_revision is not None
            and handle.authorization_revision != access.authorization_revision
        ):
            self._record_detail_audit(
                request_id=request_id,
                detail_id=detail_id,
                role=role,
                outcome="denied",
                reason="detail_authorization_revision_changed",
                row_count=0,
                started=started,
            )
            raise AnalyticsAccessDenied(
                "detail handle authorization has changed",
                denied_fields=handle.summary.columns,
            )

        bounded_limit = min(max(limit, 1), 100)
        bounded_offset = max(offset, 0)
        page_rows = handle.rows[bounded_offset : bounded_offset + bounded_limit]
        self._record_detail_audit(
            request_id=request_id,
            detail_id=detail_id,
            role=role,
            outcome="ok",
            reason="ok",
            row_count=len(page_rows),
            started=started,
        )
        return AnalysisDetailPage(
            **handle.summary.model_dump(),
            offset=bounded_offset,
            limit=bounded_limit,
            rows=[list(row) for row in page_rows],
        )

    def get_frozen_analysis(
        self,
        detail_id: str,
        *,
        actor: AuthorizationContext | None = None,
        role: str | None = None,
    ) -> FrozenAnalysisPayload:
        self._require_bound_compatibility_source("descriptive_analytics_freeze")
        access = _resolve_business_access(actor=actor, role=role)
        role = access.role
        handle = self._detail_handles.get(detail_id)
        if handle is None:
            raise KeyError(detail_id)
        if handle.role != role:
            raise AnalyticsAccessDenied(
                "detail handle belongs to a different role",
                denied_fields=handle.summary.columns,
            )
        if handle.actor_id is not None and handle.actor_id != access.actor_id:
            raise AnalyticsAccessDenied(
                "detail handle belongs to a different actor",
                denied_fields=handle.summary.columns,
            )
        if (
            handle.authorization_revision is not None
            and handle.authorization_revision != access.authorization_revision
        ):
            raise AnalyticsAccessDenied(
                "detail handle authorization has changed",
                denied_fields=handle.summary.columns,
            )
        detail = AnalysisDetailPage(
            **handle.summary.model_dump(),
            offset=0,
            limit=handle.summary.total_rows or 1,
            rows=[list(row) for row in handle.rows],
        )
        return FrozenAnalysisPayload(
            plan=handle.plan.model_copy(deep=True),
            result=handle.result.model_copy(deep=True),
            narrative=handle.narrative,
            detail=detail,
            source=self._source,
            trace_id=handle.trace_id,
            role=role,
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
        self,
        message: str,
        *,
        role: str,
        request_id: str,
        workspace_trace_id: str | None = None,
        capability_result_observer: Callable[[str, Any, int], None] | None = None,
    ) -> AsyncIterator[BaseModel]:
        started = time.monotonic()
        if self._enterprise_resource_authorization_enabled:
            self._record_compatibility_denial("business_lookup", request_id)
            yield WarningEvent(code="access_denied", message=_UNBOUND_LEGACY_SOURCE_TEXT)
            yield AnswerDeltaEvent(content=_UNBOUND_LEGACY_SOURCE_TEXT)
            return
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
                    workspace_trace_id=workspace_trace_id,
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
                workspace_trace_id=workspace_trace_id,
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
        if capability_result_observer is not None:
            try:
                capability_result_observer(
                    "business_lookup",
                    result,
                    _elapsed_ms(started),
                )
            except Exception:
                pass
        if not result.rows:
            yield AnswerDeltaEvent(content="未找到该订单。")
            return
        yield TableEvent(
            columns=result.columns,
            rows=result.rows,
            table_name="订单查询",
            source=TableSourceMeta(
                source_kind="database",
                source_profile=self._source.source_profile,
                source_id=str(result.query_meta.get("db_slot") or self._source.source_profile),
                source_name=self._source.source_name,
            ),
        )
        yield AnswerDeltaEvent(content=f"查询到 {len(result.rows)} 条订单记录。")

    def _execute_governed_query(self, query: SqlQuery) -> list[list[Any]]:
        self._require_bound_compatibility_source("legacy_business_sql")
        if not self._source_semaphore.acquire(timeout=0.25):
            raise QueryBudgetExceeded(
                "source_concurrency_exceeded",
                "当前数据源并发查询已达上限。",
                ("稍后重试", "缩小查询范围"),
            )
        deadline = time.monotonic() + self._query_budget.db_timeout_seconds
        uri = f"file:{self._database_path.as_posix()}?mode=ro"
        try:
            with sqlite3.connect(uri, uri=True) as connection:
                connection.set_progress_handler(
                    lambda: 1 if time.monotonic() >= deadline else 0,
                    1_000,
                )
                try:
                    return [
                        list(row) for row in connection.execute(query.sql, query.params).fetchall()
                    ]
                except sqlite3.OperationalError as exc:
                    if time.monotonic() >= deadline:
                        raise QueryBudgetExceeded(
                            "database_timeout",
                            "数据库查询超时。",
                            ("缩小到季度或月份", "减少 Top N"),
                        ) from exc
                    raise
        finally:
            self._source_semaphore.release()

    def _register_detail(
        self,
        plan,
        *,
        role: str,
        actor_id: str | None,
        authorization_revision: int | None,
        query: SqlQuery,
        rows: list[list[Any]],
        data_as_of: datetime,
        result: StructuredAnalysisResult,
        narrative: str,
        trace_id: str,
    ) -> AnalysisDetailSummary:
        date_index = query.columns.index("sale_date")
        in_range = [
            row
            for row in rows
            if plan.time_range.start
            <= date.fromisoformat(str(row[date_index]))
            <= plan.time_range.end
        ]
        allowed_fields = ["sale_date", "order_id", "order_status"]
        if role in {"admin", "system", "sales", "analyst"}:
            allowed_fields.extend(["sales_amount", "currency"])
        projection = apply_result_policy(
            DbResultDTO(columns=query.columns, rows=in_range, query_meta={}),
            SqlQuery(
                sql="",
                columns=query.columns,
                query_type="unknown",
                query_id=f"{plan.plan_id}:details",
                db_slot="sales_smoke",
                result_limit=0,
                allowed_fields=allowed_fields,
            ),
        )
        detail_id = uuid.uuid4().hex
        summary = AnalysisDetailSummary(
            detail_id=detail_id,
            plan_id=plan.plan_id,
            source_version=self._source_version,
            data_as_of=data_as_of,
            total_rows=len(projection.rows),
            columns=projection.columns,
        )
        self._detail_handles[detail_id] = _DetailHandle(
            summary=summary,
            role=role,
            actor_id=actor_id,
            authorization_revision=authorization_revision,
            rows=tuple(tuple(row) for row in projection.rows),
            plan=plan.model_copy(deep=True),
            result=result.model_copy(deep=True),
            narrative=narrative,
            trace_id=trace_id,
        )
        while len(self._detail_handles) > 128:
            self._detail_handles.popitem(last=False)
        return summary

    def _record_detail_audit(
        self,
        *,
        request_id: str | None,
        detail_id: str,
        role: str,
        outcome: Literal["ok", "denied"],
        reason: str,
        row_count: int,
        started: float,
    ) -> None:
        self._record_audit(
            AuditRecord(
                request_id=request_id or str(uuid.uuid4()),
                db_slot="sales_smoke",
                query_id=f"analytics_detail:{detail_id}",
                release_id=self._release_id,
                query_type="descriptive_analytics_detail",
                slot_keys=[role],
                row_count=row_count,
                outcome=outcome,
                reason=reason,
                latency_ms=_elapsed_ms(started),
            )
        )

    def _record_audit(self, record: AuditRecord) -> None:
        try:
            self._sink.record_audit(
                record.model_copy(update={"source_version": self._source_version})
            )
        except Exception:
            return None

    def _record_compatibility_denial(self, query_type: str, request_id: str | None = None) -> None:
        self._record_audit(
            AuditRecord(
                request_id=request_id or str(uuid.uuid4()),
                db_slot=self._source.source_profile,
                query_id=_UNBOUND_LEGACY_SOURCE,
                query_type=query_type,
                release_id=self._release_id,
                row_count=0,
                outcome="denied",
                reason=_UNBOUND_LEGACY_SOURCE,
                latency_ms=0,
            )
        )

    def _require_bound_compatibility_source(
        self, query_type: str, request_id: str | None = None
    ) -> None:
        if self._enterprise_resource_authorization_enabled:
            self._record_compatibility_denial(query_type, request_id)
            raise AnalyticsAccessDenied(_UNBOUND_LEGACY_SOURCE_TEXT, denied_fields=[])

    def _generator_callable(self) -> Callable[[str], str] | None:
        if self._generator is None:
            return None

        def call(prompt: str) -> str:
            evidence = EvidencePack(query="business_analytics_narrative", items=[])
            return str(self._generator.generate(prompt, evidence))

        return call

    def _retrieve_knowledge_citations(
        self,
        query: str,
        product_binding: ProductIdentity,
        max_citations: int,
    ):
        self._require_bound_compatibility_source("legacy_business_knowledge_enrichment")
        from app.api.citations import citation_items_from_evidence

        pack = self._retrieval_service.retrieve(
            query,
            product_binding.kb_id,
            top_k=max_citations,
            metadata_filter={
                "product_master_id": product_binding.product_master_id,
                "document_validity_status": "active",
            },
        )
        return citation_items_from_evidence(pack.items)[:max_citations]

    async def _general_chat(self, request: ChatRequest) -> AsyncIterator[str]:
        if self._generator is None:
            yield _GENERAL_CHAT_FALLBACK
            return
        prompt = (
            "你是企业智能助手的业务工作区通用对话模式。不要查询知识库或数据库。"
            "不要编造业务事实、数据、引用或无依据建议。\n" + CHAT_PRESENTATION_GUIDANCE + "\n"
            f"user: {request.message}"
        )
        evidence = EvidencePack(query=request.message, items=[])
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


def resolve_source_reference_date(database_path: Path) -> date:
    """Resolve relative periods from the latest valid source row, not today."""

    uri = f"file:{database_path.as_posix()}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True) as connection:
            value = connection.execute(
                "SELECT MAX(sale_date) FROM sales_orders WHERE order_status = ?",
                ("completed",),
            ).fetchone()[0]
    except (OSError, sqlite3.Error, TypeError):
        value = None
    return date.fromisoformat(str(value)) if value else date(2025, 12, 31)
