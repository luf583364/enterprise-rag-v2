"""Chat orchestrator for the frozen event contract.

P3 wires two-stage routing into the chat stream. Domain routing, retrieval, and
DB query semantics stay in their own modules; this layer only coordinates the
event sequence and maps internal results to public DTOs.
"""

from __future__ import annotations

from app.application.conversation.server_memory_service import AnalysisTurn
from app.domain.query_routing.analysis_binding import AnalysisAnchorV1

from app.application.analysis.goal_analysis_handoff import build_goal_analysis_request_v7
from app.application.analysis.goal_supplement_handoff import (
    build_goal_supplement_analysis_request,
    build_goal_supplement_delivery_request,
)
from app.application.delivery.goal_delivery_projection import build_goal_delivery_request_v7
from app.domain.generation.answer_presentation import CHAT_PRESENTATION_GUIDANCE
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError

import logging
import re
import time
import traceback
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from functools import partial
from typing import Any, Literal

import anyio
from pydantic import BaseModel, TypeAdapter, ValidationError
from starlette.concurrency import iterate_in_threadpool

from app.api.citations import (
    citation_items_from_db_result,
    citation_items_from_evidence,
)
from app.application.orchestration.answer_service import (
    AnswerResult,
    AnswerService,
    AnswerStream,
    AuthorizedResourceRetrievalError,
)
from app.application.orchestration.attachment_primary_dispatcher import (
    AttachmentPrimaryDispatcherError,
)
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftReviewV1,
)
from app.application.analysis.attachment_semantic_failures import attachment_failure_message
from app.application.execution.authorized_resource_routing_service import (
    AuthorizedResourceRoutingError,
    AuthorizedResourceRoutingService,
    ResourceRoutingDecision,
)
from app.application.data_services.business_service import BusinessService
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.goal_selection import (
    GoalSelectionRequestV1,
    GoalSelectionResultV1,
    GoalExecutionSelectionBatchV1,
)
from app.domain.agent_run.goal_selection_analysis import GoalDeliveryProjectionV4
from app.application.orchestration.supervisor_task_plan import SupervisorTaskPlanV1
from app.application.orchestration.material_lookup import MaterialLookupRuntime
from app.domain.agent_run.material_lookup import MaterialFailure
from app.application.execution.capability_result_capture import capture_capability_result
from app.application.execution.goal_execution_control import (
    GoalExecutionControl,
    GOAL_EXECUTION_REFUSED_REASON,
)
from app.application.data_services.db_service import DbService
from app.application.orchestration.governed_record_lookup_primary import (
    GovernedRecordLookupPrimaryError,
)
from app.application.delivery.attachment_delivery_access import AttachmentDeliveryAccessDenied
from app.application.execution.execution_progress import (
    ExecutionProgress,
    ObservedResult,
    ReportSummaryReadyV1,
    VerifiedSectionReadyV1,
    observe_phase,
    stream_execution_progress,
)
from app.application.delivery.sse import answer_delta_chunks as _answer_delta_chunks
from app.application.observability.query_log_stream import RETRIEVAL_SKIPPED_PLANNERS
from app.application.orchestration.knowledge_agent_exchange import KnowledgeEvidenceReady
from app.application.orchestration.document_rag_primary_runtime import (
    DocumentRagPrimaryError,
    DocumentRagPrimaryResult,
    DocumentRagPrimaryRuntime,
    document_compatibility_text,
)
from app.application.orchestration.web_search_primary import WebSearchPrimaryError
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntent,
    LegacyExecutionIntentAdapter,
    LegacyExecutionIntentDenied,
)
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.execution.goal_knowledge_search_tool import CatalogTopicReviewReader
from app.domain.agent_run.goal_catalog_analysis import analyze_goal_catalog
from app.domain.agent_run.goal_catalog_delivery import (
    GoalCatalogDeliveryProjectionV1,
    project_goal_catalog,
)
from app.domain.evidence.goal_catalog import govern_goal_catalog
from app.domain.query_routing.scope_grant import has_structured_file_lookup_binding
from app.domain.agent_run.goal_execution_resolution import (
    GoalExecutionResolution,
    TARGET_BY_LEGACY_ROUTE,
)
from app.application.observability.replay_service import ReplayCaptureContext, ReplayCaptureService
from app.application.query_routing.route_plan_service import RoutePlanService, RoutePlanningResult
from app.application.query_routing.multi_goal_route_plan_validator import (
    validate_unmapped_rejection,
)
from app.application.orchestration.orchestration_runtime import GoalOrchestrationRuntime
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.evidence.goal_evidence_status import (
    build_goal_evidence_status_batch,
    goal_business_date_unknown,
)
from app.application.evidence.goal_document_admission_context import (
    GoalBusinessDateReader,
    GoalTopicReviewReader,
    require_current_goal_business_dates,
    require_current_goal_topics,
)
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    GoalDocumentAdmissionContextV4,
    GoalDocumentAdmissionContextV5,
    GoalDocumentAdmissionContextV6,
)
from app.domain.evidence.goal_evidence_status import (
    GoalEvidenceStatusBatchV1,
    GoalEvidenceStatusBatchV2,
)
from app.application.analysis.goal_analysis_handoff import (
    build_goal_analysis_request,
    build_goal_analysis_request_v2,
    build_goal_analysis_request_v3,
    build_goal_analysis_request_v4,
    build_goal_analysis_request_v5,
)
from app.application.analysis.goal_document_analysis import analyze_goal_documents
from app.domain.query_routing.intent_taxonomy import bound_point_difference
from app.application.delivery.goal_verified_section_delivery import (
    goal_verified_section_consumer,
    revalidate_goal_knowledge_scope,
)
from app.application.delivery.goal_delivery_projection import (
    GOAL_FAILURE_MESSAGES,
    lf_period_coverage_message,
    LF_ANALYTICS_FAILURE_MESSAGES,
    build_goal_delivery_request,
    build_goal_delivery_request_v2,
    build_goal_delivery_request_v3,
    build_goal_delivery_request_v4,
    build_goal_delivery_request_v5,
    project_goal_delivery,
    project_goal_delivery_answer_view,
    render_goal_delivery_entry,
    render_goal_delivery_text,
    unmapped_requirement_message,
)
from app.domain.agent_run.goal_delivery import GoalDeliveryProjectionV1, GoalDeliveryRequestV3
from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV2,
    independent_analytics_with_empty_search,
    project_goal_composite_answer_view,
)
from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.delivery.goal_composite_delivery_projection import (
    render_goal_composite_delivery_text,
)
from app.application.access.goal_database_query_access import GoalDatabaseQueryAccessFactory
from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.domain.db.lf_order_detail import DETAIL_GOAL_RULES, PROTECTED_DETAIL_RULES
from app.application.evidence.goal_revision_full_text_evidence import (
    GoalRevisionDateReviewReader,
    build_goal_revision_full_text_evidence,
)
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.domain.query_routing.continuation_route_plan import COMPOSITE_ROUTE_TYPES
from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.agent_run.planning import MAX_EXECUTION_ELAPSED_MS
from app.core.app_config import get_app_config
from app.core.config import get_settings
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.context.decomposer import QuestionDecomposer, looks_multi_question
from app.domain.context.assistant_introduction import render_assistant_introduction
from app.domain.context.current_time import render_current_time_reply
from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.history_executor import ConversationHistoryExecutor
from app.domain.context.memory_comparison import (
    MemoryPacketComparison,
    compare_memory_packets,
)
from app.domain.context.rag_adapter import RagConversationContextAdapter
from app.domain.context.rewriter import QueryRewriter
from app.domain.context.query_plan import EXPLICIT_CONDITION_EDIT, QueryPlan
from app.domain.context.models import ContextResolution
from app.domain.context.resolver import resolve_context
from app.domain.context.tool import ConversationContextTool
from app.domain.context.working_memory import (
    WorkingMemorySelection,
    enforce_working_memory_budget,
    select_working_memory,
)
from app.domain.context.window import select_memory_window
from app.domain.db.models import DbResultDTO
from app.domain.db.table_presentation import present_db_result
from app.domain.db.slots import extract_slots
from app.domain.generation.map_reduce import (
    MapReduceConfig,
    MapReduceResult,
    run_map_reduce,
)
from app.domain.generation.strategy import decide_answer_strategy
from app.domain.generation.structured_answers import render_structured_answer
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.observability.models import (
    EVIDENCE_ANSWER_CONTRADICTION,
    QueryLogRecord,
    utc_now_iso,
)
from app.domain.observability.lineage import (
    LineageProjection,
    LineageStage,
    TraceLineageRecorder,
)
from app.domain.observability.sink import AuditPersistenceError, NullSink, ObservabilitySink
from app.domain.observability.execution_evidence_trace import record_fixed_e0_stage_span
from app.domain.observability.replay import (
    ReplayCaptureInput,
    ReplaySnapshotMetadata,
    ReplayTurn,
)
from app.domain.observability.span import SpanRecord
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope, QueryEnvelopeV3
from app.domain.query_routing.query_handling_policy import (
    SEMANTIC_UNDERSTANDING_UNAVAILABLE,
)
from app.domain.query_routing.route_plan import ClarificationRequest, RoutePlanV3
from app.domain.query.classifier import QueryClass, _wants_model_grade_enumeration, classify_query
from app.domain.retrieval.evidence import EvidencePack
from app.domain.retrieval.identifiers import extract_identifiers
from app.domain.routing.router import RouteDecision, decide_route
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.events import (
    TaskProgressEvent,
    ReportSummaryEvent,
    AnswerDeltaEvent,
    CitationItem,
    CitationsEvent,
    ContextEvent,
    DoneEvent,
    ErrorEvent,
    RetrievalEvent,
    ResourceSelectionTrace,
    RouteEvent,
    RouteClarificationEvent,
    SelectedResourceMeta,
    StartEvent,
    TableEvent,
    TablePresentationMeta,
    TableSourceMeta,
    WarningEvent,
)

logger = logging.getLogger(__name__)

_REFUSAL_TEXT = "未在知识库中找到相关信息。"
_DB_NO_SLOT_TEXT = "缺少查询条件，请提供订单号或商品牌号。"
_DB_NO_ROWS_TEXT = "未查到匹配记录。"
_DB_EXEC_FAILED_TEXT = (
    "数据库查询失败（连接或执行错误），请稍后重试；若持续出现请联系管理员检查数据库连接。"
)
_DB_NETWORK_FAILED_TEXT = (
    "数据库监听端口不可达或连接被拒绝，请确认内网/VPN、Oracle Listener、防火墙或白名单后重试。"
)
RETRIEVAL_PROGRESS_TEXT = "正在检索知识库并整理回答，请稍候...\n\n"


def _to_context_event(resolution: ContextResolution) -> ContextEvent:
    return ContextEvent(
        dialogue_act=resolution.dialogue_act,
        standalone_query=resolution.standalone_query,
        inherits_previous_turn=resolution.inherited_context is not None,
    )


def _dialogue_act_for_plan(plan: Any, *, inherited: bool) -> str:
    """Translate the internal context action into the frozen SSE vocabulary."""

    action = str(getattr(plan, "conversation_action", "new_question"))
    reason_tags = set(getattr(plan, "reason_tags", []) or [])
    if action == "verify_previous_answer":
        return "verify_previous_answer"
    if action == "correct_previous_answer":
        return "correction"
    # Preserve the user's feedback intent in the frozen ContextEvent even when
    # execution must clarify because the transcript has no user question that
    # can be safely replayed.  This does not grant permission to route or query.
    if "verify_previous_answer" in reason_tags:
        return "verify_previous_answer"
    if "correction" in reason_tags:
        return "correction"
    if action == "clarify":
        return "clarify"
    return "follow_up" if inherited else "new_question"


def _packet_context_event(packet: ContextPacket) -> ContextEvent:
    """Reflect the resolved turn in SSE without re-reading conversation history."""
    inherited = packet.query_plan.action == "rewrite"
    return ContextEvent(
        dialogue_act=_dialogue_act_for_plan(packet.query_plan, inherited=inherited),
        standalone_query=packet.effective_query,
        inherits_previous_turn=inherited,
    )


async def _stream_text(text: str, *, chunk_size: int = 64) -> AsyncIterator[str]:
    for start in range(0, len(text), chunk_size):
        yield text[start : start + chunk_size]


def _plain_chat_prompt(
    resolution: ContextResolution,
    history: list[Any],
    *,
    raw_query: str,
    query_envelope: QueryEnvelope | None = None,
    include_context_reference: bool = True,
) -> str:
    turns: list[str] = []
    if query_envelope is not None:
        turns.append(
            f"服务器固定的本次请求时间：{query_envelope.request_context.received_at.isoformat()}；"
            f"用户时区：{query_envelope.query_input.timezone}。"
            "涉及当前日期或年份时以此为准，不以训练日期或历史回答为准；此时间不代表业务资料已更新。"
        )
    for turn in history:
        role = _turn_value(turn, "role") or "user"
        content = _turn_value(turn, "content")
        if content:
            turns.append(f"{role}: {content}")
    if include_context_reference and raw_query != resolution.standalone_query:
        turns.append(f"消歧参考（不能替代本轮要求）: {resolution.standalone_query}")
    turns.append(f"user: {raw_query}")
    return (
        "你是企业智能知识助手的普通智能对话模式。"
        "根据用户本轮目标和已选上下文自然回应：简单问题直接回答，不重复完整问题、"
        "固定编号或泛泛的自我介绍。追问优先承接已有信息，只询问真正缺少的条件。"
        "以用户本轮原文的要求为准，消歧参考只用于补全上下文，不能替代本轮操作、数量或格式要求。"
        "不声称已执行本轮没有执行的查询或操作。"
        "本轮不要调用知识库、数据库、会话附件或引用来源，仅根据用户输入进行通用对话。"
        "这是本轮的执行策略，不代表整个系统缺少这些能力；不得声称自己无法调用知识库、"
        "数据库或读取文件。若用户询问你的身份或能力，应准确说明：系统可以在请求需要、"
        "相关能力已启用且用户有权访问时，调用受治理的企业知识库和业务数据能力，也可以"
        "读取用户主动上传到当前会话的受支持文件；不能任意读取用户设备、未上传文件或"
        "未授权的外部位置。\n" + CHAT_PRESENTATION_GUIDANCE + "\n" + "\n".join(turns)
    )


def _turn_value(turn: Any, key: str) -> str:
    if isinstance(turn, dict):
        return str(turn.get(key) or "")
    return str(getattr(turn, key, "") or "")


def _selected_turn_indices(full_history: list[Any], selected: list[Any]) -> str:
    used: set[int] = set()
    indices: list[int] = []
    for selected_turn in selected:
        selected_role = _turn_value(selected_turn, "role")
        selected_content = _turn_value(selected_turn, "content")
        match = next(
            (
                index
                for index, turn in enumerate(full_history)
                if index not in used
                and _turn_value(turn, "role") == selected_role
                and _turn_value(turn, "content") == selected_content
            ),
            None,
        )
        if match is not None:
            used.add(match)
            indices.append(match)
    return ",".join(map(str, indices))


async def _generate_reply(
    resolution: ContextResolution,
    *,
    raw_query: str | None = None,
    generator: Any | None = None,
    history: list[Any] | None = None,
    query_envelope: QueryEnvelope | None = None,
) -> AsyncIterator[str]:
    """Plain LLM chat for the `chat` route: no retrieval, citations, or DB."""

    from app.domain.observability.sink import observe_stage
    from app.domain.observability.operation_result_projection import stage_result

    with observe_stage("operation.analysis") as observed:
        stage = stage_result(
            "analysis", "ready" if generator is not None else "partial", authority="legacy"
        )
        observed["operation_stage"] = stage.model_copy(
            update={
                "reason_codes": (
                    "PLAIN_CHAT_GENERATED" if generator is not None else "MODEL_NOT_CONFIGURED",
                )
            }
        ).model_dump_json()
        query = resolution.standalone_query if raw_query is None else raw_query
        prompt = _plain_chat_prompt(
            resolution,
            history or [],
            raw_query=query,
            query_envelope=query_envelope,
        )
        evidence = EvidencePack(query=query, items=[])
        if generator is None:
            text = (
                f"当前普通智能对话模型未配置，已收到你的问题：{query}。"
                "本次未调用知识库或数据库；请配置模型后获取完整回答。"
            )
            async for chunk in _stream_text(text, chunk_size=64):
                yield chunk
            return
        stream_generate = getattr(generator, "stream_generate", None)
        if callable(stream_generate):
            chunks = await anyio.to_thread.run_sync(stream_generate, prompt, evidence)
            async with aclosing(_answer_events_from_chunks(chunks)) as events:
                async for event in events:
                    yield event.content
            return
        text = await anyio.to_thread.run_sync(generator.generate, prompt, evidence)
        await anyio.lowlevel.checkpoint()
        async for chunk in _stream_text(str(text), chunk_size=64):
            yield chunk


async def run_chat_stream(
    request: ChatRequest,
    *,
    answer_service: AnswerService | None = None,
    db_service: DbService | None = None,
    observability_sink: ObservabilitySink | None = None,
    role: str | None = None,
    generator: Any | None = None,
    question_decomposer: QuestionDecomposer | None = None,
    query_rewriter: QueryRewriter | None = None,
    query_agent: ConversationQueryAgent | None = None,
    query_plan_override: QueryPlan | None = None,
    release_id: str | None = None,
    evidence_store: Any | None = None,
    badcase_store: Any | None = None,
    emit_retrieval_progress: bool | None = None,
    business_service: BusinessService | None = None,
    shadow_history: list[Any] | None = None,
    analysis_turn: AnalysisTurn | None = None,
    memory_config_override: Mapping[str, Any] | None = None,
    replay_capture_service: ReplayCaptureService | None = None,
    replay_capture_context: ReplayCaptureContext | None = None,
    query_envelope: QueryEnvelope | None = None,
    request_id_override: str | None = None,
    root_span_id: str | None = None,
    route_plan_service: RoutePlanService | None = None,
    material_lookup_runtime: MaterialLookupRuntime | None = None,
    legacy_execution_intent_adapter: LegacyExecutionIntentAdapter | None = None,
    goal_execution_resolver: GoalExecutionResolver | None = None,
    goal_orchestration_runtime: GoalOrchestrationRuntime | None = None,
    goal_evidence_assembler: EvidenceAssembler | None = None,
    goal_business_date_reader: GoalBusinessDateReader | None = None,
    goal_business_date_review_enabled: bool = False,
    goal_topic_review_reader: GoalTopicReviewReader | None = None,
    goal_document_topics_enabled: bool = False,
    goal_catalog_snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None = None,
    goal_catalog_topic_reader: CatalogTopicReviewReader | None = None,
    goal_document_catalog_enabled: bool = False,
    goal_database_query_access_factory: GoalDatabaseQueryAccessFactory | None = None,
    lf_detail_execution=None,
    lf_detail_receipt_consumer=None,
    goal_document_full_text_enabled: bool = False,
    goal_revision_date_reader: GoalRevisionDateReviewReader | None = None,
    goal_report_delivery_enabled: bool = False,
    goal_report_artifact_enabled: bool = False,
    goal_report_service: Any | None = None,
    goal_report_actor: Any | None = None,
    goal_knowledge_strategy: KnowledgeQuestionAnswerStrategy | None = None,
    goal_knowledge_verifier: KnowledgeSemanticEntailmentVerifier | None = None,
    goal_section_access_revalidator: Callable[..., None] | None = None,
    goal_analysis_budget: AnalysisBudget | None = None,
    goal_fact_partial_delivery_enabled: bool = False,
    document_rag_primary_runtime: DocumentRagPrimaryRuntime | None = None,
    web_search_primary: Any | None = None,
    fixed_e0_chat_primary: Any | None = None,
    attachment_full_text_primary: Any | None = None,
    attachment_primary_dispatcher: Any | None = None,
    delivery_view_consumer: Callable[[AnswerViewModelV1 | AnswerViewModelV2], None] | None = None,
    delivery_view_attempted: Callable[[], None] | None = None,
    authorized_resource_routing_service: AuthorizedResourceRoutingService | None = None,
    governed_analytics_chat_primary: Any | None = None,
    governed_record_lookup_primary: Any | None = None,
    governed_knowledge_record_primary: Any | None = None,
    governed_database_required: bool = False,
    attachment_capability: bool = False,
    attachment_analysis_draft: AttachmentAnalysisDraftV1 | None = None,
    attachment_draft_review_consumer: Callable[[AttachmentDraftReviewV1], None] | None = None,
    knowledge_material_finalization_consumer: Callable[[Mapping[str, Any]], None] | None = None,
    goal_selection_parent_consumer: Callable[
        [MultiGoalRouteHandoffV1, GoalExecutionPlanCompilationV1], None
    ]
    | None = None,
    goal_selection_parent: MultiGoalRouteHandoffV1 | None = None,
    execution_goal_selection: GoalSelectionRequestV1 | None = None,
    goal_selection_result_consumer: Callable[
        [
            GoalSelectionResultV1,
            GoalDeliveryProjectionV4 | None,
            int,
            GoalExecutionSelectionBatchV1 | None,
        ],
        None,
    ]
    | None = None,
    goal_selection_check: Callable[[], None] | None = None,
    goal_selection_remaining_calls: int | None = None,
    goal_selection_deadline: datetime | None = None,
    goal_selection_dependency_results: tuple[GoalToolResultV1, ...] = (),
    recall_source_authorizer: Callable[[str, set[str | None]], bool] | None = None,
    knowledge_agent_exchange=None,
    attachment_draft_needed: Callable[[], None] | None = None,
    supervisor_plan_consumer: Callable[[RoutePlanningResult, ContextPacket], None] | None = None,
    supervisor_plan: SupervisorTaskPlanV1 | None = None,
    supervisor_plan_check: Callable[[], None] | None = None,
    supervisor_goal_control: GoalExecutionControl | None = None,
) -> AsyncIterator[BaseModel]:
    selecting = goal_selection_parent_consumer is not None or execution_goal_selection is not None
    if selecting and (route_plan_service is None or query_envelope is None):
        raise ValueError("GOAL_SELECTION_ROUTING_PREREQUISITE_MISSING")
    if supervisor_goal_control is not None and (supervisor_plan is None or selecting):
        raise ValueError("SUPERVISOR_GOAL_CONTROL_PLAN_REQUIRED")
    if supervisor_plan_consumer is not None or supervisor_plan is not None:
        if route_plan_service is None or query_envelope is None:
            raise ValueError("SUPERVISOR_PLAN_ROUTING_UNAVAILABLE")
        if supervisor_plan_consumer is not None and (supervisor_plan is not None or selecting):
            raise ValueError("SUPERVISOR_PLAN_PREPARE_EXECUTE_CONFLICT")
    if supervisor_plan is not None:
        if supervisor_plan_check is None:
            raise ValueError("SUPERVISOR_PLAN_CURRENT_CHECK_REQUIRED")
        supervisor_plan_check()
        supervisor_plan.require_current(query_envelope, request)
    if attachment_analysis_draft is not None and not (
        attachment_capability and query_envelope is not None and route_plan_service is not None
    ):
        raise ValueError("ATTACHMENT_DRAFT_GOVERNED_ROUTE_REQUIRED")
    request_started = time.monotonic()
    envelope_request_id = (
        query_envelope.request_context.request_id if query_envelope is not None else None
    )
    if request_id_override and envelope_request_id and request_id_override != envelope_request_id:
        raise ValueError("request_id override must match QueryEnvelope")
    request_id = request_id_override or envelope_request_id or str(uuid.uuid4())
    if query_envelope is not None:
        envelope_release_id = query_envelope.runtime_snapshot.release_id
        if release_id is not None and release_id != envelope_release_id:
            raise ValueError("release_id must match QueryEnvelope runtime snapshot")
        release_id = envelope_release_id
        root_span_id = query_envelope.request_context.root_span_id
    sink = observability_sink or NullSink()
    if query_envelope is not None:
        from app.domain.observability.operation_result_projection import record_runtime_versions

        record_runtime_versions(sink, query_envelope)
    lineage = TraceLineageRecorder(
        sink,
        request_id=request_id,
        release_id=release_id,
        enabled=_trace_lineage_enabled(),
        root_span_id=root_span_id,
    )
    _record_lineage(
        lineage,
        "request.received",
        LineageProjection(schema="request", reason="STARTED"),
    )
    if role is not None:
        _record_lineage(
            lineage,
            "identity.resolved",
            LineageProjection(schema="identity", reason="IDENTITY_RESOLVED", count=1),
        )
    if query_envelope is not None:
        _record_lineage(
            lineage,
            "session.validated",
            LineageProjection(
                schema="session",
                count=query_envelope.conversation_context.message_store_revision,
                reason="SESSION_VALIDATED",
            ),
        )
    if release_id is not None:
        runtime_hash = (
            canonical_sha256(query_envelope.runtime_snapshot)
            if query_envelope is not None
            else None
        )
        _record_lineage(
            lineage,
            "runtime.snapshot.bound",
            LineageProjection(
                schema="runtime_snapshot",
                hash=(f"sha256:{runtime_hash}" if runtime_hash is not None else None),
                ref=(f"runtime:{runtime_hash[:32]}" if runtime_hash is not None else None),
                reason="RELEASE_BOUND",
                count=(6 if query_envelope is not None else 1),
            ),
        )
    if query_envelope is not None:
        envelope_hash = canonical_sha256(query_envelope)
        resources = query_envelope.requested_resources
        _record_lineage(
            lineage,
            "query.envelope.created",
            LineageProjection(
                schema="query_envelope",
                hash=f"sha256:{envelope_hash}",
                ref=f"envelope:{envelope_hash[:32]}",
                count=(
                    len(resources.knowledge_base_ids)
                    + len(resources.document_ids)
                    + len(resources.attachment_refs)
                ),
                reason="QUERY_ENVELOPE_CREATED",
            ),
        )

    fixed_e0_routing_started_at = datetime.now(timezone.utc)
    fixed_e0_routing_started = time.monotonic()
    # Two explicit gates make the new top-level memory composition reversible
    # without altering the legacy RAG memory path.
    shared_context_enabled = (
        _shared_context_tool_enabled() and _conversation_memory_actions_enabled()
    )
    shared_started = time.monotonic() if shared_context_enabled else None
    shared_memory_span = _start_span() if shared_started is not None else None
    restored_knowledge_plan, shared_packet, memory_comparison = await _build_shared_context_packet(
        request=request,
        analysis_turn=analysis_turn,
        request_id=request_id,
        release_id=release_id,
        query_envelope=query_envelope,
        shared_context_enabled=shared_context_enabled,
        knowledge_agent_exchange=knowledge_agent_exchange,
        supervisor_plan=supervisor_plan,
        goal_selection_parent=goal_selection_parent,
        execution_goal_selection=execution_goal_selection,
        query_agent=query_agent,
        query_rewriter=query_rewriter,
        query_plan_override=query_plan_override,
        memory_config_override=memory_config_override,
        route_plan_service=route_plan_service,
        shadow_history=shadow_history,
        lineage=lineage,
    )

    route_planning: RoutePlanningResult | None = None
    route_plan_failure_code: str | None = None
    route_plan_failure_detail: str | None = None
    execution_intent: LegacyExecutionIntent | GoalExecutionResolution | None = None
    if route_plan_service is not None:
        if query_envelope is None or shared_packet is None:
            route_plan_failure_code = "ROUTE_PLAN_PREREQUISITE_MISSING"
        else:
            try:
                route_planning = (
                    (supervisor_plan.planning if supervisor_plan is not None else None)
                    or restored_knowledge_plan
                    or (
                        RoutePlanningResult(
                            status="planned", multi_goal_handoff=goal_selection_parent
                        )
                        if goal_selection_parent is not None
                        else await anyio.to_thread.run_sync(
                            lambda: route_plan_service.plan(
                                packet=shared_packet,
                                envelope=query_envelope,
                                continuation=request.clarification_resume,
                                lineage=lineage,
                                **(
                                    {"material_lookup_available": True}
                                    if material_lookup_runtime is not None
                                    else {}
                                ),
                                **(
                                    {"attachment_capability": True} if attachment_capability else {}
                                ),
                                **(
                                    {"attachment_candidate_verification": True}
                                    if attachment_analysis_draft is not None
                                    else {}
                                ),
                            )
                        )
                    )
                )
                if (
                    attachment_analysis_draft is not None
                    and route_planning.status == "planned"
                    and _attachment_primary_goal(route_planning)
                    != "knowledge.attachment_full_text_analysis"
                ):
                    raise AttachmentPrimaryDispatcherError(
                        "ATTACHMENT_DRAFT_FULL_TEXT_ROUTE_REQUIRED", terminal_stage="routing"
                    )
            except AttachmentPrimaryDispatcherError as exc:
                route_planning = None
                route_plan_failure_code = exc.code
                route_plan_failure_detail = exc.code
            except EgressPolicyDenied:
                raise
            except Exception as exc:
                logger.error(
                    "governed route plan build failed error_type=%s",
                    type(exc).__name__,
                    extra={"request_id": request_id},
                )
                route_plan_failure_code = "ROUTE_PLAN_BUILD_FAILED"
                route_plan_failure_detail = f"ROUTE_PLAN_EXCEPTION_{type(exc).__name__.upper()}"

        if supervisor_plan_consumer is not None:
            if route_planning is None or shared_packet is None:
                raise ValueError(route_plan_failure_code or "SUPERVISOR_PLAN_UNAVAILABLE")
            if request.clarification_resume is not None:
                shared_packet = route_planning.context_after_reply(
                    shared_packet, request.clarification_resume
                )
            supervisor_plan_consumer(route_planning, shared_packet)
            return

        if material := getattr(route_planning, "material", None):
            from app.application.delivery.material_delivery import FAILURES, material_events

            try:
                if (
                    material_lookup_runtime is None
                    or selecting
                    or query_envelope is None
                    or request.message != query_envelope.query_input.raw_query
                    or request.clarification_resume
                    or request.skill_selection
                    or request.instruction_skill_selection
                ):
                    raise MaterialFailure("DENIED", "authorization")
                analysis = await material_lookup_runtime.run(
                    query_envelope, material, supervisor_plan_check
                )
            except MaterialFailure as exc:
                async for event in _route_plan_terminal_events(
                    request=request,
                    request_id=request_id,
                    started=request_started,
                    disposition="reject",
                    message=FAILURES[exc.code],
                    reason="MATERIAL_" + exc.code,
                    sink=sink,
                    badcase_store=badcase_store,
                    release_id=release_id,
                    terminal_stage=exc.stage,
                    authorization_outcome="denied" if exc.code == "DENIED" else "unavailable",
                    workspace_trace_id=None,
                    execution_invoked=exc.stage != "authorization",
                    omit_content_from_log=True,
                ):
                    yield event
                return
            reason = "MATERIAL_" + analysis.outcome.upper()
            yield StartEvent(
                request_id=request_id,
                session_id=request.session_id,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            yield RouteEvent(route="db", reason=reason, flags={"route_plan_disposition": "proceed"})
            for event in material_events(analysis):
                yield event
            done = DoneEvent(
                request_id=request_id, latency_ms=int((time.monotonic() - request_started) * 1000)
            )
            yield done
            _record_query_after_done(
                sink,
                QueryLogRecord(
                    request_id=request_id,
                    route="db",
                    query_type="material.lookup",
                    release_id=release_id,
                    reason_codes=[reason],
                    latency_ms=done.latency_ms,
                    execution_invoked=True,
                    authorization_outcome="full",
                ),
            )
            return

        if selecting:
            from app.application.conversation.selected_goal_chat import selected_goal_events

            async for event in selected_goal_events(
                request,
                request_id=request_id,
                planning=route_planning,
                runtime=goal_orchestration_runtime,
                assembler=goal_evidence_assembler,
                strategy=goal_knowledge_strategy,
                verifier=goal_knowledge_verifier,
                budget=goal_analysis_budget,
                prepare=goal_selection_parent_consumer,
                selection=execution_goal_selection,
                consume=goal_selection_result_consumer,
                check=goal_selection_check,
                business_date_reader=goal_business_date_reader,
                remaining_calls=goal_selection_remaining_calls,
                deadline=goal_selection_deadline,
                dependency_results=goal_selection_dependency_results,
                topic_review_reader=goal_topic_review_reader,
                business_date_review_enabled=goal_business_date_review_enabled,
                document_topics_enabled=goal_document_topics_enabled,
            ):
                yield event
            return

        # A configured RoutePlan service owns failures from its own build.
        # Preserve that terminal routing reason before consulting the sales
        # compatibility interlock: the interlock treats a wholly absent plan
        # as fail-closed for callers that bypass planning, but it must not mask
        # a planner exception as "sales primary not configured".
        if route_planning is not None and isinstance(route_planning.plan, RoutePlanV3):
            reason = "NO_EXECUTABLE_GOAL"
            message = "当前请求无法通过受治理路由校验，请稍后重试。"
            try:
                if query_envelope is None or shared_packet is None:
                    raise ValueError("UNMAPPED_REJECTION_SOURCE_MISSING")
                rejected = validate_unmapped_rejection(
                    route_planning.plan,
                    packet=shared_packet,
                    envelope=query_envelope,
                )
                if _goal_request_cancelled(rejected):
                    reason = "CANCELLED_BY_USER"
                message = _goal_stage_terminal_message(rejected, reason)
            except ValueError:
                reason = "UNMAPPED_REJECTION_SOURCE_MISMATCH"
            async for event in _route_plan_terminal_events(
                request=request,
                request_id=request_id,
                started=request_started,
                disposition="reject",
                message=message,
                reason=reason,
                sink=sink,
                badcase_store=badcase_store,
                release_id=release_id,
                terminal_stage="routing",
                authorization_outcome="denied",
                workspace_trace_id=str(request.routing_trace_id)
                if request.routing_trace_id
                else None,
                omit_content_from_log=True,
            ):
                yield event
            return
        if (
            route_planning is not None
            and route_planning.multi_goal_handoff is not None
            and route_planning.status != "clarify"
        ):
            handoff_events = _stream_multi_goal_handoff(
                route_planning=route_planning,
                analysis_turn=analysis_turn,
                request=request,
                request_id=request_id,
                request_started=request_started,
                release_id=release_id,
                query_envelope=query_envelope,
                route_plan_service=route_plan_service,
                restored_knowledge_plan=restored_knowledge_plan,
                knowledge_agent_exchange=knowledge_agent_exchange,
                knowledge_material_finalization_consumer=knowledge_material_finalization_consumer,
                supervisor_plan=supervisor_plan,
                supervisor_goal_control=supervisor_goal_control,
                goal_orchestration_runtime=goal_orchestration_runtime,
                goal_evidence_assembler=goal_evidence_assembler,
                goal_business_date_reader=goal_business_date_reader,
                goal_business_date_review_enabled=goal_business_date_review_enabled,
                goal_topic_review_reader=goal_topic_review_reader,
                goal_document_topics_enabled=goal_document_topics_enabled,
                goal_catalog_snapshot_service=goal_catalog_snapshot_service,
                goal_catalog_topic_reader=goal_catalog_topic_reader,
                goal_document_catalog_enabled=goal_document_catalog_enabled,
                goal_database_query_access_factory=goal_database_query_access_factory,
                lf_detail_execution=lf_detail_execution,
                lf_detail_receipt_consumer=lf_detail_receipt_consumer,
                goal_document_full_text_enabled=goal_document_full_text_enabled,
                goal_revision_date_reader=goal_revision_date_reader,
                goal_report_delivery_enabled=goal_report_delivery_enabled,
                goal_report_artifact_enabled=goal_report_artifact_enabled,
                goal_report_service=goal_report_service,
                goal_report_actor=goal_report_actor,
                goal_knowledge_strategy=goal_knowledge_strategy,
                goal_knowledge_verifier=goal_knowledge_verifier,
                goal_section_access_revalidator=goal_section_access_revalidator,
                goal_analysis_budget=goal_analysis_budget,
                goal_fact_partial_delivery_enabled=goal_fact_partial_delivery_enabled,
                delivery_view_consumer=delivery_view_consumer,
                sink=sink,
                badcase_store=badcase_store,
            )
            async with aclosing(handoff_events):
                async for event in handoff_events:
                    yield event
            return
        if route_planning is not None and route_planning.status == "clarify":
            clarification = route_planning.clarification
            assert clarification is not None
            async for event in _route_plan_terminal_events(
                request=request,
                request_id=request_id,
                started=request_started,
                disposition="clarify",
                message=clarification.safe_question,
                reason="ROUTE_PLAN_CLARIFY",
                clarification=clarification,
                sink=sink,
                badcase_store=badcase_store,
                release_id=release_id,
                terminal_stage="routing",
                authorization_outcome="unavailable",
                workspace_trace_id=(
                    str(request.routing_trace_id) if request.routing_trace_id else None
                ),
                additional_reason_codes=route_planning.reason_codes,
            ):
                yield event
            return
        if (
            goal_execution_resolver is not None or legacy_execution_intent_adapter is not None
        ) and (
            route_planning is None
            or route_planning.status != "planned"
            or route_planning.plan is None
            or (
                not _sales_logistics_primary_interlock_required(route_planning)
                and not _attachment_primary_interlock_required(route_planning)
                and not _fixed_e0_cockpit_interlock_required(
                    route_planning, primary_configured=fixed_e0_chat_primary is not None
                )
            )
        ):
            if (
                route_planning is None
                or route_planning.status != "planned"
                or (route_planning.plan is None)
            ):
                resource_failure = next(
                    (
                        code
                        for code in (route_planning.reason_codes if route_planning else ())
                        if code.startswith(("KNOWLEDGE_BASE_", "RESOURCE_ROUTING_"))
                    ),
                    None,
                )
                async for event in _route_plan_terminal_events(
                    request=request,
                    request_id=request_id,
                    started=request_started,
                    disposition="reject",
                    message=(
                        _resource_routing_error_text(resource_failure)
                        if resource_failure
                        else "这条回复暂时未能处理，原任务和已确认条件仍然保留。请稍后重发这条回复；也可以提出完整的新问题。"
                        if route_planning is not None
                        and "SEMANTIC_REPLY_UNAVAILABLE" in route_planning.reason_codes
                        else "本次请求的理解结果未通过结构校验，请重试或将独立任务分开表达。"
                        if route_planning is not None
                        and "SEMANTIC_TASK_CANDIDATE_INVALID" in route_planning.reason_codes
                        else "已识别多个目标，但多目标执行尚未启用；请暂时分开提问。"
                        if route_planning is not None
                        and "MULTI_GOAL_EXECUTION_NOT_ENABLED" in route_planning.reason_codes
                        else "当前请求中的部分目标未获授权，无法继续处理。请联系管理员核查可用的功能和资料范围。"
                        if route_planning is not None
                        and route_planning.authorization_outcome == "denied"
                        else "该澄清已不可继续，请重新提出原问题。"
                        if route_planning is not None
                        and set(route_planning.reason_codes)
                        & {
                            "SUBJECT_CLARIFICATION_DISABLED",
                            "SUBJECT_CLARIFICATION_ATTEMPTS_EXHAUSTED",
                            "PENDING_ROUTE_STATE_UNAVAILABLE",
                        }
                        else "当前请求无法通过受治理路由校验，请稍后重试。"
                    ),
                    reason=route_plan_failure_code or "ROUTE_PLAN_UNAVAILABLE",
                    sink=sink,
                    badcase_store=badcase_store,
                    release_id=release_id,
                    terminal_stage="routing",
                    authorization_outcome=(
                        route_planning.authorization_outcome
                        if route_planning is not None
                        and route_planning.authorization_outcome is not None
                        else "unavailable"
                    ),
                    workspace_trace_id=(
                        str(request.routing_trace_id) if request.routing_trace_id else None
                    ),
                    additional_reason_codes=(
                        route_planning.reason_codes
                        if route_planning is not None
                        else (
                            (route_plan_failure_detail,)
                            if route_plan_failure_detail is not None
                            else ()
                        )
                    ),
                ):
                    yield event
                return
            plan_result = route_planning.plan
            if plan_result.disposition in {"clarify", "reject"}:
                rejection = getattr(plan_result, "rejection", None)
                semantic_understanding_unavailable = (
                    rejection is not None
                    and getattr(rejection, "rejection_code", None)
                    == SEMANTIC_UNDERSTANDING_UNAVAILABLE
                )
                semantic_uncertain = (
                    rejection is not None and rejection.rejection_code == "SEMANTIC_UNCERTAIN"
                )
                capability_unavailable = (
                    rejection is not None
                    and getattr(rejection, "safe_message_key", None)
                    == "route.capability.not_available"
                )
                request_unsupported = (
                    rejection is not None
                    and getattr(rejection, "safe_message_key", None) == "route.request.unsupported"
                )
                from app.domain.query_routing.semantic_task_context import ANALYSIS_STOP_MESSAGES
                from app.domain.query_routing.lf_metric_intent import mentions_sales_monthly_report
                from app.application.reporting.report_request_resolver import (
                    AD_HOC_REPORT_VERSION_UNSUPPORTED,
                )

                report_support_message = {
                    AD_HOC_REPORT_VERSION_UNSUPPORTED: "当前会话尚不支持将指定的历史分析重新生成为报表，本次未生成文件或重新查询数据。请在原分析中核对可用的报表操作。",
                    "REPORT_FAMILY_NOT_SUPPORTED": "当前请求的报表类别尚未支持或未启用，本次未生成文件。请核对当前已开放的标准报表范围。",
                    "REPORT_FOCUS_BINDING_REQUIRED": (
                        "当前标准报告按固定指标汇总整个授权范围，本次未生成报表。"
                        "销售月报包含销售订单数、销售额和实际应付金额。"
                        "请确认是否需要完整的标准报告。若只想查看其中几项，请写明已结束的年月、"
                        "指标名称，并注明在聊天中列出。"
                        if mentions_sales_monthly_report(request.message)
                        else "当前标准报告按固定指标汇总整个授权范围，无法按你指定的范围生成。本次未生成报表。如只需要某项指标，请单独说明指标和期间。"
                    ),
                    "REPORT_INVESTIGATION_REQUIRED": "当前标准报告可以呈现指标变化。要判断原因，还需要确认比较期间，并用相关明细核对变化集中在哪里。现有汇总数据不足以解释原因。",
                    "REPORT_GRANULARITY_NOT_SUPPORTED": "当前报表配置不支持所要求的统计周期，本次未生成文件。请核对该报表已开放的周期。",
                }.get(getattr(rejection, "rejection_code", None))
                if getattr(rejection, "rejection_code", None) in {
                    "REPORT_FOCUS_BINDING_REQUIRED",
                    "REPORT_INVESTIGATION_REQUIRED",
                }:
                    flags = get_settings().flags
                    if (
                        getattr(flags, "supervisor_report_specialist_v1", False)
                        and getattr(flags, "chat_attachment_full_text_analysis_v1", False)
                        and getattr(flags, "office_table_processing_v1", False)
                    ):
                        report_support_message += "可在本会话上传包含本期和基期的销售 CSV，再提出同一问题。区域按客户所属销售区域核算。"
                routing_unavailable = (
                    semantic_understanding_unavailable
                    or semantic_uncertain
                    or capability_unavailable
                    or request_unsupported
                    or "DATA_QUERY_RULE_UNAVAILABLE" in route_planning.reason_codes
                )
                message = (
                    plan_result.clarification.safe_question
                    if plan_result.clarification is not None
                    else "我还不能确定你想完成的具体任务。请补充要查询的对象和希望得到的结果。"
                    if semantic_uncertain
                    else "语义理解服务暂时不可用，请稍后重试。"
                    if semantic_understanding_unavailable
                    else "当前账号没有这项数据查询规则的使用权限，请联系管理员核对来源和规则授权。"
                    if "DATA_QUERY_RULE_FORBIDDEN" in route_planning.reason_codes
                    else "这项数据查询规则暂不可用，请联系管理员核对规则启用状态和数据来源。"
                    if "DATA_QUERY_RULE_UNAVAILABLE" in route_planning.reason_codes
                    else "当前请求所需的能力尚未就绪，本次未执行。"
                    if capability_unavailable
                    else report_support_message
                    if report_support_message is not None
                    else ANALYSIS_STOP_MESSAGES[rejection.rejection_code]
                    if rejection and rejection.rejection_code in ANALYSIS_STOP_MESSAGES
                    else {
                        "LF_ANALYTICS_SCOPE_UNSUPPORTED": "无法按这组条件统计，本次未查询数据。请核对统计范围。",
                        "LF_ANALYTICS_METRIC_NOT_APPROVED": (
                            "当前汇总查询不支持你要求的统计口径。"
                            "本次未查询数据，也未改用其他指标。"
                            "可联系管理员核对该指标是否有可用的查询规则。"
                        ),
                    }.get(rejection.rejection_code, "当前请求未通过路由校验，请调整问题后重试。")
                    if request_unsupported
                    else "当前授权范围无法完成该请求。"
                )
                async for event in _route_plan_terminal_events(
                    request=request,
                    request_id=request_id,
                    started=request_started,
                    disposition=plan_result.disposition,
                    message=message,
                    reason=f"ROUTE_PLAN_{plan_result.disposition.upper()}",
                    clarification=plan_result.clarification,
                    sink=sink,
                    badcase_store=badcase_store,
                    release_id=release_id,
                    terminal_stage=(
                        "routing"
                        if routing_unavailable or plan_result.disposition == "clarify"
                        else "authorization"
                    ),
                    authorization_outcome=(
                        "unavailable" if routing_unavailable else plan_result.scope.scope_outcome
                    ),
                    workspace_trace_id=(
                        str(request.routing_trace_id) if request.routing_trace_id else None
                    ),
                    additional_reason_codes=route_planning.reason_codes,
                ):
                    yield event
                return
            try:
                bind_execution = (
                    goal_execution_resolver.resolve
                    if goal_execution_resolver is not None
                    else legacy_execution_intent_adapter.adapt
                )
                execution_intent = bind_execution(
                    plan=plan_result,
                    grant=route_planning.grant,
                    envelope=query_envelope,
                )
            except LegacyExecutionIntentDenied as exc:
                async for event in _route_plan_terminal_events(
                    request=request,
                    request_id=request_id,
                    started=request_started,
                    disposition="reject",
                    message="当前请求无法进入受治理执行范围。",
                    reason=exc.code,
                    sink=sink,
                    badcase_store=badcase_store,
                    release_id=release_id,
                    terminal_stage="execution",
                    authorization_outcome=(
                        route_planning.grant.scope_outcome
                        if route_planning.grant is not None
                        else "unavailable"
                    ),
                    workspace_trace_id=(
                        str(request.routing_trace_id) if request.routing_trace_id else None
                    ),
                ):
                    yield event
                _record_lineage(
                    lineage,
                    "legacy.execution.adapted",
                    LineageProjection(
                        schema="legacy_execution",
                        reason="STAGE_FAILED",
                        status="denied",
                    ),
                )
                return
            except Exception:
                failure_code = "LEGACY_EXECUTION_ADAPTER_FAILED"
                async for event in _route_plan_terminal_events(
                    request=request,
                    request_id=request_id,
                    started=request_started,
                    disposition="reject",
                    message="当前请求无法进入受治理执行范围。",
                    reason=failure_code,
                    sink=sink,
                    badcase_store=badcase_store,
                    release_id=release_id,
                    terminal_stage="execution",
                    authorization_outcome=(
                        route_planning.grant.scope_outcome
                        if route_planning.grant is not None
                        else "unavailable"
                    ),
                    workspace_trace_id=(
                        str(request.routing_trace_id) if request.routing_trace_id else None
                    ),
                ):
                    yield event
                _record_lineage(
                    lineage,
                    "legacy.execution.adapted",
                    LineageProjection(
                        schema="legacy_execution",
                        reason="STAGE_FAILED",
                        status="error",
                    ),
                )
                return

    resource_routing_decision: ResourceRoutingDecision | None = None
    if (
        authorized_resource_routing_service is not None
        and route_planning is not None
        and route_planning.plan is not None
        and (
            any(goal.goal_type == "knowledge.question_answer" for goal in route_planning.plan.goals)
            or has_structured_file_lookup_binding(route_planning.grant)
        )
    ):
        assert query_envelope is not None
        try:
            resource_routing_decision = await anyio.to_thread.run_sync(
                lambda: authorized_resource_routing_service.select(
                    envelope=query_envelope,
                    route_planning=route_planning,
                )
            )
            await anyio.lowlevel.checkpoint()
            answer_service = authorized_resource_routing_service.bind_answer_service(
                answer_service,
                resource_routing_decision,
            )
            _record_knowledge_base_snapshot_lineage(lineage, resource_routing_decision)
            request = request.model_copy(
                update={
                    "kb_id": resource_routing_decision.plan.selected_resource_ids[0],
                    "resource_ids": list(resource_routing_decision.plan.selected_resource_ids),
                }
            )
        except AuthorizedResourceRoutingError as exc:
            async for event in _route_plan_terminal_events(
                request=request,
                request_id=request_id,
                started=request_started,
                disposition="reject",
                message=_resource_routing_error_text(exc.code),
                reason=exc.code,
                sink=sink,
                badcase_store=badcase_store,
                release_id=release_id,
                terminal_stage="execution",
                authorization_outcome=(
                    route_planning.grant.scope_outcome
                    if route_planning.grant is not None
                    else "unavailable"
                ),
                workspace_trace_id=(
                    str(request.routing_trace_id) if request.routing_trace_id else None
                ),
            ):
                yield event
            return

    fixed_e0_cockpit_request = _fixed_e0_cockpit_interlock_required(
        route_planning, primary_configured=fixed_e0_chat_primary is not None
    )
    if fixed_e0_cockpit_request:
        cockpit_events = _stream_fixed_e0_cockpit(
            request=request,
            request_id=request_id,
            request_started=request_started,
            release_id=release_id,
            fixed_e0_routing_started_at=fixed_e0_routing_started_at,
            fixed_e0_routing_started=fixed_e0_routing_started,
            fixed_e0_chat_primary=fixed_e0_chat_primary,
            query_envelope=query_envelope,
            shared_packet=shared_packet,
            route_planning=route_planning,
            resource_routing_decision=resource_routing_decision,
            delivery_view_consumer=delivery_view_consumer,
            delivery_view_attempted=delivery_view_attempted,
            sink=sink,
            badcase_store=badcase_store,
        )
        async with aclosing(cockpit_events):
            async for event in cockpit_events:
                yield event
        return

    governed_attachment_request = _attachment_primary_interlock_required(route_planning)
    if governed_attachment_request:
        attachment_events = _stream_governed_attachment_primary(
            request=request,
            request_id=request_id,
            request_started=request_started,
            release_id=release_id,
            attachment_primary_dispatcher=attachment_primary_dispatcher,
            attachment_full_text_primary=attachment_full_text_primary,
            attachment_analysis_draft=attachment_analysis_draft,
            attachment_draft_needed=attachment_draft_needed,
            attachment_draft_review_consumer=attachment_draft_review_consumer,
            query_envelope=query_envelope,
            shared_packet=shared_packet,
            route_plan_service=route_plan_service,
            route_planning=route_planning,
            goal_orchestration_runtime=goal_orchestration_runtime,
            goal_database_query_access_factory=goal_database_query_access_factory,
            lf_detail_execution=lf_detail_execution,
            lf_detail_receipt_consumer=lf_detail_receipt_consumer,
            delivery_view_consumer=delivery_view_consumer,
            delivery_view_attempted=delivery_view_attempted,
            sink=sink,
            badcase_store=badcase_store,
        )
        async with aclosing(attachment_events):
            async for event in attachment_events:
                yield event
        return

    execution_target = (
        execution_intent.target
        if isinstance(execution_intent, GoalExecutionResolution)
        else TARGET_BY_LEGACY_ROUTE[execution_intent.route]
        if execution_intent is not None
        else None
    )
    execution_role = execution_intent.role if execution_intent is not None else role
    governed_lf_request = _sales_logistics_primary_interlock_required(route_planning)
    if governed_lf_request or (
        execution_target == "business_analysis"
        or (execution_intent is None and request.workspace_mode == "business")
    ):
        business_events = _stream_governed_business_primary(
            governed_lf_request=governed_lf_request,
            request=request,
            request_id=request_id,
            request_started=request_started,
            release_id=release_id,
            execution_role=execution_role,
            governed_analytics_chat_primary=governed_analytics_chat_primary,
            business_service=business_service,
            generator=generator,
            query_envelope=query_envelope,
            shared_packet=shared_packet,
            route_planning=route_planning,
            delivery_view_consumer=delivery_view_consumer,
            delivery_view_attempted=delivery_view_attempted,
            replay_capture_service=replay_capture_service,
            replay_capture_context=replay_capture_context,
            lineage=lineage,
            sink=sink,
            badcase_store=badcase_store,
        )
        async with aclosing(business_events):
            async for event in business_events:
                yield event
        return

    chat_events = _stream_standard_chat_pipeline(
        request=request,
        request_id=request_id,
        release_id=release_id,
        shared_started=shared_started,
        shared_memory_span=shared_memory_span,
        shared_packet=shared_packet,
        memory_comparison=memory_comparison,
        query_envelope=query_envelope,
        route_plan_service=route_plan_service,
        route_planning=route_planning,
        resource_routing_decision=resource_routing_decision,
        execution_intent=execution_intent,
        execution_target=execution_target,
        execution_role=execution_role,
        emit_retrieval_progress=emit_retrieval_progress,
        answer_service=answer_service,
        db_service=db_service,
        generator=generator,
        question_decomposer=question_decomposer,
        query_rewriter=query_rewriter,
        query_agent=query_agent,
        document_rag_primary_runtime=document_rag_primary_runtime,
        web_search_primary=web_search_primary,
        governed_record_lookup_primary=governed_record_lookup_primary,
        governed_knowledge_record_primary=governed_knowledge_record_primary,
        governed_database_required=governed_database_required,
        delivery_view_consumer=delivery_view_consumer,
        delivery_view_attempted=delivery_view_attempted,
        recall_source_authorizer=recall_source_authorizer,
        replay_capture_service=replay_capture_service,
        replay_capture_context=replay_capture_context,
        evidence_store=evidence_store,
        badcase_store=badcase_store,
        lineage=lineage,
        sink=sink,
    )
    async with aclosing(chat_events):
        async for event in chat_events:
            yield event


async def _build_shared_context_packet(
    *,
    analysis_turn: AnalysisTurn | None = None,
    request: ChatRequest,
    request_id: str,
    release_id: str | None,
    query_envelope: QueryEnvelope | None,
    shared_context_enabled: bool,
    knowledge_agent_exchange: Any,
    supervisor_plan: SupervisorTaskPlanV1 | None,
    goal_selection_parent: MultiGoalRouteHandoffV1 | None,
    execution_goal_selection: GoalSelectionRequestV1 | None,
    query_agent: ConversationQueryAgent | None,
    query_rewriter: QueryRewriter | None,
    query_plan_override: QueryPlan | None,
    memory_config_override: Mapping[str, Any] | None,
    route_plan_service: RoutePlanService | None,
    shadow_history: list[Any] | None,
    lineage: TraceLineageRecorder,
) -> tuple[Any, ContextPacket | None, MemoryPacketComparison | None]:
    restored_knowledge_plan = (
        knowledge_agent_exchange.restore(query_envelope, request)
        if knowledge_agent_exchange is not None
        else None
    )
    shared_packet: ContextPacket | None = None
    memory_comparison: MemoryPacketComparison | None = None
    if supervisor_plan is not None:
        # Compare the entire sealed contract. Runtime ChatTurn private citations
        # belong to history recall and are never serialized into either plan.
        if restored_knowledge_plan is not None and canonical_sha256(
            restored_knowledge_plan
        ) != canonical_sha256(supervisor_plan.planning):
            raise ValueError("SUPERVISOR_PLAN_KNOWLEDGE_CONFLICT")
        if (
            goal_selection_parent is not None
            and goal_selection_parent != supervisor_plan.planning.multi_goal_handoff
        ):
            raise ValueError("SUPERVISOR_PLAN_SELECTION_CONFLICT")
        shared_packet = supervisor_plan.packet
    elif restored_knowledge_plan is not None:
        shared_packet = restored_knowledge_plan.multi_goal_handoff.packet
    elif goal_selection_parent is not None:
        if execution_goal_selection is None or goal_selection_parent.envelope != query_envelope:
            raise ValueError("GOAL_SELECTION_PARENT_CONTEXT_MISMATCH")
        shared_packet = goal_selection_parent.packet
    elif shared_context_enabled:
        context_agent = query_agent or ConversationQueryAgent(
            query_rewriter, resolver=resolve_context
        )
        memory_config = dict(_working_memory_config())
        memory_config.update(memory_config_override or {})
        context_tool = ConversationContextTool(
            query_agent=context_agent,
            memory_config=memory_config,
        )
        envelope = AgentRunEnvelope(
            request_id=request_id,
            session_id=request.session_id,
            workspace_mode=request.workspace_mode,
            raw_query=request.message,
            release_id=release_id,
        )
        try:
            shared_packet = await anyio.to_thread.run_sync(
                lambda: context_tool.build_packet(
                    envelope=envelope, full_history=request.history, query_plan=query_plan_override
                )
            )
            if analysis_turn and not request.clarification_resume:
                shared_packet = analysis_turn.attach(shared_packet)
        except Exception:
            _record_lineage(
                lineage,
                "context.packet.created",
                LineageProjection(
                    schema="context_packet",
                    reason="STAGE_FAILED",
                    status="error",
                ),
            )
            raise
        _record_lineage(
            lineage,
            "context.packet.created",
            LineageProjection(
                schema="context_packet",
                ref=f"context:{shared_packet.context_packet_id}",
                count=shared_packet.selected_count,
                reason="CONTEXT_BUILT",
            ),
        )
        logger.info(
            "chat context request_id=%s session_revision=%s packet_id=%s action=%s selection=%s reason=%s selected=%s",
            request_id,
            query_envelope.conversation_context.message_store_revision
            if query_envelope is not None
            else None,
            shared_packet.context_packet_id,
            shared_packet.query_plan.action,
            shared_packet.selection_mode,
            shared_packet.relevance_reason,
            shared_packet.selected_count,
        )
        if route_plan_service is None:
            _record_lineage(
                lineage,
                "understanding.candidate.created",
                LineageProjection(
                    schema="understanding_candidate",
                    ref=f"action:{shared_packet.query_plan.action}",
                    reason="UNDERSTANDING_RESOLVED",
                ),
            )
        if shadow_history is not None:
            shadow_packet = await anyio.to_thread.run_sync(
                lambda: context_tool.build_packet(
                    envelope=envelope,
                    full_history=shadow_history,
                    query_plan=shared_packet.query_plan,
                )
            )
            memory_comparison = compare_memory_packets(shared_packet, shadow_packet)
    return restored_knowledge_plan, shared_packet, memory_comparison


async def _emit_multi_goal_projection_events(
    *,
    projection: GoalCatalogDeliveryProjectionV1
    | GoalCompositeDeliveryProjectionV1
    | GoalDeliveryProjectionV1,
    handoff: MultiGoalRouteHandoffV1,
    outcome: Any,
    goal_progress: ExecutionProgress | None,
    request: ChatRequest,
    request_id: str,
    request_started: float,
    release_id: str | None,
    query_envelope: QueryEnvelope | None,
    delivery_view_consumer: Callable[[AnswerViewModelV1 | AnswerViewModelV2], None] | None,
    sink: ObservabilitySink,
    invoked: bool,
    retrieved: bool,
) -> AsyncIterator[BaseModel]:
    catalog_projection = isinstance(projection, GoalCatalogDeliveryProjectionV1)
    document_narrative = get_settings().flags.goal_document_synthesis_v1
    answer_text = (
        projection.text
        if catalog_projection
        else render_goal_composite_delivery_text(projection, document_narrative=document_narrative)
        if isinstance(projection, GoalCompositeDeliveryProjectionV1)
        else render_goal_delivery_text(projection, document_narrative=document_narrative)
    )
    if goal_progress is None:
        yield StartEvent(
            request_id=request_id,
            session_id=request.session_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
    yield _packet_context_event(handoff.packet)
    executed = {
        result.capability_id for result in outcome.batch.results if result.status != "blocked"
    }
    ran_business = bool(
        executed
        & (
            PROTECTED_DETAIL_RULES
            | {"business_lookup", "business_order_range_lookup", "descriptive_analytics"}
        )
    )
    ran_documents = bool(
        executed
        & {
            "knowledge_search",
            "knowledge_catalog",
            "knowledge_document_full_text",
            "attachment_full_text_analysis",
            "attachment_targeted_retrieval",
        }
    )
    delivery_route = ("hybrid" if ran_documents else "db") if ran_business else "doc"
    yield RouteEvent(
        route=delivery_route,
        reason="multi_goal_delivery_v1",
        flags={
            "answer_view_expected": delivery_view_consumer is not None and not catalog_projection
        },
    )
    if delivery_view_consumer is not None:
        if isinstance(projection, GoalCompositeDeliveryProjectionV1):
            delivery_view_consumer(
                project_goal_composite_answer_view(
                    projection,
                    locale=query_envelope.query_input.locale,
                    timezone=query_envelope.query_input.timezone,
                    document_narrative=document_narrative,
                )
            )
        elif isinstance(projection, GoalDeliveryProjectionV1):
            delivery_view_consumer(
                project_goal_delivery_answer_view(
                    projection,
                    locale=query_envelope.query_input.locale,
                    timezone=query_envelope.query_input.timezone,
                    document_narrative=document_narrative,
                )
            )
    excerpts = tuple(
        excerpt
        for result in outcome.batch.results
        if result.capability_id == "knowledge_search" and result.status == "ok"
        for excerpt in result.typed_payload.excerpts
    )
    table_hits = sum(item.source_type == "table_fact" for item in excerpts)
    vector_hits = sum(item.source_type == "chunk" for item in excerpts)
    if delivery_route != "db":
        yield RetrievalEvent(
            planner="goal_execution_plan.v1",
            table_fact_hits=table_hits,
            vector_hits=vector_hits,
        )
    for chunk in _answer_delta_chunks(answer_text):
        yield AnswerDeltaEvent(content=chunk)
        await anyio.lowlevel.checkpoint()
    yield CitationsEvent(
        items=[]
        if catalog_projection
        else [_project_primary_citation(item) for item in projection.citation_catalog]
    )
    if goal_progress is not None:
        yield TaskProgressEvent(
            progress=goal_progress.finish_delivery(
                "refused" if projection.outcome == "insufficient" else projection.outcome,
            )
        )
    done = DoneEvent(
        request_id=request_id,
        latency_ms=int((time.monotonic() - request_started) * 1000),
    )
    yield done
    _record_query_after_done(
        sink,
        QueryLogRecord(
            request_id=request_id,
            route=delivery_route,
            query_type="multi_goal",
            kb_id=request.kb_id,
            release_id=release_id,
            latency_ms=done.latency_ms,
            table_fact_hits=table_hits,
            vector_hits=vector_hits,
            reason_codes=(
                ["GOAL_CATALOG_DELIVERY_READY"]
                if catalog_projection
                else list(projection.reason_codes)
            ),
            disposition="proceed",
            authorization_outcome="full",
            execution_invoked=invoked,
            retrieval_invoked=retrieved,
        ),
    )


def _allow_partial_knowledge_facts(
    handoff: MultiGoalRouteHandoffV1,
    status: GoalEvidenceStatusBatchV1,
    *,
    enabled: bool,
    synthesis: bool,
) -> bool:
    """Apply the same gate to initial evidence and each revised batch."""
    return (
        enabled
        and status.outcome == "ready"
        and all(entry.outcome == "ready" for entry in status.entries)
        and all(
            goal.goal_type == "knowledge.question_answer"
            and goal.output_intent != "document_catalog"
            and not bound_point_difference(goal)
            and not (synthesis and goal.output_intent in {"summary", "comparison"})
            and not goal.depends_on_goal_ids
            for goal in handoff.route.goals
        )
    )


async def _stream_multi_goal_handoff(
    *,
    analysis_turn: AnalysisTurn | None = None,
    route_planning: RoutePlanningResult,
    request: ChatRequest,
    request_id: str,
    request_started: float,
    release_id: str | None,
    query_envelope: QueryEnvelope | None,
    route_plan_service: RoutePlanService,
    restored_knowledge_plan: Any,
    knowledge_agent_exchange: Any,
    knowledge_material_finalization_consumer: Callable[[Mapping[str, Any]], None] | None,
    supervisor_plan: SupervisorTaskPlanV1 | None,
    supervisor_goal_control: GoalExecutionControl | None,
    goal_orchestration_runtime: GoalOrchestrationRuntime | None,
    goal_evidence_assembler: EvidenceAssembler | None,
    goal_business_date_reader: GoalBusinessDateReader | None,
    goal_business_date_review_enabled: bool,
    goal_topic_review_reader: GoalTopicReviewReader | None,
    goal_document_topics_enabled: bool,
    goal_catalog_snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None,
    goal_catalog_topic_reader: CatalogTopicReviewReader | None,
    goal_document_catalog_enabled: bool,
    goal_database_query_access_factory: GoalDatabaseQueryAccessFactory | None,
    lf_detail_execution: Any,
    lf_detail_receipt_consumer: Any,
    goal_document_full_text_enabled: bool,
    goal_revision_date_reader: GoalRevisionDateReviewReader | None,
    goal_report_delivery_enabled: bool,
    goal_report_artifact_enabled: bool,
    goal_report_service: Any | None,
    goal_report_actor: Any | None,
    goal_knowledge_strategy: KnowledgeQuestionAnswerStrategy | None,
    goal_knowledge_verifier: KnowledgeSemanticEntailmentVerifier | None,
    goal_section_access_revalidator: Callable[..., None] | None,
    goal_analysis_budget: AnalysisBudget | None,
    goal_fact_partial_delivery_enabled: bool,
    delivery_view_consumer: Callable[[AnswerViewModelV1 | AnswerViewModelV2], None] | None,
    sink: ObservabilitySink,
    badcase_store: Any | None,
) -> AsyncIterator[BaseModel]:
    handoff = route_planning.multi_goal_handoff
    clarification = None
    projection = None
    invoked = False
    retrieved = False
    stage = "execution"
    reason = "MULTI_GOAL_EXECUTION_UNAVAILABLE"
    message = "多目标执行当前不可用，请稍后重试。"
    goal_progress = None
    terminal_progress = "failed"
    terminal_authorization = "full"
    execution_reason_codes: tuple[str, ...] = ()
    try:
        if goal_orchestration_runtime is not None:
            invoked = True

            async def execute_goals():
                if restored_knowledge_plan is not None:
                    knowledge_agent_exchange.check()
                    return knowledge_agent_exchange.outcome
                observe_phase(request_id, "execution")
                return await goal_orchestration_runtime.execute_goal_handoff(
                    handoff,
                    max_calls=len(handoff.route.goals)
                    + int(getattr(get_settings().flags, "goal_execution_feedback_v1", False)),
                    max_elapsed_ms=MAX_EXECUTION_ELAPSED_MS,
                    **(
                        {"goal_control": supervisor_goal_control}
                        if supervisor_goal_control is not None
                        else {}
                    ),
                )

            async with aclosing(
                _primary_progress_events(execute_goals, request, request_id)
            ) as updates:
                async for update in updates:
                    if isinstance(update, ObservedResult):
                        goal_progress = update.progress
                        if update.error is not None:
                            raise update.error
                        outcome = update.value
                    else:
                        yield update
            invoked = outcome.batch is not None and outcome.batch.used_calls > 0
            retrieved = outcome.batch is not None and any(
                result.capability_id == "knowledge_search" for result in outcome.batch.results
            )
            clarification = handoff.route.clarification
            if clarification is not None:
                terminal_progress = "limited"
                reason, message = "ROUTE_PLAN_CLARIFY", clarification.safe_question
            else:
                stage = "evidence"
                catalog_only = (
                    goal_document_catalog_enabled
                    and not handoff.route.unmapped_requirements
                    and all(
                        goal.goal_type == "knowledge.question_answer"
                        and goal.output_intent == "document_catalog"
                        for goal in handoff.route.goals
                    )
                )
                full_text = (
                    goal_document_full_text_enabled
                    and outcome.batch is not None
                    and any(
                        result.capability_id == "knowledge_document_full_text"
                        for result in outcome.batch.results
                    )
                )

                product_dependency_evidence = None

                def has_business_result(*, include_analytics=True):
                    return any(
                        result.status in {"ok", "empty"}
                        and (
                            result.capability_id
                            in {"business_lookup", "business_order_range_lookup"}
                            and goal_database_query_access_factory is not None
                            or result.capability_id in PROTECTED_DETAIL_RULES
                            and lf_detail_execution is not None
                            or include_analytics
                            and result.capability_id == "descriptive_analytics"
                        )
                        for result in outcome.batch.results
                    )

                def finish_business_delivery():
                    nonlocal stage
                    stage = "delivery"
                    return _project_business_handoff(
                        handoff,
                        outcome,
                        goal_database_query_access_factory,
                        lf_detail_execution,
                        lf_detail_receipt_consumer,
                        approved_evidence=product_dependency_evidence,
                        progress=goal_progress,
                        include_queries=supervisor_goal_control is None,
                    )

                def compose_delivery(status, knowledge_request=None):
                    catalog = (
                        finish_catalog_delivery()
                        if goal_document_catalog_enabled
                        and any(
                            goal.output_intent == "document_catalog" for goal in handoff.route.goals
                        )
                        else None
                    )
                    business = finish_business_delivery() if has_business_result() else None
                    composite_type = (
                        GoalCompositeDeliveryProjectionV2
                        if type(knowledge_request) is GoalDeliveryRequestV3
                        else GoalCompositeDeliveryProjectionV1
                    )
                    composite = composite_type.build(
                        route_plan=handoff.route,
                        grant=handoff.grant,
                        status=status,
                        knowledge_request=knowledge_request,
                        catalog=catalog,
                        business=business,
                        projected_at=datetime.now(timezone.utc),
                        report_enabled=goal_report_delivery_enabled
                        and composite_type is GoalCompositeDeliveryProjectionV1,
                    )
                    if (
                        composite_type is GoalCompositeDeliveryProjectionV2
                        or not goal_report_delivery_enabled
                        or not goal_report_artifact_enabled
                        or goal_report_service is None
                        or goal_report_actor is None
                    ):
                        return composite
                    from app.domain.reporting.goal_report_artifact import (
                        GoalReportArtifactRequestV1,
                    )

                    results = []
                    # One original request budget covers every artifact; a report cannot reset it.
                    report_started = time.monotonic()
                    for goal in handoff.route.goals:
                        if goal.goal_type != "delivery.report_request":
                            continue
                        if time.monotonic() - report_started >= 10:
                            from app.domain.reporting.goal_report_result import (
                                GoalReportArtifactResultV1,
                            )

                            results.append(
                                GoalReportArtifactResultV1(
                                    request_id=handoff.grant.request_id,
                                    trace_id=handoff.grant.trace_id,
                                    report_goal_id=goal.goal_id,
                                    outcome="failed",
                                    reason_code="GOAL_REPORT_TIMEOUT",
                                )
                            )
                            continue
                        selected = set(goal.depends_on_goal_ids)
                        report_request = GoalReportArtifactRequestV1.build(
                            composite=composite,
                            report_goal_id=goal.goal_id,
                            actor_context=handoff.envelope.actor_context,
                            runtime_snapshot=handoff.envelope.runtime_snapshot,
                            compilation=outcome.compilation,
                            execution_batch=outcome.batch,
                            knowledge_scopes=tuple(
                                scope
                                for scope in outcome.knowledge_scopes
                                if scope.node_scope.goal_id in selected
                            ),
                            requested_at=datetime.now(timezone.utc),
                        )
                        results.append(
                            goal_report_service.create_goal_report_html(
                                report_request,
                                goal_report_actor,
                                remaining_duration_seconds=max(
                                    0, 10 - (time.monotonic() - report_started)
                                ),
                            )
                        )
                    return GoalCompositeDeliveryProjectionV1.build(
                        route_plan=composite.route_plan,
                        grant=composite.grant,
                        status=composite.status,
                        knowledge_request=composite.knowledge_request,
                        catalog=composite.catalog,
                        business=composite.business,
                        report_enabled=composite.report_enabled,
                        projected_at=composite.projected_at,
                        report_artifacts=tuple(results),
                    )

                def read_catalog_evidence():
                    observe_phase(request_id, "evidence")
                    if goal_catalog_snapshot_service is None or goal_catalog_topic_reader is None:
                        raise ValueError("GOAL_CATALOG_EVIDENCE_SOURCE_UNAVAILABLE")

                    capture = goal_catalog_snapshot_service.capture(
                        request_id=handoff.grant.request_id,
                        trace_id=handoff.grant.trace_id,
                        grant=handoff.grant,
                        retrieval_target_ids=tuple(sorted(handoff.grant.knowledge_base_ids)),
                        include_document_identities=True,
                    )
                    refs = {ref.kb_id: ref for ref in capture.snapshot.knowledge_bases}
                    reviewed = {
                        (
                            item.kb_id,
                            item.document_id,
                        ): goal_catalog_topic_reader.active_topic_review_for_identity(
                            item,
                            refs[item.kb_id],
                        )
                        for item in capture.document_identities
                    }
                    return govern_goal_catalog(
                        handoff.route,
                        handoff.grant,
                        outcome.batch,
                        outcome.knowledge_scopes,
                        capture.snapshot,
                        capture.document_identities,
                        reviewed,
                        contract_version=2,
                    )

                catalog_dependency_evidence = None

                def finish_catalog_delivery():
                    nonlocal stage
                    evidence = read_catalog_evidence()
                    if catalog_dependency_evidence is not None:
                        # Fresh captures have new timestamps; revalidate selection, not time hashes.
                        excluded = {"current_snapshot_hash", "content_hash"}
                        if evidence.model_dump(exclude=excluded) != (
                            catalog_dependency_evidence.model_dump(exclude=excluded)
                        ):
                            raise ValueError("GOAL_CATALOG_DEPENDENCY_PROOF_CHANGED")
                        evidence = catalog_dependency_evidence
                    stage = "analysis"
                    observe_phase(request_id, stage)
                    analysis = analyze_goal_catalog(
                        evidence,
                        handoff.route,
                        handoff.grant,
                        analyzed_at=datetime.now(timezone.utc),
                    )
                    stage = "delivery"
                    observe_phase(request_id, stage)
                    return project_goal_catalog(
                        analysis,
                        handoff.grant,
                        projected_at=datetime.now(timezone.utc),
                    )

                if catalog_only and type(outcome.batch) is GoalExecutionBatchV1:
                    async with aclosing(
                        _primary_progress_events(
                            partial(anyio.to_thread.run_sync, finish_catalog_delivery),
                            request,
                            request_id,
                            progress=goal_progress,
                        )
                    ) as updates:
                        async for update in updates:
                            if isinstance(update, ObservedResult):
                                goal_progress = update.progress
                                if update.error is not None:
                                    raise update.error
                                projection = update.value
                            else:
                                yield update
                    reason = (
                        f"GOAL_CATALOG_DELIVERY_{projection.outcome.upper()}"
                        if projection.outcome in {"ready", "partial", "failed"}
                        else "GOAL_CATALOG_EVIDENCE_INSUFFICIENT"
                    )
                    message = _goal_stage_terminal_message(handoff.route, reason)
                    if projection.outcome == "refused":
                        projection = None
                elif outcome.batch is None and outcome.compilation.plan is None:
                    stage = "execution"
                    reason = "MULTI_GOAL_NO_EXECUTABLE_GOALS"
                    message = _goal_unexecuted_status_message(
                        outcome.compilation,
                        handoff.route,
                        handoff.grant,
                    )
                elif (
                    type(outcome.batch) not in {GoalExecutionBatchV1, GoalExecutionBatchV2}
                    or outcome.admission_context is None
                    and not full_text
                    or goal_evidence_assembler is None
                ):
                    reason = "MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY"
                    message = "多目标执行缺少可核验的证据交接，本次不能生成可靠答案。"
                    if type(outcome.batch) in {GoalExecutionBatchV1, GoalExecutionBatchV2}:
                        status = await anyio.to_thread.run_sync(
                            lambda: build_goal_evidence_status_batch(
                                handoff.route,
                                outcome.compilation,
                                outcome.batch,
                                handoff.grant,
                                assessed_at=datetime.now(timezone.utc),
                            )
                        )
                        message = _goal_terminal_status_message(status)
                        execution_reason_codes = tuple(
                            dict.fromkeys(
                                entry.reason_code
                                for entry in status.entries
                                if entry.outcome == "failed"
                                and entry.reason_code in GOAL_FAILURE_MESSAGES
                            )
                        )
                        if len(execution_reason_codes) == 1 and all(
                            entry.reason_code == execution_reason_codes[0]
                            for entry in status.entries
                        ):
                            stage, reason = "execution", execution_reason_codes[0]
                        if outcome.admission_context is None and (
                            has_business_result()
                            or goal_document_catalog_enabled
                            and any(
                                result.status in {"ok", "empty"}
                                and result.capability_id == "knowledge_catalog"
                                for result in outcome.batch.results
                            )
                        ):
                            async with aclosing(
                                _primary_progress_events(
                                    partial(
                                        anyio.to_thread.run_sync,
                                        lambda: compose_delivery(status),
                                    ),
                                    request,
                                    request_id,
                                    progress=goal_progress,
                                )
                            ) as updates:
                                async for update in updates:
                                    if isinstance(update, ObservedResult):
                                        goal_progress = update.progress
                                        if update.error is not None:
                                            raise update.error
                                        projection = update.value
                                    else:
                                        yield update
                            if projection.outcome == "refused":
                                projection = None
                else:

                    def finish_supplement_delivery():
                        nonlocal stage, terminal_progress
                        exchange = knowledge_agent_exchange
                        if exchange is None or exchange.supplement is None:
                            raise ValueError("GOAL_SUPPLEMENT_MATERIAL_MISSING")
                        exchange.check()
                        parent_request = exchange.analysis_request
                        if parent_request is None:
                            raise ValueError("GOAL_SUPPLEMENT_PARENT_ANALYSIS_MISSING")
                        supplement = exchange.supplement
                        batch = GoalKnowledgeSupplementBatchV1.model_validate(supplement["batch"])
                        context = TypeAdapter(
                            GoalDocumentAdmissionContextV1
                            | GoalDocumentAdmissionContextV2
                            | GoalDocumentAdmissionContextV3
                            | GoalDocumentAdmissionContextV4
                            | GoalDocumentAdmissionContextV5
                            | GoalDocumentAdmissionContextV6
                        ).validate_python(supplement["admission_context"])
                        from app.domain.skill_runtime.knowledge_scope import (
                            GoalKnowledgeScopeV1,
                        )

                        supplement_scopes = tuple(
                            GoalKnowledgeScopeV1.model_validate(item)
                            for item in supplement.get("knowledge_scopes", ())
                        )
                        if not supplement_scopes:
                            raise ValueError("GOAL_SUPPLEMENT_KNOWLEDGE_SCOPE_MISSING")
                        assembler = goal_evidence_assembler
                        if assembler is None:
                            raise ValueError("GOAL_SUPPLEMENT_EVIDENCE_UNAVAILABLE")
                        if getattr(parent_request, "schema_version", None) not in {
                            "goal-analysis-request.v1",
                            "goal-analysis-request.v3",
                            "goal-analysis-request.v8",
                        }:
                            raise ValueError("GOAL_SUPPLEMENT_ANALYSIS_VERSION_UNSUPPORTED")
                        if (
                            goal_knowledge_strategy is None
                            or goal_knowledge_verifier is None
                            or goal_analysis_budget is None
                        ):
                            return (
                                None,
                                "GOAL_ANALYSIS_UNAVAILABLE",
                                _goal_stage_terminal_message(
                                    handoff.route,
                                    "GOAL_ANALYSIS_UNAVAILABLE",
                                ),
                            )
                        assessed_at = datetime.now(timezone.utc)
                        for scope in supplement_scopes:
                            scope.require_current(assessed_at)
                            revalidate_goal_knowledge_scope(
                                scope,
                                goal_section_access_revalidator,
                                stage="evidence_ingress",
                            )
                        exchange.check()
                        processing = assembler.ingest_goal_documents(
                            batch,
                            compilation=outcome.compilation,
                            grant=handoff.grant,
                            scopes=supplement_scopes,
                            assessed_at=assessed_at,
                            admission_context=context,
                            route=handoff.route,
                        )
                        admission = EvidenceAdmissionGate(
                            default_admission_policy(
                                policy_snapshot_version=context.runtime_ref.policy_snapshot_version,
                            )
                        ).admit_goal_documents(
                            processing,
                            admission_context=context,
                            batch=batch,
                            grant=handoff.grant,
                            route=handoff.route,
                            scopes=supplement_scopes,
                            assessed_at=assessed_at,
                        )
                        governance = assembler.assemble_goal_governance(
                            processing,
                            admission,
                            context,
                            handoff.route,
                        )
                        supplement_view = assembler._build_goal_document_evidence_view(
                            processing,
                            admission,
                            context,
                            handoff.route,
                            governance,
                            handoff.grant,
                            built_at=assessed_at,
                            eligible_goal_ids=None,
                        )
                        merged_view = assembler.merge_goal_document_supplement_view(
                            parent_request.evidence_view,
                            supplement_view,
                            batch,
                            built_at=assessed_at,
                        )
                        revised_request = build_goal_supplement_analysis_request(
                            parent_request,
                            merged_view,
                            route_plan=handoff.route,
                            handoff_at=assessed_at,
                        )
                        exchange.check()
                        # The prior draft only knows the parent evidence IDs. Draft again from the merged view.
                        synthesis = getattr(
                            get_settings().flags, "goal_document_synthesis_v1", False
                        )
                        supplement_fact_partial = _allow_partial_knowledge_facts(
                            handoff,
                            revised_request.status_batch,
                            synthesis=synthesis,
                            enabled=goal_fact_partial_delivery_enabled
                            and route_plan_service.subject_clarification_enabled,
                        )
                        stage = "analysis"
                        observe_phase(request_id, stage)
                        analysis = analyze_goal_documents(
                            revised_request,
                            goal_knowledge_strategy,
                            goal_knowledge_verifier,
                            section_consumer=goal_verified_section_consumer(
                                revised_request,
                                supplement_scopes,
                                goal_section_access_revalidator,
                            ),
                            subject_clarification_v1=route_plan_service.subject_clarification_enabled,
                            fact_partial_delivery_v1=supplement_fact_partial,
                            record_range_lookup_v1=getattr(
                                route_plan_service,
                                "record_range_lookup_enabled",
                                False,
                            ),
                            quality_v1=getattr(
                                get_settings().flags,
                                "goal_analysis_quality_v1",
                                False,
                            ),
                            document_synthesis_v1=synthesis,
                            **(
                                {
                                    "coverage_consumer": exchange.receive_coverage,
                                    "evidence_gap_consumer": exchange.receive_evidence_assessment,
                                }
                                if supervisor_plan is not None
                                else {}
                            ),
                        )
                        exchange.receive_analysis(analysis)
                        exchange.check()
                        stage = "delivery"
                        observe_phase(request_id, stage)
                        delivery_request = build_goal_supplement_delivery_request(
                            revised_request,
                            analysis,
                            handoff.grant,
                            requested_at=datetime.now(timezone.utc),
                        )
                        delivery = project_goal_delivery(delivery_request)
                        if delivery.outcome not in {
                            "ready",
                            "partial",
                            "insufficient",
                        }:
                            terminal_progress = (
                                "refused" if delivery.outcome == "refused" else "failed"
                            )
                            return (
                                None,
                                "GOAL_SUPPLEMENT_DELIVERY_NOT_READY",
                                "\n\n".join(
                                    render_goal_delivery_entry(entry, {})
                                    for entry in delivery.entries
                                ),
                            )
                        exchange.commit_supplement(
                            revised_request,
                            delivery_request,
                            delivery,
                            persist_finalization=knowledge_material_finalization_consumer,
                        )
                        return delivery, "GOAL_DELIVERY_READY", ""

                    def finish_goal_delivery():
                        nonlocal \
                            stage, \
                            clarification, \
                            catalog_dependency_evidence, \
                            terminal_progress
                        if (
                            knowledge_agent_exchange is not None
                            and knowledge_agent_exchange.finalization is not None
                        ):
                            exchange = knowledge_agent_exchange
                            exchange.check()
                            assessed_at = datetime.now(timezone.utc)
                            for scope in exchange.finalized_scopes():
                                scope.require_current(assessed_at)
                                revalidate_goal_knowledge_scope(
                                    scope,
                                    goal_section_access_revalidator,
                                    stage="delivery",
                                )
                            exchange.check()
                            stage = "delivery"
                            observe_phase(request_id, stage)
                            return (
                                exchange.finalized_delivery(),
                                "GOAL_DELIVERY_READY",
                                "",
                            )
                        if (
                            knowledge_agent_exchange is not None
                            and knowledge_agent_exchange.supplement is not None
                        ):
                            return finish_supplement_delivery()
                        observe_phase(request_id, "evidence")
                        assessed_at = datetime.now(timezone.utc)
                        batch = outcome.batch
                        context = outcome.admission_context
                        assembler = goal_evidence_assembler
                        processing = admission = governance = None
                        if context is not None:
                            if goal_document_topics_enabled and type(context) in {
                                GoalDocumentAdmissionContextV3,
                                GoalDocumentAdmissionContextV4,
                                GoalDocumentAdmissionContextV5,
                                GoalDocumentAdmissionContextV6,
                            }:
                                if goal_topic_review_reader is None:
                                    raise ValueError("GOAL_TOPIC_REVIEW_READER_UNAVAILABLE")
                                require_current_goal_topics(
                                    context, batch, goal_topic_review_reader
                                )
                            if goal_business_date_review_enabled and any(
                                item.freshness.status == "known" for item in context.items
                            ):
                                if goal_business_date_reader is None:
                                    raise ValueError("GOAL_BUSINESS_DATE_READER_UNAVAILABLE")
                                require_current_goal_business_dates(
                                    context,
                                    batch,
                                    goal_business_date_reader,
                                )
                            processing = assembler.ingest_goal_documents(
                                batch,
                                compilation=outcome.compilation,
                                grant=handoff.grant,
                                scopes=outcome.knowledge_scopes,
                                assessed_at=assessed_at,
                                admission_context=context,
                                route=handoff.route,
                                **(
                                    {
                                        "continuation_checkpoint": outcome.continuation_checkpoint,
                                        "continuation_context": GoalToolExecutionContext(
                                            compilation=outcome.compilation,
                                            route=handoff.route,
                                            grant=handoff.grant,
                                        ),
                                        "original_request_id": (
                                            handoff.pending_state or handoff.previous_pending_state
                                        ).original_request_id,
                                        "conversation_session_id": (
                                            handoff.pending_state or handoff.previous_pending_state
                                        ).session_id,
                                    }
                                    if type(batch) is GoalExecutionBatchV2
                                    else {}
                                ),
                            )
                            admission = EvidenceAdmissionGate(
                                default_admission_policy(
                                    policy_snapshot_version=context.runtime_ref.policy_snapshot_version,
                                )
                            ).admit_goal_documents(
                                processing,
                                admission_context=context,
                                batch=batch,
                                grant=handoff.grant,
                                route=handoff.route,
                                scopes=outcome.knowledge_scopes,
                                assessed_at=assessed_at,
                            )
                            governance = assembler.assemble_goal_governance(
                                processing,
                                admission,
                                context,
                                handoff.route,
                            )
                        partial = False
                        partial_v3 = False
                        if not full_text and governance.sufficiency != "sufficient":
                            status = build_goal_evidence_status_batch(
                                handoff.route,
                                outcome.compilation,
                                batch,
                                handoff.grant,
                                assessed_at=assessed_at,
                                processing=processing,
                                admission=admission,
                                admission_context=context,
                                governance=governance,
                                scopes=outcome.knowledge_scopes,
                            )
                            business_failure_partial = (
                                has_business_result(include_analytics=False)
                                and any(
                                    goal.goal_type
                                    in {
                                        "business.order.lookup",
                                        "business.order_shipments",
                                        *DETAIL_GOAL_RULES,
                                    }
                                    for goal in handoff.route.goals
                                )
                                and any(entry.outcome == "failed" for entry in status.entries)
                                and all(
                                    entry.outcome in {"failed", "unsupported", "blocked"}
                                    for entry in status.entries
                                )
                            )
                            # Only actual empty searches, never rejected documents,
                            # can accompany independently verified analytics.
                            empty_search_partial = (
                                not admission.decisions
                                and independent_analytics_with_empty_search(handoff.route, status)
                                and all(
                                    (result.capability_id, result.status)
                                    in {
                                        ("knowledge_search", "empty"),
                                        ("descriptive_analytics", "ok"),
                                    }
                                    for result in batch.results
                                )
                            )
                            if business_failure_partial or empty_search_partial:
                                projection = compose_delivery(status)
                                if projection.outcome in {"ready", "partial"}:
                                    return projection, "GOAL_DELIVERY_READY", ""
                            partial = (
                                type(context)
                                in {
                                    GoalDocumentAdmissionContextV1,
                                    GoalDocumentAdmissionContextV3,
                                }
                                and batch.disposition == "partial"
                                and not handoff.route.unmapped_requirements
                                and all(
                                    goal.goal_type == "knowledge.question_answer"
                                    and not goal.depends_on_goal_ids
                                    for goal in handoff.route.goals
                                )
                                and {item.outcome for item in status.entries}
                                == {"failed", "covered_not_ready"}
                            )
                            partial_v3 = (
                                type(handoff.route) in COMPOSITE_ROUTE_TYPES
                                and any(
                                    item.outcome == "covered_not_ready" for item in status.entries
                                )
                                and all(
                                    item.outcome
                                    in {
                                        "covered_not_ready",
                                        "failed",
                                        "unsupported",
                                        "blocked",
                                    }
                                    for item in status.entries
                                )
                            )
                            partial = partial or partial_v3
                            if not partial:
                                logger.info(
                                    "subject clarification gate request_id=%s enabled=%s",
                                    request_id,
                                    route_plan_service.subject_clarification_enabled,
                                )
                                if route_plan_service.subject_clarification_enabled:
                                    from app.application.evidence.subject_clarification_evidence import (
                                        build_subject_clarification_evidence,
                                    )

                                    proof = build_subject_clarification_evidence(
                                        handoff,
                                        outcome,
                                        processing=processing,
                                        admission=admission,
                                        governance=governance,
                                        assessed_at=assessed_at,
                                    )
                                    if proof is not None:
                                        clarification = (
                                            route_plan_service.open_subject_clarification(
                                                handoff=handoff,
                                                proof=proof,
                                                now=assessed_at,
                                            )
                                        )
                                        if clarification is not None:
                                            terminal_progress = "limited"
                                            logger.info(
                                                "subject clarification request_id=%s pending_id=%s goal_id=%s options=%s",
                                                request_id,
                                                clarification.pending_route_state_ref,
                                                proof.goal_id,
                                                len(proof.sources),
                                            )
                                            return (
                                                None,
                                                "SUBJECT_CLARIFICATION_REQUIRED",
                                                clarification.safe_question,
                                            )
                                logger.warning(
                                    "multi-goal evidence refused request_id=%s goals=%s admission=%s coverage=%s",
                                    handoff.grant.request_id,
                                    [
                                        (item.ordinal, item.outcome, item.reason_code)
                                        for item in status.entries
                                    ],
                                    sorted(
                                        {
                                            (item.outcome, reason)
                                            for item in admission.decisions
                                            for reason in item.reason_codes
                                        }
                                    ),
                                    [
                                        (
                                            item.status,
                                            item.reason_codes,
                                            len(item.matching_item_ids),
                                            len(item.mismatched_item_ids),
                                        )
                                        for item in (
                                            *governance.requirement_coverage,
                                            *(
                                                entry.coverage
                                                for entry in getattr(
                                                    governance, "subject_coverage", ()
                                                )
                                            ),
                                        )
                                    ]
                                    if governance is not None
                                    else [],
                                )
                                if all(entry.outcome == "insufficient" for entry in status.entries):
                                    terminal_progress = "refused"
                                return (
                                    None,
                                    "GOAL_EVIDENCE_INSUFFICIENT",
                                    _goal_terminal_status_message(
                                        status,
                                        undated_validity_goals=frozenset(
                                            goal.goal_id
                                            for goal in handoff.route.goals
                                            if goal.document_answer_purpose == "business_validity"
                                            and goal_business_date_unknown(admission, goal.goal_id)
                                        ),
                                    ),
                                )
                        if full_text:
                            if (
                                goal_catalog_snapshot_service is None
                                or goal_revision_date_reader is None
                            ):
                                raise ValueError("GOAL_FULLTEXT_EVIDENCE_SOURCE_UNAVAILABLE")
                            full_evidence = build_goal_revision_full_text_evidence(
                                handoff,
                                outcome,
                                goal_catalog_snapshot_service,
                                goal_revision_date_reader,
                                datetime.now(timezone.utc),
                                clock=lambda: datetime.now(timezone.utc),
                                undated_content_enabled=get_settings().flags.knowledge_undated_content_v1,
                            )
                            if any(entry.outcome == "refused" for entry in full_evidence.entries):
                                reason_code = (
                                    "DOCUMENT_BUSINESS_DATE_UNKNOWN"
                                    if any(
                                        "DOCUMENT_BUSINESS_DATE_UNKNOWN" in entry.reason_codes
                                        for entry in full_evidence.entries
                                    )
                                    else "GOAL_EVIDENCE_INSUFFICIENT"
                                )
                                return (
                                    None,
                                    reason_code,
                                    _goal_stage_terminal_message(handoff.route, reason_code),
                                )
                            if not full_evidence.items and (
                                governance is None or governance.sufficiency != "sufficient"
                            ):
                                status = build_goal_evidence_status_batch(
                                    handoff.route,
                                    outcome.compilation,
                                    batch,
                                    handoff.grant,
                                    assessed_at=datetime.now(timezone.utc),
                                    processing=processing,
                                    admission=admission,
                                    admission_context=context,
                                    governance=governance,
                                    scopes=outcome.knowledge_scopes,
                                )
                                delivery = compose_delivery(status)
                                if delivery.outcome in {"ready", "partial"}:
                                    return delivery, "GOAL_DELIVERY_READY", ""
                                return (
                                    None,
                                    "GOAL_EVIDENCE_NOT_READY",
                                    _goal_terminal_status_message(status),
                                )
                            view = assembler.build_goal_document_evidence_view_v4(
                                handoff.route,
                                outcome.compilation,
                                batch,
                                handoff.grant,
                                full_evidence,
                                built_at=datetime.now(timezone.utc),
                                processing=processing,
                                admission=admission,
                                admission_context=context,
                                governance=governance,
                                scopes=outcome.knowledge_scopes,
                            )
                        elif (
                            partial_v3
                            and getattr(get_settings().flags, "product_linkage_v1", False)
                            and any(
                                g.goal_type == "knowledge.question_answer"
                                and any(
                                    parent.goal_type == "business.order_grade"
                                    and parent.goal_id in g.depends_on_goal_ids
                                    for parent in handoff.route.goals
                                )
                                for g in handoff.route.goals
                            )
                        ):
                            product_dependency_evidence = build_goal_business_evidence(
                                handoff,
                                outcome.compilation,
                                batch,
                                goal_database_query_access_factory,
                                assessed_at=datetime.now(timezone.utc),
                                lf_detail_execution=lf_detail_execution,
                            )
                            view = assembler.build_goal_document_evidence_view_v7(
                                processing,
                                admission,
                                context,
                                handoff.route,
                                governance,
                                handoff.grant,
                                batch,
                                outcome.compilation,
                                outcome.knowledge_scopes,
                                product_dependency_evidence,
                                built_at=datetime.now(timezone.utc),
                                result_relations=lf_detail_execution.result_relations,
                            )
                        elif (
                            partial_v3
                            and goal_document_catalog_enabled
                            and getattr(get_settings().flags, "goal_result_binding_v1", False)
                            and any(
                                goal.depends_on_goal_ids
                                for goal in handoff.route.goals
                                if goal.goal_id
                                in {
                                    item.goal_id
                                    for item in status.entries
                                    if item.outcome == "covered_not_ready"
                                }
                            )
                        ):
                            catalog_dependency_evidence = read_catalog_evidence()
                            view = assembler.build_goal_document_evidence_view_v5(
                                processing,
                                admission,
                                context,
                                handoff.route,
                                governance,
                                handoff.grant,
                                batch,
                                outcome.compilation,
                                outcome.knowledge_scopes,
                                catalog_dependency_evidence,
                                built_at=datetime.now(timezone.utc),
                            )
                        elif partial_v3:
                            view = assembler.build_goal_document_partial_evidence_view_v3(
                                processing,
                                admission,
                                context,
                                handoff.route,
                                governance,
                                handoff.grant,
                                batch,
                                outcome.compilation,
                                outcome.knowledge_scopes,
                                built_at=datetime.now(timezone.utc),
                            )
                        elif partial:
                            eligible = tuple(
                                item.goal_id
                                for item in status.entries
                                if item.outcome == "covered_not_ready"
                            )
                            view = assembler.build_goal_document_partial_evidence_view(
                                processing,
                                admission,
                                context,
                                handoff.route,
                                governance,
                                handoff.grant,
                                batch,
                                outcome.knowledge_scopes,
                                eligible_goal_ids=eligible,
                                built_at=datetime.now(timezone.utc),
                            )
                        else:
                            view = assembler.build_goal_document_evidence_view(
                                processing,
                                admission,
                                context,
                                handoff.route,
                                governance,
                                handoff.grant,
                                built_at=datetime.now(timezone.utc),
                            )
                        status = build_goal_evidence_status_batch(
                            handoff.route,
                            outcome.compilation,
                            batch,
                            handoff.grant,
                            assessed_at=datetime.now(timezone.utc),
                            processing=processing,
                            admission=admission,
                            admission_context=context,
                            governance=governance,
                            view=view,
                            scopes=outcome.knowledge_scopes,
                        )
                        if (
                            status.outcome not in {"ready", "not_ready"}
                            if full_text
                            else status.outcome != ("not_ready" if partial else "ready")
                        ):
                            return (
                                None,
                                "GOAL_EVIDENCE_NOT_READY",
                                _goal_terminal_status_message(status),
                            )
                        if (
                            goal_knowledge_strategy is None
                            or goal_knowledge_verifier is None
                            or goal_analysis_budget is None
                        ):
                            stage = "analysis"
                            observe_phase(request_id, stage)
                            return (
                                None,
                                "GOAL_ANALYSIS_UNAVAILABLE",
                                _goal_stage_terminal_message(
                                    handoff.route,
                                    "GOAL_ANALYSIS_UNAVAILABLE",
                                ),
                            )
                        stage = "analysis"
                        observe_phase(request_id, stage)
                        record_ids = {
                            goal.goal_id
                            for goal in handoff.route.goals
                            if goal.goal_type == "business.order.lookup"
                        }
                        record_times = {
                            handoff.goal_ids[local.candidate_id]: local.time_scope
                            for local in handoff.resolved.goal_resolutions
                            if local.time_scope is not None
                            and handoff.goal_ids[local.candidate_id] in record_ids
                        }
                        synthesis = getattr(
                            get_settings().flags, "goal_document_synthesis_v1", False
                        )
                        fact_partial = _allow_partial_knowledge_facts(
                            handoff,
                            status,
                            synthesis=synthesis,
                            enabled=goal_fact_partial_delivery_enabled
                            and route_plan_service.subject_clarification_enabled,
                        )
                        if view.schema_version == "goal-document-evidence-view.v7":
                            analysis_request = build_goal_analysis_request_v7(
                                handoff.route,
                                handoff.grant,
                                status,
                                view,
                                goal_analysis_budget,
                                handoff_at=datetime.now(timezone.utc),
                            )
                        elif view.schema_version == "goal-document-evidence-view.v5":
                            analysis_request = build_goal_analysis_request_v5(
                                handoff.route,
                                handoff.grant,
                                status,
                                view,
                                goal_analysis_budget,
                                handoff_at=datetime.now(timezone.utc),
                            )
                        elif full_text:
                            analysis_request = build_goal_analysis_request_v4(
                                handoff.route,
                                handoff.grant,
                                status,
                                view,
                                goal_analysis_budget,
                                handoff_at=datetime.now(timezone.utc),
                                record_time_scopes=record_times,
                            )
                        elif partial_v3:
                            analysis_request = build_goal_analysis_request_v3(
                                handoff.route,
                                handoff.grant,
                                status,
                                view,
                                goal_analysis_budget,
                                handoff_at=datetime.now(timezone.utc),
                                record_time_scopes=record_times,
                            )
                        elif partial:
                            analysis_request = build_goal_analysis_request_v2(
                                handoff.route,
                                handoff.grant,
                                status,
                                view,
                                goal_analysis_budget,
                                handoff_at=datetime.now(timezone.utc),
                            )
                        else:
                            analysis_request = build_goal_analysis_request(
                                handoff.route,
                                handoff.grant,
                                status,
                                view,
                                goal_analysis_budget,
                                handoff_at=datetime.now(timezone.utc),
                                record_time_scopes=record_times,
                                allow_partial_facts=fact_partial,
                            )
                        knowledge_strategy = goal_knowledge_strategy
                        if knowledge_agent_exchange is not None:
                            analysis_request = knowledge_agent_exchange.admit(
                                route_planning, outcome, analysis_request, fact_partial=fact_partial
                            )
                            status = analysis_request.status_batch
                            if knowledge_agent_exchange.proposals is not None:
                                knowledge_strategy = goal_knowledge_strategy.with_proposals(
                                    knowledge_agent_exchange.proposals
                                )
                        analysis = analyze_goal_documents(
                            analysis_request,
                            knowledge_strategy,
                            goal_knowledge_verifier,
                            section_consumer=goal_verified_section_consumer(
                                analysis_request,
                                outcome.knowledge_scopes,
                                goal_section_access_revalidator,
                            ),
                            subject_clarification_v1=route_plan_service.subject_clarification_enabled,
                            fact_partial_delivery_v1=fact_partial,
                            record_range_lookup_v1=getattr(
                                route_plan_service, "record_range_lookup_enabled", False
                            ),
                            quality_v1=getattr(
                                get_settings().flags, "goal_analysis_quality_v1", False
                            ),
                            document_synthesis_v1=synthesis,
                            **(
                                {
                                    "coverage_consumer": knowledge_agent_exchange.receive_coverage,
                                    "evidence_gap_consumer": knowledge_agent_exchange.receive_evidence_assessment,
                                }
                                if supervisor_plan is not None
                                and knowledge_agent_exchange is not None
                                else {}
                            ),
                        )
                        for entry in analysis.entries:
                            logger.info(
                                "goal analysis result request_id=%s goal_id=%s outcome=%s reason_codes=%s",
                                request_id,
                                entry.goal_id,
                                entry.outcome,
                                entry.reason_codes,
                            )
                        if knowledge_agent_exchange is not None:
                            knowledge_agent_exchange.receive_analysis(analysis)
                        stage = "delivery"
                        observe_phase(request_id, stage)
                        delivery_builder = (
                            build_goal_delivery_request_v7
                            if view.schema_version == "goal-document-evidence-view.v7"
                            else build_goal_delivery_request_v5
                            if view.schema_version == "goal-document-evidence-view.v5"
                            else build_goal_delivery_request_v4
                            if full_text
                            else build_goal_delivery_request_v3
                            if partial_v3
                            else build_goal_delivery_request_v2
                            if partial
                            else build_goal_delivery_request
                        )
                        delivery_request = delivery_builder(
                            analysis_request,
                            analysis,
                            handoff.grant,
                            requested_at=datetime.now(timezone.utc),
                        )
                        delivery = (
                            compose_delivery(status, delivery_request)
                            if full_text or partial_v3
                            else project_goal_delivery(delivery_request)
                        )
                        if delivery.outcome not in {"ready", "partial", "insufficient"}:
                            terminal_progress = (
                                "refused" if delivery.outcome == "refused" else "failed"
                            )
                            return (
                                None,
                                "GOAL_DELIVERY_NOT_READY",
                                delivery.text
                                if isinstance(delivery, GoalCompositeDeliveryProjectionV1)
                                else "\n\n".join(
                                    render_goal_delivery_entry(entry, {})
                                    for entry in delivery.entries
                                ),
                            )
                        return delivery, "GOAL_DELIVERY_READY", ""

                    async with aclosing(
                        _primary_progress_events(
                            partial(anyio.to_thread.run_sync, finish_goal_delivery),
                            request,
                            request_id,
                            progress=goal_progress,
                        )
                    ) as updates:
                        async for update in updates:
                            if isinstance(update, ObservedResult):
                                goal_progress = update.progress
                                if update.error is not None:
                                    raise update.error
                                projection, reason, message = update.value
                            else:
                                yield update
    except KnowledgeEvidenceReady:
        return
    except Exception as exc:
        reason = (
            GOAL_EXECUTION_REFUSED_REASON
            if isinstance(exc, PermissionError)
            else exc.code
            if isinstance(exc, (KnowledgeBaseSnapshotError, KnowledgeBaseRealtimeAccessDenied))
            else f"MULTI_GOAL_{stage.upper()}_FAILED"
        )
        if isinstance(exc, (PermissionError, KnowledgeBaseRealtimeAccessDenied)):
            terminal_progress = "refused"
            terminal_authorization = "denied"
        message = _goal_stage_terminal_message(handoff.route, reason)
        await anyio.to_thread.run_sync(
            lambda: route_plan_service.terminate_multi_goal_handoff(handoff)
        )
        logger.error(
            "multi-goal request stopped request_id=%s stage=%s error_type=%s error_code=%s frames=%s",
            request_id,
            stage,
            type(exc).__name__,
            str(exc)
            if isinstance(exc, KnowledgeBaseRealtimeAccessDenied)
            or str(exc)
            in {
                "GOAL_FULLTEXT_SUBJECT_COVERAGE_INCOMPLETE",
                "GOAL_FULLTEXT_SUBJECT_DOCUMENT_MISMATCH",
                "GOAL_FULLTEXT_DOCUMENT_DERIVATION_INVALID",
                "GOAL_FULLTEXT_CURRENT_RELEASE_PROOF_INVALID",
            }
            else "UNCLASSIFIED",
            [(frame.f_code.co_name, line) for frame, line in traceback.walk_tb(exc.__traceback__)],
        )
    except BaseException:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(
                lambda: route_plan_service.terminate_multi_goal_handoff(handoff)
            )
        raise
    finally:
        if goal_orchestration_runtime is not None:
            goal_orchestration_runtime.release(request_id)
    if projection is not None:
        async for event in _emit_multi_goal_projection_events(
            projection=projection,
            handoff=handoff,
            outcome=outcome,
            goal_progress=goal_progress,
            request=request,
            request_id=request_id,
            request_started=request_started,
            release_id=release_id,
            query_envelope=query_envelope,
            delivery_view_consumer=delivery_view_consumer,
            sink=sink,
            invoked=invoked,
            retrieved=retrieved,
        ):
            if analysis_turn and query_envelope and isinstance(event, DoneEvent):
                analysis_turn.completed = AnalysisAnchorV1.capture(
                    query_envelope, handoff, projection.outcome
                )
            yield event
        return
    if goal_progress is not None and goal_progress.snapshot.status == "running":
        yield TaskProgressEvent(progress=goal_progress.finish(terminal_progress))
    async for event in _route_plan_terminal_events(
        request=request,
        request_id=request_id,
        started=request_started,
        disposition="clarify" if clarification else "reject",
        message=message,
        reason=reason,
        clarification=clarification,
        sink=sink,
        badcase_store=badcase_store,
        release_id=release_id,
        terminal_stage=stage,
        authorization_outcome=terminal_authorization,
        additional_reason_codes=execution_reason_codes,
        workspace_trace_id=str(request.routing_trace_id) if request.routing_trace_id else None,
        execution_invoked=invoked,
        retrieval_invoked=retrieved,
        omit_content_from_log=True,
    ):
        if not (goal_progress is not None and isinstance(event, StartEvent)):
            yield event
    return


async def _stream_fixed_e0_cockpit(
    *,
    request: ChatRequest,
    request_id: str,
    request_started: float,
    release_id: str | None,
    fixed_e0_routing_started_at: datetime,
    fixed_e0_routing_started: float,
    fixed_e0_chat_primary: Any | None,
    query_envelope: QueryEnvelope | None,
    shared_packet: ContextPacket | None,
    route_planning: RoutePlanningResult | None,
    resource_routing_decision: ResourceRoutingDecision | None,
    delivery_view_consumer: Callable[[AnswerViewModelV1 | AnswerViewModelV2], None] | None,
    delivery_view_attempted: Callable[[], None] | None,
    sink: ObservabilitySink,
    badcase_store: Any | None,
) -> AsyncIterator[BaseModel]:
    record_fixed_e0_stage_span(
        sink,
        trace_id=request_id,
        release_id=release_id,
        stage="query_routing",
        started_at=fixed_e0_routing_started_at,
        completed_at=datetime.now(timezone.utc),
        duration_ms=max(0, int((time.monotonic() - fixed_e0_routing_started) * 1000)),
    )
    if (
        fixed_e0_chat_primary is not None
        and query_envelope is not None
        and shared_packet is not None
        and route_planning is not None
        and route_planning.status == "planned"
        and route_planning.plan is not None
        and route_planning.grant is not None
        and resource_routing_decision is not None
        and delivery_view_consumer is not None
    ):
        progress_started = False
        observed_result = None
        try:
            if delivery_view_attempted is not None:
                delivery_view_attempted()
            run_primary = partial(
                fixed_e0_chat_primary.run,
                query_envelope=query_envelope,
                context_packet=shared_packet,
                route_plan=route_planning.plan,
                grant=route_planning.grant,
                resource_routing=resource_routing_decision,
                analysis_directive=route_planning.analysis_directive,
                analysis_directive_decision=route_planning.analysis_directive_decision,
            )
            async with aclosing(
                _primary_progress_events(run_primary, request, request_id)
            ) as progress_events:
                async for update in progress_events:
                    if isinstance(update, ObservedResult):
                        observed_result = update if update.progress is not None else None
                        if update.error is not None:
                            raise update.error
                        primary = update.value
                    else:
                        progress_started = progress_started or isinstance(update, StartEvent)
                        yield update
            if not progress_started:
                yield StartEvent(
                    request_id=request_id,
                    session_id=request.session_id,
                    timestamp=datetime.now(timezone.utc).isoformat(),
                )
            yield _packet_context_event(shared_packet)
            yield RouteEvent(
                route="doc",
                reason="fixed_e0_skill_primary",
                flags={
                    "fixed_e0_primary": True,
                    "skill_id": primary.skill_id,
                    "skill_version": primary.skill_version,
                },
            )
            yield RetrievalEvent(
                planner="fixed_e0_execution_plan.v1",
                table_fact_hits=0,
                vector_hits=0,
                rerank_hits=0,
            )
            try:
                delivery_view_consumer(primary.view_model)
            except Exception as exc:
                raise AttachmentPrimaryDispatcherError(
                    exc.code
                    if isinstance(exc, AttachmentDeliveryAccessDenied)
                    else "ATTACHMENT_PRIMARY_DELIVERY_VIEW_CONSUMER_FAILED",
                    terminal_stage="delivery",
                    execution_invoked=True,
                    retrieval_invoked=True,
                ) from exc
            # Keep JSON responses and stored transcript text aligned with
            # the same governed Delivery view rendered by SSE clients.
            for chunk in _answer_delta_chunks(document_compatibility_text(primary.view_model)):
                yield AnswerDeltaEvent(content=chunk)
                # Give the ASGI transport a scheduling point between verified
                # chunks.  The content has already passed Analysis and Delivery;
                # this changes flush timing only, never verification semantics.
                await anyio.lowlevel.checkpoint()
            yield CitationsEvent(
                items=[_project_primary_citation(item) for item in primary.citations]
            )
            if observed_result is not None:
                yield TaskProgressEvent(
                    progress=observed_result.progress.finish_delivery(primary.view_model.status)
                )
            yield DoneEvent(
                request_id=request_id,
                latency_ms=int((time.monotonic() - request_started) * 1000),
            )
            return
        except Exception as exc:
            if (
                observed_result is not None
                and observed_result.progress.snapshot.status == "running"
            ):
                yield TaskProgressEvent(progress=observed_result.progress.finish("failed"))
            logger.exception(
                "fixed E0 cockpit primary failed",
                extra={"request_id": request_id},
            )
            reason = getattr(exc, "code", "FIXED_E0_COCKPIT_PRIMARY_FAILED")
            async for event in _route_plan_terminal_events(
                request=request,
                request_id=request_id,
                started=request_started,
                disposition="reject",
                message="受治理知识问答暂时无法完成，当前请求不会回退到未受控的执行路径。",
                reason=str(reason),
                sink=sink,
                badcase_store=badcase_store,
                release_id=release_id,
                terminal_stage=(
                    observed_result.progress.snapshot.phase
                    if observed_result is not None
                    and observed_result.progress.snapshot.phase != "planning"
                    else "execution"
                ),
                authorization_outcome=route_planning.grant.scope_outcome,
                workspace_trace_id=(
                    str(request.routing_trace_id) if request.routing_trace_id else None
                ),
                additional_reason_codes=("FIXED_E0_LEGACY_FALLBACK_BLOCKED",),
                execution_invoked=(
                    observed_result is not None
                    and observed_result.progress.snapshot.plan_revision > 0
                ),
                retrieval_invoked=(
                    observed_result is not None and observed_result.progress.retrieval_invoked
                ),
            ):
                if not (progress_started and isinstance(event, StartEvent)):
                    yield event
            return
    async for event in _route_plan_terminal_events(
        request=request,
        request_id=request_id,
        started=request_started,
        disposition="reject",
        message="受治理知识问答主链尚未完成运行配置，当前请求不会回退到旧的知识问答路径。",
        reason="FIXED_E0_COCKPIT_PRIMARY_NOT_CONFIGURED",
        sink=sink,
        badcase_store=badcase_store,
        release_id=release_id,
        terminal_stage="execution",
        authorization_outcome=(
            route_planning.grant.scope_outcome
            if route_planning is not None and route_planning.grant is not None
            else "unavailable"
        ),
        workspace_trace_id=(str(request.routing_trace_id) if request.routing_trace_id else None),
        additional_reason_codes=("FIXED_E0_LEGACY_FALLBACK_BLOCKED",),
    ):
        yield event
    return


async def _stream_governed_attachment_primary(
    *,
    request: ChatRequest,
    request_id: str,
    request_started: float,
    release_id: str | None,
    attachment_primary_dispatcher: Any | None,
    attachment_full_text_primary: Any | None,
    attachment_analysis_draft: AttachmentAnalysisDraftV1 | None,
    attachment_draft_needed: Callable[[], None] | None,
    attachment_draft_review_consumer: Callable[[AttachmentDraftReviewV1], None] | None,
    query_envelope: QueryEnvelope | None,
    shared_packet: ContextPacket | None,
    route_plan_service: RoutePlanService | None,
    route_planning: RoutePlanningResult | None,
    goal_orchestration_runtime: GoalOrchestrationRuntime | None,
    goal_database_query_access_factory: GoalDatabaseQueryAccessFactory | None,
    lf_detail_execution: Any,
    lf_detail_receipt_consumer: Any,
    delivery_view_consumer: Callable[[AnswerViewModelV1 | AnswerViewModelV2], None] | None,
    delivery_view_attempted: Callable[[], None] | None,
    sink: ObservabilitySink,
    badcase_store: Any | None,
) -> AsyncIterator[BaseModel]:
    attachment_goal = _attachment_primary_goal(route_planning)
    targeted_attachment_request = attachment_goal == "knowledge.attachment_targeted_question"
    if (
        (attachment_primary_dispatcher is not None or attachment_full_text_primary is not None)
        and query_envelope is not None
        and shared_packet is not None
        and route_planning is not None
        and route_planning.status == "planned"
        and route_planning.plan is not None
        and route_planning.grant is not None
        and delivery_view_consumer is not None
    ):
        if (
            attachment_draft_needed is not None
            and attachment_analysis_draft is None
            and route_planning.attachment_shipment is None
        ):
            attachment_draft_needed()
            return
        progress_started = False
        observed_result = None
        try:
            if delivery_view_attempted is not None:
                delivery_view_attempted()
            mixed = route_planning.attachment_shipment
            attachment_envelope, attachment_packet = (
                mixed.attachment_input(query_envelope, shared_packet)
                if mixed
                else (query_envelope, shared_packet)
            )
            if mixed:
                # A draft for the entire original request cannot be evidence for the isolated child.
                attachment_analysis_draft = None
            if attachment_primary_dispatcher is not None:

                async def _run_attachment_profile(profile: Any):
                    return await profile.run(
                        query_envelope=attachment_envelope,
                        context_packet=attachment_packet,
                        route_plan=route_planning.plan,
                        grant=route_planning.grant,
                        session_id=request.session_id,
                        **(
                            {"analysis_draft": attachment_analysis_draft}
                            if attachment_analysis_draft is not None
                            else {}
                        ),
                        **(
                            {"attachment_draft_review_consumer": attachment_draft_review_consumer}
                            if attachment_analysis_draft is not None
                            and attachment_draft_review_consumer is not None
                            else {}
                        ),
                    )

                run_primary = partial(
                    attachment_primary_dispatcher.dispatch,
                    route_plan=route_planning.plan,
                    run_profile=_run_attachment_profile,
                )
            else:
                # Compatibility injection is intentionally restricted to
                # the frozen full-text Goal. A selected targeted Goal must
                # never be reinterpreted as the full-text primary.
                if (
                    _attachment_primary_goal(route_planning)
                    != "knowledge.attachment_full_text_analysis"
                ):
                    raise AttachmentPrimaryDispatcherError(
                        "ATTACHMENT_TARGETED_PRIMARY_NOT_CONFIGURED"
                    )
                run_primary = partial(
                    attachment_full_text_primary.run,
                    query_envelope=attachment_envelope,
                    context_packet=attachment_packet,
                    route_plan=route_planning.plan,
                    grant=route_planning.grant,
                    session_id=request.session_id,
                    **(
                        {"analysis_draft": attachment_analysis_draft}
                        if attachment_analysis_draft is not None
                        else {}
                    ),
                    **(
                        {"attachment_draft_review_consumer": attachment_draft_review_consumer}
                        if attachment_analysis_draft is not None
                        and attachment_draft_review_consumer is not None
                        else {}
                    ),
                )
            async with aclosing(
                _primary_progress_events(run_primary, request, request_id)
            ) as progress_events:
                async for update in progress_events:
                    if isinstance(update, ObservedResult):
                        observed_result = update if update.progress is not None else None
                        if update.error is not None:
                            raise update.error
                        primary = update.value
                    else:
                        progress_started = progress_started or isinstance(update, StartEvent)
                        yield update
            compatibility_text = str(getattr(primary, "compatibility_text", "")).strip()
            if not compatibility_text:
                raise AttachmentPrimaryDispatcherError(
                    "ATTACHMENT_PRIMARY_EMPTY_DELIVERY",
                    terminal_stage="delivery",
                    execution_invoked=True,
                    retrieval_invoked=True,
                )
            try:
                delivery_view_consumer(primary.view_model)
            except Exception as exc:
                raise AttachmentPrimaryDispatcherError(
                    exc.code
                    if isinstance(exc, AttachmentDeliveryAccessDenied)
                    else "ATTACHMENT_PRIMARY_DELIVERY_VIEW_CONSUMER_FAILED",
                    terminal_stage="delivery",
                    execution_invoked=True,
                    retrieval_invoked=True,
                ) from exc
            # This request-local primary owns Execution -> Evidence -> Analysis
            # -> Delivery.  The frozen chat wire contract only receives its
            # deterministic Delivery projection; it never receives raw chunks.
            if not progress_started:
                yield StartEvent(
                    request_id=request_id,
                    session_id=request.session_id,
                    timestamp=datetime.now(timezone.utc).isoformat(),
                )
            yield _packet_context_event(shared_packet)
            yield RouteEvent(
                route="doc",
                reason=(
                    "attachment_targeted_primary"
                    if _attachment_primary_goal(route_planning)
                    == "knowledge.attachment_targeted_question"
                    else "attachment_full_text_primary"
                ),
                flags=(
                    {"attachment_targeted_primary": True}
                    if _attachment_primary_goal(route_planning)
                    == "knowledge.attachment_targeted_question"
                    else {"attachment_full_text_primary": True}
                ),
            )
            yield RetrievalEvent(
                planner=(
                    "attachment_targeted_primary"
                    if _attachment_primary_goal(route_planning)
                    == "knowledge.attachment_targeted_question"
                    else "attachment_full_text_primary"
                ),
                table_fact_hits=0,
                vector_hits=0,
                rerank_hits=0,
            )
            if primary.view_model.status == "partial":
                yield WarningEvent(
                    code="attachment_analysis_partial",
                    message="附件分析仅完成部分内容，请查看结果中的限制说明。",
                )
            yield AnswerDeltaEvent(content=compatibility_text)
            mixed_complete = False
            if mixed:
                next_step, message = await anyio.to_thread.run_sync(
                    route_plan_service.finish_attachment_shipment,
                    query_envelope,
                    shared_packet,
                    route_planning,
                    primary.view_model,
                )
                mixed_citations = []
                if isinstance(next_step, MultiGoalRouteHandoffV1):
                    message = "物流明细未能核实，本次仅交付附件摘要。"
                    if goal_orchestration_runtime is not None:
                        try:
                            result = await goal_orchestration_runtime.execute_goal_handoff(
                                next_step, max_calls=1, max_elapsed_ms=MAX_EXECUTION_ELAPSED_MS
                            )
                            if result.batch and all(
                                r.status in {"ok", "empty"} for r in result.batch.results
                            ):
                                verified = await anyio.to_thread.run_sync(
                                    _project_business_handoff,
                                    next_step,
                                    result,
                                    goal_database_query_access_factory,
                                    lf_detail_execution,
                                    lf_detail_receipt_consumer,
                                )
                                status = build_goal_evidence_status_batch(
                                    next_step.route,
                                    result.compilation,
                                    result.batch,
                                    next_step.grant,
                                    assessed_at=datetime.now(timezone.utc),
                                )
                                composite = GoalCompositeDeliveryProjectionV1.build(
                                    route_plan=next_step.route,
                                    grant=next_step.grant,
                                    status=status,
                                    business=verified,
                                    projected_at=datetime.now(timezone.utc),
                                )
                                message = composite.text
                                mixed_complete = composite.outcome == "ready"
                                mixed_citations = [
                                    _project_primary_citation(c) for c in composite.citation_catalog
                                ]
                        except (ValueError, PermissionError, RuntimeError):
                            logger.info("mixed logistics unavailable request_id=%s", request_id)
                        finally:
                            goal_orchestration_runtime.release(request_id)
                elif isinstance(next_step, ClarificationRequest):
                    pending = next_step
                    yield RouteEvent(
                        route="clarify",
                        reason="mixed_shipment_order_required",
                        clarification=RouteClarificationEvent(
                            pending_route_state_id=pending.pending_route_state_ref,
                            resume_token=pending.resume_token,
                            attempt=pending.attempt,
                            max_attempts=pending.max_attempts,
                            expires_at=pending.expires_at,
                        ),
                    )
                yield (
                    RouteEvent(route="db", reason="mixed_shipment_result")
                    if isinstance(next_step, MultiGoalRouteHandoffV1)
                    else WarningEvent(
                        code="MIXED_TASK_ORDER_REQUIRED"
                        if next_step
                        else "MIXED_TASK_SHIPMENT_UNDELIVERED",
                        message=message,
                    )
                )
                yield AnswerDeltaEvent(content="\n\n" + message)
            # Temporary-attachment CitationItemV2 is intentionally carried
            # only by AnswerView.  The legacy CitationsEvent cannot represent
            # its source type without a contract change.
            yield CitationsEvent(items=mixed_citations if mixed else [])
            if observed_result is not None:
                yield TaskProgressEvent(
                    progress=observed_result.progress.finish_delivery(
                        "partial" if mixed and not mixed_complete else primary.view_model.status
                    )
                )
            yield DoneEvent(
                request_id=request_id,
                latency_ms=int((time.monotonic() - request_started) * 1000),
            )
            return
        except Exception as exc:
            if (
                observed_result is not None
                and observed_result.progress.snapshot.status == "running"
            ):
                yield TaskProgressEvent(progress=observed_result.progress.finish("failed"))
            failure_reason_codes = _safe_attachment_failure_reason_codes(exc)
            failure_projection = _safe_attachment_failure_projection(exc)
            reason = (
                failure_reason_codes[0] if failure_reason_codes else "ATTACHMENT_PRIMARY_FAILED"
            )
            logger.exception(
                "attachment primary failed",
                extra={
                    "request_id": request_id,
                    "failure_code": reason,
                    "failure_reason_codes": failure_reason_codes,
                },
            )
            async for event in _route_plan_terminal_events(
                request=request,
                request_id=request_id,
                started=request_started,
                disposition="reject",
                message=attachment_failure_message(failure_reason_codes),
                reason=str(reason),
                sink=sink,
                badcase_store=badcase_store,
                release_id=release_id,
                terminal_stage=failure_projection.terminal_stage,
                authorization_outcome=route_planning.grant.scope_outcome,
                execution_invoked=failure_projection.execution_invoked,
                retrieval_invoked=failure_projection.retrieval_invoked,
                workspace_trace_id=(
                    str(request.routing_trace_id) if request.routing_trace_id else None
                ),
                additional_reason_codes=(
                    *failure_reason_codes,
                    "ATTACHMENT_TARGETED_LEGACY_FALLBACK_BLOCKED"
                    if targeted_attachment_request
                    else "ATTACHMENT_FULL_TEXT_LEGACY_FALLBACK_BLOCKED",
                ),
            ):
                if not (progress_started and isinstance(event, StartEvent)):
                    yield event
            return
    async for event in _route_plan_terminal_events(
        request=request,
        request_id=request_id,
        started=request_started,
        disposition="reject",
        message="附件全文分析主链尚未完成运行配置，当前请求不会回退到旧的截断预览路径。",
        reason=(
            "ATTACHMENT_TARGETED_PRIMARY_NOT_CONFIGURED"
            if targeted_attachment_request
            else "ATTACHMENT_FULL_TEXT_PRIMARY_NOT_CONFIGURED"
        ),
        sink=sink,
        badcase_store=badcase_store,
        release_id=release_id,
        terminal_stage="execution",
        authorization_outcome=(
            route_planning.grant.scope_outcome
            if route_planning is not None and route_planning.grant is not None
            else "unavailable"
        ),
        workspace_trace_id=(str(request.routing_trace_id) if request.routing_trace_id else None),
        additional_reason_codes=(
            "ATTACHMENT_TARGETED_LEGACY_FALLBACK_BLOCKED"
            if targeted_attachment_request
            else "ATTACHMENT_FULL_TEXT_LEGACY_FALLBACK_BLOCKED",
        ),
    ):
        yield event
    return


async def _stream_governed_business_primary(
    *,
    governed_lf_request: bool,
    request: ChatRequest,
    request_id: str,
    request_started: float,
    release_id: str | None,
    execution_role: str | None,
    governed_analytics_chat_primary: Any | None,
    business_service: BusinessService | None,
    generator: Any | None,
    query_envelope: QueryEnvelope | None,
    shared_packet: ContextPacket | None,
    route_planning: RoutePlanningResult | None,
    delivery_view_consumer: Callable[[AnswerViewModelV1 | AnswerViewModelV2], None] | None,
    delivery_view_attempted: Callable[[], None] | None,
    replay_capture_service: ReplayCaptureService | None,
    replay_capture_context: ReplayCaptureContext | None,
    lineage: TraceLineageRecorder,
    sink: ObservabilitySink,
    badcase_store: Any | None,
) -> AsyncIterator[BaseModel]:
    if governed_lf_request:
        if (
            governed_analytics_chat_primary is not None
            and query_envelope is not None
            and shared_packet is not None
            and route_planning is not None
            and route_planning.status == "planned"
            and route_planning.plan is not None
            and route_planning.grant is not None
            and delivery_view_consumer is not None
        ):
            progress_started = False
            observed_result = None
            try:
                if delivery_view_attempted is not None:
                    delivery_view_attempted()
                run_primary = partial(
                    governed_analytics_chat_primary.run,
                    query_envelope=query_envelope,
                    context_packet=shared_packet,
                    route_plan=route_planning.plan,
                    grant=route_planning.grant,
                )
                if (
                    getattr(get_settings().flags, "sales_report_interaction_v1", False)
                    and route_planning.plan.delivery_intent.mode == "report"
                ):
                    progress_started = True
                    yield StartEvent(
                        request_id=request_id,
                        session_id=request.session_id,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                    )
                    yield RouteEvent(
                        route="db",
                        reason="governed_lf_analytics",
                        flags={"governed_analytics": True, "report_task": True},
                    )
                async with aclosing(
                    _primary_progress_events(
                        run_primary,
                        request,
                        request_id,
                        continue_on_disconnect=(
                            getattr(
                                getattr(route_planning.plan, "delivery_intent", None),
                                "mode",
                                None,
                            )
                            == "report"
                        ),
                        start_emitted=progress_started,
                    )
                ) as progress_events:
                    async for update in progress_events:
                        if isinstance(update, ObservedResult):
                            observed_result = update if update.progress is not None else None
                            if update.error is not None:
                                raise update.error
                            answer_view = update.value
                        else:
                            progress_started = progress_started or isinstance(update, StartEvent)
                            yield update
                if not progress_started:
                    yield StartEvent(
                        request_id=request_id,
                        session_id=request.session_id,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                    )
                yield _packet_context_event(shared_packet)
                yield RouteEvent(
                    route="db",
                    reason="governed_lf_analytics",
                    flags={"governed_analytics": True},
                )
                delivery_view_consumer(answer_view)
                # Stream only the narrative accepted by the same Delivery view.
                narrative = "\n\n".join(
                    block.body for block in answer_view.blocks if block.kind == "summary"
                )
                for chunk in _answer_delta_chunks(narrative) if narrative else ():
                    yield AnswerDeltaEvent(content=chunk)
                    await anyio.lowlevel.checkpoint()
                yield CitationsEvent(items=[])
                if observed_result is not None:
                    yield TaskProgressEvent(
                        progress=observed_result.progress.finish_delivery(answer_view.status)
                    )
                yield DoneEvent(
                    request_id=request_id,
                    latency_ms=int((time.monotonic() - request_started) * 1000),
                )
                return
            except Exception as exc:
                if (
                    observed_result is not None
                    and observed_result.progress.snapshot.status == "running"
                ):
                    yield TaskProgressEvent(progress=observed_result.progress.finish("failed"))
                logger.exception(
                    "governed LF analytics primary failed",
                    extra={"request_id": request_id},
                )
                from app.application.data_services.lf_runtime_closure import (
                    LfAnalyticsPeriodOutsideCoverageError,
                )

                reason = getattr(exc, "code", "GOVERNED_LF_ANALYTICS_PRIMARY_FAILED")
                if isinstance(exc, ValidationError):
                    reason = "GOVERNED_ANALYTICS_CONTRACT_INVALID"
                async for event in _route_plan_terminal_events(
                    request=request,
                    request_id=request_id,
                    started=request_started,
                    disposition="reject",
                    message=(
                        lf_period_coverage_message(exc.period_coverage)
                        if isinstance(exc, LfAnalyticsPeriodOutsideCoverageError)
                        else "当前销售数据不覆盖所选统计期间，本次未生成报表。请调整统计期间，或补齐该期间的数据后重试。"
                        if reason == "STANDARD_REPORT_PRIMARY_WINDOW_OUTSIDE_SOURCE_COVERAGE"
                        else "业务分析请求或数据未通过接口一致性校验，本次未生成结果。请联系管理员核对接口版本和授权绑定。"
                        if reason == "GOVERNED_ANALYTICS_CONTRACT_INVALID"
                        else LF_ANALYTICS_FAILURE_MESSAGES.get(
                            reason, "受治理销售物流分析暂时无法完成，且不会回退到旧数据源"
                        )
                        + "。"
                    ),
                    reason=str(reason),
                    sink=sink,
                    badcase_store=badcase_store,
                    release_id=release_id,
                    terminal_stage="execution",
                    authorization_outcome=route_planning.grant.scope_outcome,
                    workspace_trace_id=(
                        str(request.routing_trace_id) if request.routing_trace_id else None
                    ),
                    additional_reason_codes=("GOVERNED_SALES_LEGACY_FALLBACK_BLOCKED",),
                ):
                    if not (progress_started and isinstance(event, StartEvent)):
                        yield event
                return
        async for event in _route_plan_terminal_events(
            request=request,
            request_id=request_id,
            started=request_started,
            disposition="reject",
            message=("受治理销售分析主链尚未完成运行配置，当前请求不会回退到旧数据画像。"),
            reason="GOVERNED_SALES_PRIMARY_NOT_CONFIGURED",
            sink=sink,
            badcase_store=badcase_store,
            release_id=release_id,
            terminal_stage="execution",
            authorization_outcome=(
                route_planning.grant.scope_outcome
                if route_planning is not None and route_planning.grant is not None
                else "unavailable"
            ),
            workspace_trace_id=(
                str(request.routing_trace_id) if request.routing_trace_id else None
            ),
            additional_reason_codes=("GOVERNED_SALES_LEGACY_FALLBACK_BLOCKED",),
        ):
            yield event
        return
    service = business_service or BusinessService(generator=generator)
    try:
        replay = await _capture_replay_snapshot(
            replay_capture_service,
            replay_capture_context,
            request_id=request_id,
            route_ref="business",
            effective_query=(
                shared_packet.effective_query if shared_packet is not None else request.message
            ),
            selected_history=(shared_packet.selected_turns if shared_packet is not None else []),
            context_packet=shared_packet,
            release_id=release_id,
            query_envelope=query_envelope,
        )
        _record_replay_lineage(lineage, replay)
        business_stream_kwargs = {
            "role": execution_role or "system",
            "context_packet": shared_packet,
            "request_id": request_id,
        }
        stream = service.stream(request, **business_stream_kwargs)
        async for event in stream:
            yield event
        _record_lineage(
            lineage,
            "legacy.execution.adapted",
            LineageProjection(
                schema="legacy_execution",
                ref="execution:business",
                reason="LEGACY_ADAPTED",
            ),
        )
    except Exception:
        _record_lineage(
            lineage,
            "legacy.execution.adapted",
            LineageProjection(
                schema="legacy_execution",
                ref="execution:business",
                reason="STAGE_FAILED",
                status="error",
            ),
        )
        raise
    return


async def _stream_standard_chat_pipeline(
    *,
    request: ChatRequest,
    request_id: str,
    release_id: str | None,
    shared_started: float | None,
    shared_memory_span: tuple[datetime, float] | None,
    shared_packet: ContextPacket | None,
    memory_comparison: MemoryPacketComparison | None,
    query_envelope: QueryEnvelope | None,
    route_plan_service: RoutePlanService | None,
    route_planning: RoutePlanningResult | None,
    resource_routing_decision: ResourceRoutingDecision | None,
    execution_intent: LegacyExecutionIntent | GoalExecutionResolution | None,
    execution_target: str | None,
    execution_role: str | None,
    emit_retrieval_progress: bool | None,
    answer_service: AnswerService | None,
    db_service: DbService | None,
    generator: Any | None,
    question_decomposer: QuestionDecomposer | None,
    query_rewriter: QueryRewriter | None,
    query_agent: ConversationQueryAgent | None,
    document_rag_primary_runtime: DocumentRagPrimaryRuntime | None,
    web_search_primary: Any | None,
    governed_record_lookup_primary: Any | None,
    governed_knowledge_record_primary: Any | None,
    governed_database_required: bool,
    delivery_view_consumer: Callable[[AnswerViewModelV1 | AnswerViewModelV2], None] | None,
    delivery_view_attempted: Callable[[], None] | None,
    recall_source_authorizer: Callable[[str, set[str | None]], bool] | None,
    replay_capture_service: ReplayCaptureService | None,
    replay_capture_context: ReplayCaptureContext | None,
    evidence_store: Any | None,
    badcase_store: Any | None,
    lineage: TraceLineageRecorder,
    sink: ObservabilitySink,
) -> AsyncIterator[BaseModel]:
    started = shared_started or time.monotonic()
    query_log = _QueryLogState(
        kb_id=request.kb_id,
        release_id=release_id,
        workspace_trace_id=(str(request.routing_trace_id) if request.routing_trace_id else None),
        authorization_outcome=(
            route_planning.grant.scope_outcome
            if route_planning is not None and route_planning.grant is not None
            else "unavailable"
        ),
    )
    use_budget_assembly = _context_budget_assembly_enabled()
    observe_budget_assembly = use_budget_assembly
    show_retrieval_progress = (
        request.stream if emit_retrieval_progress is None else emit_retrieval_progress
    )
    yield StartEvent(
        request_id=request_id,
        session_id=request.session_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    try:
        memory_started, memory_start_ts = shared_memory_span or _start_span()
        memory_config = _working_memory_config()
        if shared_packet is not None:
            rag_context = RagConversationContextAdapter().adapt(shared_packet)
            history = rag_context.recent_window
            plan = rag_context.query_plan
            resolved_edit = plan.rule_hit == EXPLICIT_CONDITION_EDIT
            selection = WorkingMemorySelection(
                selected_turns=[] if resolved_edit else list(rag_context.selected_turns),
                total_turns=shared_packet.total_turns,
                selected_count=0 if resolved_edit else shared_packet.selected_count,
                selection_mode=shared_packet.selection_mode,
                relevance_reason=shared_packet.relevance_reason,
                memory_summary="",
                memory_tokens=0 if resolved_edit else shared_packet.memory_tokens,
            )
        else:
            history = select_memory_window(
                request.history,
                max_rounds=_memory_rounds(memory_config),
            )
            selection = select_working_memory(
                request.message,
                history,
                config=memory_config,
            )

        memory_assembly_plan = None
        if observe_budget_assembly:
            try:
                bounded_selection, memory_assembly_plan = enforce_working_memory_budget(
                    selection,
                    max_memory_tokens=_memory_token_budget(memory_config),
                )
            except Exception:
                raise
            else:
                if use_budget_assembly:
                    selection = bounded_selection
        memory = selection.selected_turns
        memory_total_turns = selection.total_turns
        memory_selected_turns = selection.selected_count
        memory_selection_mode = selection.selection_mode
        memory_tokens = selection.memory_tokens
        memory_relevance_reason = selection.relevance_reason

        query_log.working_memory_total_turns = memory_total_turns
        query_log.working_memory_selected_turns = memory_selected_turns
        query_log.working_memory_selection_mode = memory_selection_mode
        query_log.working_memory_tokens = memory_tokens
        if memory_assembly_plan is not None:
            query_log.context_memory_allocated_tokens = memory_assembly_plan.budget_tokens
            query_log.context_memory_used_tokens = (
                memory_assembly_plan.selected_tokens
                if use_budget_assembly
                else selection.memory_tokens
            )
            query_log.context_memory_dropped_blocks = memory_assembly_plan.dropped_count
            query_log.context_memory_drop_reason_codes = list(memory_assembly_plan.reason_codes)
        memory_attributes: dict[str, Any] = {
            "total_turns": memory_total_turns,
            "selected_turns": memory_selected_turns,
            "selection_mode": memory_selection_mode,
            "memory_tokens": memory_tokens,
            "relevance_reason": memory_relevance_reason,
        }
        if memory_assembly_plan is not None:
            memory_attributes.update(
                {
                    "context_assembly_schema": memory_assembly_plan.schema_version,
                    "context_assembly_budget_tokens": memory_assembly_plan.budget_tokens,
                    "context_assembly_selected_blocks": memory_assembly_plan.selected_count,
                    "context_assembly_dropped_blocks": memory_assembly_plan.dropped_count,
                    "context_assembly_overflow": memory_assembly_plan.overflow,
                    "context_assembly_reason_codes": ",".join(memory_assembly_plan.reason_codes),
                    "context_assembly_applied": use_budget_assembly,
                }
            )
        if memory_comparison is not None:
            memory_attributes.update(
                {
                    "server_memory_status": memory_comparison.status,
                    "server_memory_reason_codes": ",".join(memory_comparison.reason_codes),
                    "client_memory_hash": memory_comparison.client.selected_hash,
                    "server_memory_hash": memory_comparison.server.selected_hash,
                    "client_memory_turns": memory_comparison.client.selected_turn_count,
                    "server_memory_turns": memory_comparison.server.selected_turn_count,
                }
            )
        _finish_span(
            sink,
            request_id=request_id,
            name="chat.memory",
            start_ts=memory_start_ts,
            started=memory_started,
            attributes=memory_attributes,
            release_id=release_id,
        )

        context_started, context_start_ts = _start_span()
        if shared_packet is None:
            agent = query_agent or ConversationQueryAgent(query_rewriter, resolver=resolve_context)
            plan = await anyio.to_thread.run_sync(
                agent.plan, request.message, request.history, history, memory
            )
            _record_lineage(
                lineage,
                "understanding.candidate.created",
                LineageProjection(
                    schema="understanding_candidate",
                    ref=f"action:{plan.action}",
                    reason="UNDERSTANDING_RESOLVED",
                ),
            )
        selected_turn_indices = _selected_turn_indices(request.history, memory)
        planned_indices = next(
            (
                tag.removeprefix("selected_turn_indices=")
                for tag in plan.reason_tags
                if tag.startswith("selected_turn_indices=")
            ),
            selected_turn_indices,
        )
        if plan.action == "memory_read":
            resolution = ContextResolution(
                dialogue_act="follow_up",
                standalone_query=request.message.strip(),
                must_retrieve=False,
                must_cite=False,
                inherited_context={"history_recall": True},
            )
            history_executor = ConversationHistoryExecutor()
            recalled_indices = history_executor.selected_turn_indices(
                plan=plan,
                full_history=request.history,
                current_query=request.message,
            )
            planned_indices = ",".join(map(str, recalled_indices))
            query_log.standalone_query = resolution.standalone_query
            _finish_span(
                sink,
                request_id=request_id,
                name="chat.context",
                start_ts=context_start_ts,
                started=context_started,
                attributes={
                    "turn_kind": plan.relation_type,
                    "query_action": plan.action,
                    "history_scope": plan.history_scope,
                    "rule_hit": plan.rule_hit or "",
                    "llm_called": False,
                    "llm_confidence": f"{plan.confidence:.3f}",
                    "history_turn_count": len(request.history),
                    "recent_memory_turn_count": len(history),
                    "selected_turn_indices": planned_indices,
                    "reason_tags": ",".join(plan.reason_tags),
                },
                release_id=release_id,
            )
            yield _to_context_event(resolution)
            flags = {
                "reason_codes": ["CHAT_HISTORY_RECALL"],
                "execution_mode": "conversation_history",
                "retrieval_skipped": True,
                "router_required": False,
            }
            if request.kb_id:
                flags["kb_id"] = request.kb_id
            route_started, route_start_ts = _start_span()
            _record_lineage(
                lineage,
                "route.plan.created",
                LineageProjection(
                    schema="route_plan",
                    ref="route:chat",
                    count=1,
                    reason="ROUTE_PLANNED",
                ),
            )
            _finish_span(
                sink,
                request_id=request_id,
                name="chat.route",
                start_ts=route_start_ts,
                started=route_started,
                attributes={
                    "route": "chat",
                    "execution_mode": "conversation_history",
                    "retrieval_skipped": True,
                    "router_required": False,
                },
                release_id=release_id,
            )
            yield RouteEvent(route="chat", reason="CHAT_HISTORY_RECALL", flags=flags)
            query_log.route = "chat"
            query_log.reason_codes = ["CHAT_HISTORY_RECALL"]
            replay = await _capture_replay_snapshot(
                replay_capture_service,
                replay_capture_context,
                request_id=request_id,
                route_ref="chat",
                effective_query=resolution.standalone_query,
                selected_history=memory,
                context_packet=shared_packet,
                release_id=release_id,
                query_envelope=query_envelope,
            )
            _record_replay_lineage(lineage, replay)
            event = RetrievalEvent(
                planner="p1_stub", table_fact_hits=0, vector_hits=0, rerank_hits=0
            )
            query_log.observe(event)
            yield event
            answer_started, answer_start_ts = _start_span()
            reply = history_executor.execute(
                plan=plan,
                full_history=request.history,
                current_query=request.message,
            )
            # Reuse the selected message's citations so persisted quotations retain its access boundary.
            recalled_citations = [
                item
                for index in recalled_indices
                for item in request.history[index]._knowledge_citations
            ]
            try:
                citation_event = CitationsEvent(items=recalled_citations)
                if recall_source_authorizer is not None:
                    document_ids = {item.file_id for item in citation_event.items}
                    if not recall_source_authorizer(request_id, document_ids):
                        reply = "历史回答的知识库来源当前不可访问。"
                        citation_event = CitationsEvent(items=[])
            except ValidationError:
                reply = "历史回答的知识库来源无法验证。"
                citation_event = CitationsEvent(items=[])
            event = AnswerDeltaEvent(content=reply)
            query_log.observe(event)
            yield event
            yield citation_event
            _finish_span(
                sink,
                request_id=request_id,
                name="chat.answer",
                start_ts=answer_start_ts,
                started=answer_started,
                attributes={"chunks": 1, "refused": False},
                release_id=release_id,
            )
            done_event = DoneEvent(
                request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000)
            )
            yield done_event
            _save_evidence_after_done(
                evidence_store,
                request_id=request_id,
                release_id=release_id,
                kb_id=request.kb_id,
                standalone_query=resolution.standalone_query,
                query_log=query_log,
            )
            _record_query_after_done(sink, query_log.to_record(request_id, done_event.latency_ms))
            _record_lineage(
                lineage,
                "legacy.execution.adapted",
                LineageProjection(
                    schema="legacy_execution",
                    ref="execution:chat",
                    reason="LEGACY_ADAPTED",
                ),
            )
            return

        if plan.action == "clarify":
            resolution = ContextResolution(
                dialogue_act=_dialogue_act_for_plan(plan, inherited=False),
                standalone_query=plan.raw_query,
                must_retrieve=False,
                must_cite=False,
            )
            query_log.standalone_query = resolution.standalone_query
            _finish_span(
                sink,
                request_id=request_id,
                name="chat.context",
                start_ts=context_start_ts,
                started=context_started,
                attributes={
                    "turn_kind": plan.relation_type,
                    "query_action": plan.action,
                    "history_scope": plan.history_scope,
                    "rule_hit": plan.rule_hit or "",
                    "llm_called": "llm_called" in plan.reason_tags,
                    "llm_confidence": f"{plan.confidence:.3f}",
                    "history_turn_count": len(request.history),
                    "recent_memory_turn_count": len(history),
                    "selected_turn_indices": planned_indices,
                    "reason_tags": ",".join(plan.reason_tags),
                },
                release_id=release_id,
            )
            yield _to_context_event(resolution)
            flags = {
                "reason_codes": ["CLARIFY_QUERY_PLAN"],
                "execution_mode": "clarification",
                "retrieval_skipped": True,
                "router_required": False,
            }
            if request.kb_id:
                flags["kb_id"] = request.kb_id
            route_started, route_start_ts = _start_span()
            _record_lineage(
                lineage,
                "route.plan.created",
                LineageProjection(
                    schema="route_plan",
                    ref="route:clarify",
                    count=1,
                    reason="ROUTE_PLANNED",
                ),
            )
            _finish_span(
                sink,
                request_id=request_id,
                name="chat.route",
                start_ts=route_start_ts,
                started=route_started,
                attributes={
                    "route": "clarify",
                    "execution_mode": "clarification",
                    "retrieval_skipped": True,
                    "router_required": False,
                },
                release_id=release_id,
            )
            yield RouteEvent(route="clarify", reason="CLARIFY_QUERY_PLAN", flags=flags)
            query_log.route = "clarify"
            query_log.reason_codes = ["CLARIFY_QUERY_PLAN"]
            query_log.refused = True
            replay = await _capture_replay_snapshot(
                replay_capture_service,
                replay_capture_context,
                request_id=request_id,
                route_ref="clarify",
                effective_query=resolution.standalone_query,
                selected_history=memory,
                context_packet=shared_packet,
                release_id=release_id,
                query_envelope=query_envelope,
            )
            _record_replay_lineage(lineage, replay)
            answer_started, answer_start_ts = _start_span()
            event = AnswerDeltaEvent(content="需要更多信息才能回答，请补充你想追问的对象。")
            query_log.observe(event)
            yield event
            _finish_span(
                sink,
                request_id=request_id,
                name="chat.answer",
                start_ts=answer_start_ts,
                started=answer_started,
                attributes={"chunks": 1, "refused": True},
                release_id=release_id,
            )
            done_event = DoneEvent(
                request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000)
            )
            yield done_event
            _record_query_after_done(sink, query_log.to_record(request_id, done_event.latency_ms))
            _record_lineage(
                lineage,
                "legacy.execution.adapted",
                LineageProjection(
                    schema="legacy_execution",
                    ref="execution:clarify",
                    reason="LEGACY_ADAPTED",
                ),
            )
            return

        router_query = plan.effective_query or plan.raw_query
        inherited = plan.action == "rewrite"
        base_resolution = ContextResolution(
            dialogue_act="new_question",
            standalone_query=router_query,
            must_retrieve="no_retrieval" not in plan.reason_tags,
            must_cite="no_retrieval" not in plan.reason_tags,
        )
        resolution = ContextResolution(
            dialogue_act=_dialogue_act_for_plan(plan, inherited=inherited),
            standalone_query=router_query,
            entities=base_resolution.entities,
            must_retrieve=base_resolution.must_retrieve if not inherited else True,
            must_cite=base_resolution.must_cite if not inherited else True,
            inherited_context={"query_plan": plan.relation_type} if inherited else None,
        )
        query_log.standalone_query = resolution.standalone_query
        _finish_span(
            sink,
            request_id=request_id,
            name="chat.context",
            start_ts=context_start_ts,
            started=context_started,
            attributes={
                "history_turns": len(history),
                "history_turns_raw": len(request.history),
                "has_kb": bool(request.kb_id),
                "dialogue_act": resolution.dialogue_act,
                "rewrite": (
                    "llm"
                    if plan.action == "rewrite" and "llm_called" in plan.reason_tags
                    else "rules"
                    if plan.action == "rewrite"
                    else "none"
                ),
                "turn_kind": plan.relation_type,
                "query_action": plan.action,
                "conversation_action": plan.conversation_action,
                "history_scope": plan.history_scope,
                "rule_hit": plan.rule_hit or "",
                "llm_called": "llm_called" in plan.reason_tags or plan.rule_hit is None,
                "llm_confidence": f"{plan.confidence:.3f}",
                "history_turn_count": len(request.history),
                "recent_memory_turn_count": len(history),
                "selected_turn_indices": planned_indices,
                "reason_tags": ",".join(plan.reason_tags),
            },
            release_id=release_id,
        )
        yield _to_context_event(resolution)

        span_started, span_start_ts = _start_span()
        slots = extract_slots(router_query)
        _record_lineage(
            lineage,
            "slots.resolved",
            LineageProjection(
                schema="resolved_slots",
                count=len(slots.filters),
                reason="SLOTS_RESOLVED",
            ),
        )
        query_log.query_type = slots.query_type
        query_class = classify_query(router_query, slots=slots)
        query_log.semantic_query_type = query_class.query_type
        decision = (
            RouteDecision(
                route=(
                    "chat"
                    if isinstance(execution_intent, GoalExecutionResolution)
                    and execution_intent.target == "web_search"
                    else execution_intent.route
                ),
                reason_codes=list(execution_intent.reason_codes),
            )
            if execution_intent is not None
            else decide_route(
                router_query,
                kb_id=request.kb_id,
                slots=slots,
                dialogue_act=resolution.dialogue_act,
                must_retrieve=resolution.must_retrieve,
            )
        )
        answer_target = execution_target or TARGET_BY_LEGACY_ROUTE.get(
            decision.route,
            decision.route,
        )
        direct_answer_no_tools = (
            execution_intent is not None
            and "DIRECT_ANSWER_NO_TOOLS" in execution_intent.reason_codes
        )
        if route_plan_service is None:
            _record_lineage(
                lineage,
                "route.plan.created",
                LineageProjection(
                    schema="route_plan",
                    ref=f"route:{decision.route}",
                    count=len(decision.reason_codes),
                    reason="ROUTE_PLANNED",
                ),
            )
        _finish_span(
            sink,
            request_id=request_id,
            name="chat.route",
            start_ts=span_start_ts,
            started=span_started,
            attributes={
                "route": decision.route,
                "reason_count": len(decision.reason_codes),
                "has_valid_db_slot": slots.has_valid_slot,
                "execution_mode": plan.execution_mode,
                "retrieval_skipped": direct_answer_no_tools,
                "router_required": plan.router_required,
            },
            release_id=release_id,
        )
        projected_route = "chat" if answer_target == "web_search" else decision.route
        yield RouteEvent(
            route=projected_route,
            reason=";".join(decision.reason_codes),
            flags={
                **_route_flags(decision, request),
                "execution_mode": plan.execution_mode,
                "retrieval_skipped": direct_answer_no_tools,
                "router_required": plan.router_required,
                **({"execution_target": "web_search"} if answer_target == "web_search" else {}),
            },
        )
        query_log.route = projected_route
        query_log.execution_invoked = answer_target == "web_search" or decision.route in {
            "doc",
            "db",
            "hybrid",
        }
        query_log.retrieval_invoked = query_log.execution_invoked
        query_log.reason_codes = list(decision.reason_codes)
        replay = await _capture_replay_snapshot(
            replay_capture_service,
            replay_capture_context,
            request_id=request_id,
            route_ref=decision.route,
            effective_query=resolution.standalone_query,
            selected_history=memory,
            context_packet=shared_packet,
            release_id=release_id,
            query_envelope=query_envelope,
        )
        _record_replay_lineage(lineage, replay)
        pinned_knowledge_base_request = bool(
            resource_routing_decision is not None
            and resource_routing_decision.knowledge_base_snapshot_ref is not None
        )
        if pinned_knowledge_base_request and answer_target not in {"document", "knowledge_record"}:
            raise DocumentRagPrimaryError("DOCUMENT_RAG_PRIMARY_ROUTE_NOT_GOVERNED")
        answer_started, answer_start_ts = _start_span()

        def run_document_primary(
            evidence: EvidencePack,
            duration_ms: int,
        ) -> DocumentRagPrimaryResult:
            if document_rag_primary_runtime is None:
                raise DocumentRagPrimaryError("DOCUMENT_RAG_PRIMARY_RUNTIME_MISSING")
            if query_envelope is None or shared_packet is None:
                raise DocumentRagPrimaryError("DOCUMENT_RAG_PRIMARY_CONTEXT_MISSING")
            if (
                route_planning is None
                or route_planning.status != "planned"
                or route_planning.plan is None
                or route_planning.grant is None
            ):
                raise DocumentRagPrimaryError("DOCUMENT_RAG_PRIMARY_ROUTE_PLAN_MISSING")
            if delivery_view_attempted is not None:
                delivery_view_attempted()
            primary = document_rag_primary_runtime.run(
                capture_capability_result(
                    "knowledge_search",
                    evidence,
                    duration_ms=duration_ms,
                ),
                envelope=query_envelope,
                route_plan=route_planning.plan,
                grant=route_planning.grant,
                context_packet=shared_packet,
                analysis_directive=route_planning.analysis_directive,
                analysis_directive_decision=route_planning.analysis_directive_decision,
                knowledge_base_source_bindings=(
                    resource_routing_decision.selected_source_bindings
                    if resource_routing_decision is not None
                    else ()
                ),
                auth_session_id=query_envelope.actor_context.auth_session_id,
                identity_version=query_envelope.actor_context.identity_version,
            )
            return primary

        if answer_target == "web_search":
            if (
                web_search_primary is None
                or not isinstance(query_envelope, QueryEnvelopeV3)
                or query_envelope.network_context is None
                or shared_packet is None
                or route_planning is None
                or route_planning.status != "planned"
                or route_planning.plan is None
                or route_planning.grant is None
            ):
                raise WebSearchPrimaryError("WEB_SEARCH_PRIMARY_RUNTIME_MISSING")
            if delivery_view_attempted is not None:
                delivery_view_attempted()
            primary = await web_search_primary.run(
                query_envelope=query_envelope,
                context_packet=shared_packet,
                route_plan=route_planning.plan,
                grant=route_planning.grant,
                analysis_directive=route_planning.analysis_directive,
                analysis_directive_decision=route_planning.analysis_directive_decision,
            )
            if delivery_view_consumer is not None:
                delivery_view_consumer(primary.view_model)
            for event in (
                AnswerDeltaEvent(content=primary.compatibility_text),
                CitationsEvent(
                    items=[_project_primary_citation(item) for item in primary.citations]
                ),
            ):
                query_log.observe(event)
                yield event
        elif answer_target == "clarify":
            query_log.refused = True
            yield AnswerDeltaEvent(content="需要更多信息才能回答，请补充你想追问的对象。")
        elif answer_target == "document":
            if show_retrieval_progress and not pinned_knowledge_base_request:
                yield AnswerDeltaEvent(content=RETRIEVAL_PROGRESS_TEXT)
            sub_queries = await _decompose_if_multi(
                question_decomposer, resolution.standalone_query
            )
            document_events = _run_doc_answer(
                resolution,
                request,
                answer_service=answer_service,
                sub_queries=sub_queries,
                query_log=query_log,
                query_class=query_class,
                query_type=query_class.query_type,
                generator=generator,
                span_sink=sink,
                request_id=request_id,
                release_id=release_id,
                period_start=(
                    execution_intent.period_start if execution_intent is not None else None
                ),
                period_end=(execution_intent.period_end if execution_intent is not None else None),
                capability_result_observer=None,
                context_assembly_enabled=use_budget_assembly,
                observe_context_assembly=observe_budget_assembly,
                document_primary_consumer=run_document_primary,
                delivery_view_consumer=delivery_view_consumer,
            )
            async with aclosing(document_events):
                async for event in document_events:
                    query_log.observe(event)
                    yield event
        elif answer_target == "record_lookup":
            if governed_record_lookup_primary is not None or governed_database_required:
                if (
                    governed_record_lookup_primary is None
                    or query_envelope is None
                    or shared_packet is None
                    or route_planning is None
                    or route_planning.status != "planned"
                    or route_planning.plan is None
                    or route_planning.grant is None
                ):
                    raise GovernedRecordLookupPrimaryError("GOVERNED_RECORD_LOOKUP_RUNTIME_MISSING")
                if delivery_view_attempted is not None:
                    delivery_view_attempted()
                primary = await governed_record_lookup_primary.run(
                    envelope=query_envelope,
                    route_plan=route_planning.plan,
                    grant=route_planning.grant,
                    context_packet=shared_packet,
                    analysis_directive=route_planning.analysis_directive,
                    analysis_directive_decision=route_planning.analysis_directive_decision,
                )
                if delivery_view_consumer is not None:
                    delivery_view_consumer(primary.view_model)
                for event in (
                    AnswerDeltaEvent(content=primary.compatibility_text),
                    CitationsEvent(
                        items=[_project_primary_citation(item) for item in primary.citations]
                    ),
                ):
                    query_log.observe(event)
                    yield event
            else:
                async for event in _run_db_answer(
                    resolution.standalone_query,
                    db_service=db_service,
                    request_id=request_id,
                    query_log=query_log,
                    role=execution_role,
                    span_sink=sink,
                    release_id=release_id,
                    capability_result_observer=None,
                ):
                    query_log.observe(event)
                    yield event
        elif answer_target == "knowledge_record":
            query_log.execution_invoked = False
            query_log.retrieval_invoked = False
            query_log.terminal_stage = "execution"
            if (
                governed_knowledge_record_primary is None
                or query_envelope is None
                or shared_packet is None
                or route_planning is None
                or route_planning.status != "planned"
                or route_planning.plan is None
                or route_planning.grant is None
                or resource_routing_decision is None
            ):
                raise GovernedRecordLookupPrimaryError(
                    "GOVERNED_COMPOSITE_RUNTIME_MISSING",
                    execution_invoked=False,
                )
            try:
                knowledge_scope = resource_routing_decision.to_knowledge_scope(
                    grant=route_planning.grant,
                    envelope=query_envelope,
                )
            except AuthorizedResourceRoutingError as exc:
                raise GovernedRecordLookupPrimaryError(
                    exc.code,
                    terminal_stage="authorization",
                    execution_invoked=False,
                ) from exc
            if delivery_view_attempted is not None:
                delivery_view_attempted()
            query_log.execution_invoked = True
            query_log.retrieval_invoked = True
            primary = await governed_knowledge_record_primary.run(
                envelope=query_envelope,
                route_plan=route_planning.plan,
                grant=route_planning.grant,
                context_packet=shared_packet,
                analysis_directive=route_planning.analysis_directive,
                analysis_directive_decision=route_planning.analysis_directive_decision,
                knowledge_scope=knowledge_scope,
            )
            query_log.terminal_stage = "delivery"
            if delivery_view_consumer is not None:
                try:
                    delivery_view_consumer(primary.view_model)
                except Exception as exc:
                    raise GovernedRecordLookupPrimaryError(
                        "GOVERNED_COMPOSITE_DELIVERY_FAILED",
                        terminal_stage="delivery",
                    ) from exc
            for event in (
                AnswerDeltaEvent(content=primary.compatibility_text),
                CitationsEvent(
                    items=[_project_primary_citation(item) for item in primary.citations]
                ),
            ):
                query_log.observe(event)
                yield event
        elif answer_target == "legacy_hybrid":
            if governed_database_required:
                raise GovernedRecordLookupPrimaryError(
                    "GOVERNED_RECORD_LOOKUP_COMPOSITE_UNAVAILABLE"
                )
            if show_retrieval_progress and not pinned_knowledge_base_request:
                yield AnswerDeltaEvent(content=RETRIEVAL_PROGRESS_TEXT)
            async with aclosing(
                _run_hybrid_answer(
                    resolution,
                    request,
                    answer_service=answer_service,
                    db_service=db_service,
                    request_id=request_id,
                    query_log=query_log,
                    query_class=query_class,
                    query_type=query_class.query_type,
                    generator=generator,
                    role=execution_role,
                    span_sink=sink,
                    release_id=release_id,
                    period_start=(
                        execution_intent.period_start if execution_intent is not None else None
                    ),
                    period_end=(
                        execution_intent.period_end if execution_intent is not None else None
                    ),
                    capability_result_observer=None,
                    context_assembly_enabled=use_budget_assembly,
                    observe_context_assembly=observe_budget_assembly,
                )
            ) as hybrid_events:
                async for event in hybrid_events:
                    query_log.observe(event)
                    yield event
        else:
            event = RetrievalEvent(
                planner="direct_answer_no_tools" if direct_answer_no_tools else "p1_stub",
                table_fact_hits=0,
                vector_hits=0,
                rerank_hits=0,
            )
            query_log.observe(event)
            yield event
            reply_started, reply_started_at = _start_span()
            fixed_reply = _current_time_direct_reply(
                query=request.message,
                query_envelope=query_envelope,
            )
            reply_reason = "DETERMINISTIC_CLOCK_REPLY"
            if (
                fixed_reply is None
                and direct_answer_no_tools
                and not request.attachment_refs
                and request.clarification_resume is None
            ):
                fixed_reply = render_assistant_introduction(request.message)
                reply_reason = "ASSISTANT_INTRODUCTION"
            if fixed_reply is not None:
                from app.domain.observability.sink import record_operation_stage
                from app.domain.observability.operation_result_projection import stage_result

                record_operation_stage(
                    stage_result("analysis", "ready", authority="legacy").model_copy(
                        update={"reason_codes": (reply_reason,)}
                    ),
                    started_at=datetime.fromisoformat(reply_started_at),
                    duration_ms=max(0, int((time.monotonic() - reply_started) * 1000)),
                )
                event = AnswerDeltaEvent(content=fixed_reply)
                query_log.observe(event)
                yield event
            else:
                async with aclosing(
                    _generate_reply(
                        resolution,
                        raw_query=request.message,
                        generator=generator,
                        history=memory,
                        query_envelope=query_envelope,
                    )
                ) as reply:
                    async for chunk in reply:
                        event = AnswerDeltaEvent(content=chunk)
                        query_log.observe(event)
                        yield event
            yield CitationsEvent(items=[])
        _finish_span(
            sink,
            request_id=request_id,
            name="chat.answer",
            start_ts=answer_start_ts,
            started=answer_started,
            attributes={
                "chunks": len(query_log.answer_parts),
                "refused": query_log.refused,
                "max_output_tokens": query_log.max_output_tokens,
                "prompt_tokens": query_log.prompt_tokens,
                "completion_tokens": query_log.completion_tokens,
                "reasoning_tokens": query_log.reasoning_tokens,
                "finish_reason": query_log.finish_reason,
                "answer_strategy": query_log.answer_strategy,
                **(
                    {
                        "map_groups": query_log.map_groups,
                        "map_partials": query_log.map_partials,
                    }
                    if query_log.answer_strategy.startswith("map_reduce")
                    else {}
                ),
            },
            release_id=release_id,
        )
        if not (
            (answer_target == "document" and document_rag_primary_runtime is not None)
            or (answer_target == "record_lookup" and governed_record_lookup_primary is not None)
            or answer_target == "knowledge_record"
            or answer_target == "web_search"
        ):
            _record_lineage(
                lineage,
                "legacy.execution.adapted",
                LineageProjection(
                    schema="legacy_execution",
                    ref=f"execution:{decision.route}",
                    reason="LEGACY_ADAPTED",
                ),
            )
    except WebSearchPrimaryError as exc:
        query_log.refused = True
        query_log.disposition = "reject"
        query_log.terminal_stage = exc.terminal_stage
        query_log.execution_invoked = exc.execution_invoked
        query_log.retrieval_invoked = exc.execution_invoked
        query_log.reason_codes = list(dict.fromkeys((*query_log.reason_codes, *exc.reason_codes)))
        yield ErrorEvent(
            code=exc.code.lower(),
            message=(
                "当前检索结果不足以确认，未找到可核对的可靠官方证据。"
                if exc.code == "WEB_SEARCH_ANSWER_UNCONFIRMED"
                else "联网回答服务暂时不可用，本次回答尚未完成，请稍后重试。"
                if exc.code == "WEB_SEARCH_ANSWER_PROVIDER_UNAVAILABLE"
                else "联网搜索未能通过当前请求的治理校验，请稍后重试或检查联网配置。"
            ),
        )
    except GovernedRecordLookupPrimaryError as exc:
        query_log.refused = True
        query_log.reason_codes = list(dict.fromkeys((*query_log.reason_codes, *exc.reason_codes)))
        if answer_target == "knowledge_record":
            query_log.disposition = "reject"
            query_log.terminal_stage = exc.terminal_stage
            query_log.execution_invoked = exc.execution_invoked
            query_log.retrieval_invoked = exc.execution_invoked
        yield ErrorEvent(
            code=exc.code.lower(),
            message=(
                "当前授权范围内未查询到匹配记录。"
                if exc.code == "GOVERNED_RECORD_LOOKUP_EMPTY"
                else "订单与规则的组合查询未能完整完成，请稍后重试或联系管理员查看请求诊断。"
                if answer_target == "knowledge_record"
                else "本次记录查询未能通过权限或数据校验，请稍后重试或联系管理员查看请求诊断。"
            ),
        )
    except DocumentRagPrimaryError as exc:
        query_log.refused = True
        query_log.reason_codes = list(dict.fromkeys((*query_log.reason_codes, *exc.reason_codes)))
        _record_lineage(
            lineage,
            "analysis.delivery.primary",
            LineageProjection(
                schema="legacy_execution",
                reason="STAGE_FAILED",
                status="error",
            ),
        )
        yield ErrorEvent(
            code=exc.code.lower(),
            message="文档证据未通过主链治理，未生成未验证答案。",
        )
    except KnowledgeBaseRealtimeAccessDenied as exc:
        query_log.refused = True
        query_log.reason_codes = list(dict.fromkeys((*query_log.reason_codes, exc.code)))
        _record_lineage(
            lineage,
            "legacy.execution.adapted",
            LineageProjection(
                schema="legacy_execution",
                reason="STAGE_FAILED",
                status="error",
            ),
        )
        yield ErrorEvent(
            code=exc.code.lower(),
            message="知识库访问权限或资源状态已变化，请重新发起查询。",
        )
    except AuthorizedResourceRetrievalError as exc:
        query_log.refused = True
        query_log.terminal_stage = "execution"
        query_log.reason_codes = list(dict.fromkeys((*query_log.reason_codes, exc.code)))
        _record_lineage(
            lineage,
            "legacy.execution.adapted",
            LineageProjection(
                schema="legacy_execution",
                count=exc.failed_resource_count,
                reason="STAGE_FAILED",
                status="error",
            ),
        )
        yield ErrorEvent(
            code=exc.code.lower(),
            message="授权知识资源暂时无法检索，请稍后重试。",
        )
    except EgressPolicyDenied as exc:
        query_log.refused = True
        query_log.disposition = "reject"
        query_log.terminal_stage = "authorization"
        query_log.reason_codes = list(dict.fromkeys((*query_log.reason_codes, exc.code)))
        from app.application.model_access.model_runtime_stream import model_policy_error_event

        yield model_policy_error_event(exc.code)
    except AuditPersistenceError as exc:
        query_log.refused = True
        query_log.disposition = "reject"
        query_log.terminal_stage = "authorization"
        query_log.reason_codes = list(dict.fromkeys((*query_log.reason_codes, exc.code)))
        yield ErrorEvent(code=exc.code, message="授权审计不可用，本次请求已停止。")
    except Exception as exc:  # pragma: no cover - exact failure source varies by phase
        query_log.refused = True
        if locals().get("answer_target") == "knowledge_record":
            query_log.disposition = "reject"
        logger.error(
            "chat pipeline failed request_id=%s error_type=%s",
            request_id,
            type(exc).__name__,
        )
        _record_lineage(
            lineage,
            "legacy.execution.adapted",
            LineageProjection(
                schema="legacy_execution",
                reason="STAGE_FAILED",
                status="error",
            ),
        )
        yield ErrorEvent(
            code="chat_pipeline_error",
            message="请求处理失败，请稍后重试并向管理员提供请求 ID。",
        )

    done_event = DoneEvent(
        request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000)
    )
    yield done_event
    _save_evidence_after_done(
        evidence_store,
        request_id=request_id,
        release_id=release_id,
        kb_id=request.kb_id,
        standalone_query=resolution.standalone_query if "resolution" in locals() else "",
        query_log=query_log,
    )
    query_record = query_log.to_record(request_id, done_event.latency_ms)
    _record_query_after_done(sink, query_record)
    _capture_user_correction(
        badcase_store,
        request=request,
        plan=plan if "plan" in locals() else None,
        record=query_record,
    )
    _capture_evidence_answer_conflict(badcase_store, query_record)


@dataclass
class _QueryLogState:
    kb_id: str | None = None
    release_id: str | None = None
    workspace_trace_id: str | None = None
    route: str = ""
    query_type: str = "unknown"
    semantic_query_type: str = ""
    working_memory_total_turns: int = 0
    working_memory_selected_turns: int = 0
    working_memory_selection_mode: str = ""
    working_memory_tokens: int = 0
    context_selected_assembly: str = ""
    context_query_allocated_tokens: int = 0
    context_query_used_tokens: int = 0
    context_memory_allocated_tokens: int = 0
    context_memory_used_tokens: int = 0
    context_memory_dropped_blocks: int = 0
    context_memory_drop_reason_codes: list[str] = field(default_factory=list)
    context_evidence_allocated_tokens: int = 0
    context_evidence_used_tokens: int = 0
    context_evidence_dropped_blocks: int = 0
    context_evidence_drop_reason_codes: list[str] = field(default_factory=list)
    context_output_allocated_tokens: int = 0
    context_output_used_tokens: int = 0
    db_query_id: str | None = None
    table_fact_hits: int = 0
    vector_hits: int = 0
    rerank_hits: int = 0
    candidate_k: int = 0
    retrieved_count: int = 0
    rerank_top_n: int = 0
    rerank_input_count: int = 0
    rerank_output_count: int = 0
    context_default_top_n: int = 0
    context_selected_count: int = 0
    context_dropped_count: int = 0
    context_tokens: int = 0
    context_selection_mode: str = ""
    max_output_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    finish_reason: str = ""
    answer_strategy: str = ""
    map_groups: int = 0
    map_partials: int = 0
    refused: bool = False
    reason_codes: list[str] = field(default_factory=list)
    disposition: Literal["proceed", "clarify", "reject"] = "proceed"
    terminal_stage: Literal[
        "routing",
        "authorization",
        "execution",
        "evidence",
        "analysis",
        "delivery",
    ] = "delivery"
    authorization_outcome: Literal[
        "full",
        "partial",
        "denied",
        "unavailable",
    ] = "unavailable"
    execution_invoked: bool = False
    retrieval_invoked: bool = False
    standalone_query: str = ""
    answer_parts: list[str] = field(default_factory=list)
    citation_items: list[CitationItem] = field(default_factory=list)

    def observe(self, event: BaseModel) -> None:
        if isinstance(event, RetrievalEvent):
            self.table_fact_hits = event.table_fact_hits
            self.vector_hits = event.vector_hits
            self.rerank_hits = event.rerank_hits
            self.retrieval_invoked = event.planner not in RETRIEVAL_SKIPPED_PLANNERS
        elif isinstance(event, AnswerDeltaEvent):
            self.answer_parts.append(event.content)
        elif isinstance(event, CitationsEvent):
            self.citation_items = list(event.items)

    def to_record(self, request_id: str, latency_ms: int) -> QueryLogRecord:
        return QueryLogRecord(
            request_id=request_id,
            workspace_trace_id=self.workspace_trace_id,
            route=self.route,
            query_type=self.query_type,
            semantic_query_type=self.semantic_query_type,
            working_memory_total_turns=self.working_memory_total_turns,
            working_memory_selected_turns=self.working_memory_selected_turns,
            working_memory_selection_mode=self.working_memory_selection_mode,
            working_memory_tokens=self.working_memory_tokens,
            context_selected_assembly=self.context_selected_assembly,
            context_query_allocated_tokens=self.context_query_allocated_tokens,
            context_query_used_tokens=self.context_query_used_tokens,
            context_memory_allocated_tokens=self.context_memory_allocated_tokens,
            context_memory_used_tokens=self.context_memory_used_tokens,
            context_memory_dropped_blocks=self.context_memory_dropped_blocks,
            context_memory_drop_reason_codes=self.context_memory_drop_reason_codes,
            context_evidence_allocated_tokens=self.context_evidence_allocated_tokens,
            context_evidence_used_tokens=self.context_evidence_used_tokens,
            context_evidence_dropped_blocks=self.context_evidence_dropped_blocks,
            context_evidence_drop_reason_codes=self.context_evidence_drop_reason_codes,
            context_output_allocated_tokens=self.context_output_allocated_tokens,
            context_output_used_tokens=self.context_output_used_tokens,
            kb_id=self.kb_id,
            release_id=self.release_id,
            db_query_id=self.db_query_id,
            latency_ms=latency_ms,
            table_fact_hits=self.table_fact_hits,
            vector_hits=self.vector_hits,
            rerank_hits=self.rerank_hits,
            candidate_k=self.candidate_k,
            retrieved_count=self.retrieved_count,
            rerank_top_n=self.rerank_top_n,
            rerank_input_count=self.rerank_input_count,
            rerank_output_count=self.rerank_output_count,
            context_default_top_n=self.context_default_top_n,
            context_selected_count=self.context_selected_count,
            context_dropped_count=self.context_dropped_count,
            context_tokens=self.context_tokens,
            context_selection_mode=self.context_selection_mode,
            max_output_tokens=self.max_output_tokens,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            reasoning_tokens=self.reasoning_tokens,
            finish_reason=self.finish_reason,
            answer_strategy=self.answer_strategy,
            map_groups=self.map_groups,
            map_partials=self.map_partials,
            refused=self.refused,
            reason_codes=self.reason_codes,
            disposition=self.disposition,
            terminal_stage=self.terminal_stage,
            authorization_outcome=self.authorization_outcome,
            execution_invoked=self.execution_invoked,
            retrieval_invoked=self.retrieval_invoked,
            standalone_query=self.standalone_query,
            answer_preview="".join(self.answer_parts),
        )


def _observe_retrieval_diagnostics(query_log: _QueryLogState, packs: list[EvidencePack]) -> None:
    query_log.candidate_k = sum(pack.candidate_k for pack in packs)
    query_log.retrieved_count = sum(pack.retrieved_count for pack in packs)
    query_log.rerank_top_n = sum(pack.rerank_top_n for pack in packs)
    query_log.rerank_input_count = sum(pack.rerank_input_count for pack in packs)
    query_log.rerank_output_count = sum(pack.rerank_output_count for pack in packs)
    query_log.context_default_top_n = sum(pack.context_default_top_n for pack in packs)
    query_log.context_selected_count = sum(pack.context_selected_count for pack in packs)
    query_log.context_dropped_count = sum(pack.context_dropped_count for pack in packs)
    query_log.context_tokens = sum(pack.context_tokens for pack in packs)
    modes = {pack.context_selection_mode for pack in packs if pack.context_selection_mode}
    query_log.context_selection_mode = (
        next(iter(modes)) if len(modes) == 1 else "multi_query" if modes else ""
    )


def _observe_answer_usage(query_log: _QueryLogState | None, result: AnswerStream) -> None:
    if query_log is None:
        return
    query_log.max_output_tokens = max(
        query_log.max_output_tokens,
        _nonnegative_int(result.max_output_tokens),
    )
    query_log.context_output_allocated_tokens = max(
        query_log.context_output_allocated_tokens,
        _nonnegative_int(result.max_output_tokens),
    )
    usage = result.usage
    if not isinstance(usage, dict):
        return
    query_log.prompt_tokens += _nonnegative_int(usage.get("prompt_tokens"))
    query_log.completion_tokens += _nonnegative_int(usage.get("completion_tokens"))
    query_log.context_output_used_tokens += _nonnegative_int(usage.get("completion_tokens"))
    query_log.reasoning_tokens += _nonnegative_int(usage.get("reasoning_tokens"))
    if _nonnegative_int(usage.get("continuation_count")) > 0:
        reason = "ANSWER_CONTINUED_AFTER_LENGTH"
        if reason not in query_log.reason_codes:
            query_log.reason_codes.append(reason)
    if usage.get("truncation_unresolved") is True:
        reason = "ANSWER_OUTPUT_LIMIT_REACHED"
        if reason not in query_log.reason_codes:
            query_log.reason_codes.append(reason)
    finish_reason = usage.get("finish_reason")
    if isinstance(finish_reason, str) and finish_reason:
        if finish_reason == "length" or query_log.finish_reason != "length":
            query_log.finish_reason = finish_reason


def _observe_context_assembly_result(
    query_log: _QueryLogState | None,
    result: AnswerStream,
) -> None:
    if query_log is None:
        return
    plan = result.context_assembly_plan
    if plan is not None:
        query_log.context_evidence_allocated_tokens += plan.budget_tokens
        query_log.context_evidence_used_tokens += plan.selected_tokens
        query_log.context_evidence_dropped_blocks += plan.dropped_count
        for reason in plan.reason_codes:
            if reason not in query_log.context_evidence_drop_reason_codes:
                query_log.context_evidence_drop_reason_codes.append(reason)
    fallback_reason = result.context_assembly_fallback_reason
    if not fallback_reason and result.context_assembly_applied:
        query_log.context_selected_assembly = "budget_v1"


def _nonnegative_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(parsed, 0)


def _retrieval_diagnostic_attributes(packs: list[EvidencePack]) -> dict[str, Any]:
    fingerprints = {pack.embedding_fingerprint for pack in packs if pack.embedding_fingerprint}
    return {
        "candidate_k": sum(pack.candidate_k for pack in packs),
        "retrieved_count": sum(pack.retrieved_count for pack in packs),
        "rerank_input_count": sum(pack.rerank_input_count for pack in packs),
        "rerank_output_count": sum(pack.rerank_output_count for pack in packs),
        "context_selected_count": sum(pack.context_selected_count for pack in packs),
        "context_tokens": sum(pack.context_tokens for pack in packs),
        "candidate_source_count": sum(pack.candidate_source_count for pack in packs),
        "selected_source_count": sum(pack.selected_source_count for pack in packs),
        "max_chunks_per_source": max((pack.max_chunks_per_source for pack in packs), default=0),
        "embedding_call_count": sum(pack.embedding_call_count for pack in packs),
        "embedding_latency_ms": sum(pack.embedding_latency_ms for pack in packs),
        "dense_latency_ms": sum(pack.dense_latency_ms for pack in packs),
        "lexical_latency_ms": sum(pack.lexical_latency_ms for pack in packs),
        "hybrid_latency_ms": sum(pack.hybrid_latency_ms for pack in packs),
        "rerank_strategy": (
            packs[0].rerank_strategy
            if packs and len({pack.rerank_strategy for pack in packs}) == 1
            else "mixed"
        ),
        "rerank_invocation_count": sum(pack.rerank_invocation_count for pack in packs),
        "rerank_queue_wait_ms": sum(pack.rerank_queue_wait_ms for pack in packs),
        "rerank_inference_ms": sum(pack.rerank_inference_ms for pack in packs),
        "rrf_latency_ms": sum(pack.rrf_latency_ms for pack in packs),
        "dedup_latency_ms": sum(pack.dedup_latency_ms for pack in packs),
        "coverage_latency_ms": sum(pack.coverage_latency_ms for pack in packs),
        "retrieval_total_latency_ms": sum(pack.retrieval_total_latency_ms for pack in packs),
        "retrieval_resource_count": sum(len(pack.resource_traces) for pack in packs),
        "embedding_fingerprint": (
            next(iter(fingerprints))
            if len(fingerprints) == 1
            else "multiple"
            if fingerprints
            else ""
        ),
    }


def _record_query_after_done(sink: ObservabilitySink, record: QueryLogRecord) -> None:
    try:
        sink.record_query(record)
    except Exception:
        return None


def _capture_evidence_answer_conflict(store: Any | None, record: QueryLogRecord) -> None:
    """Persist a detected conflict as pending owner review, never training data."""

    if store is None or EVIDENCE_ANSWER_CONTRADICTION not in record.reason_codes:
        return None
    try:
        for existing in store.list():
            if existing.metadata.get("source_request_id") == record.request_id:
                return None
        store.capture_pending(
            record.standalone_query.strip() or record.request_id,
            label="evidence_answer_conflict",
            metadata={
                "source_request_id": record.request_id,
                "candidate_reason": "evidence_answer_conflict",
                "route": record.route,
                "query_type": record.query_type,
                "kb_id": record.kb_id,
                "latency_ms": record.latency_ms,
                "table_fact_hits": record.table_fact_hits,
                "vector_hits": record.vector_hits,
                "rerank_hits": record.rerank_hits,
                "reason_codes": list(record.reason_codes),
                "answer_preview": record.answer_preview,
                "auto_detected": True,
                "requires_human_review": True,
            },
        )
    except Exception:
        return None
    return None


_SYSTEM_TERMINAL_BADCASE_CODES = frozenset(
    {
        "ROUTE_PLAN_BUILD_FAILED",
        "ROUTE_PLAN_PREREQUISITE_MISSING",
        "ROUTE_PLAN_UNAVAILABLE",
        "LEGACY_EXECUTION_ADAPTER_FAILED",
    }
)


def _capture_system_terminal_badcase(
    store: Any | None,
    record: QueryLogRecord,
) -> None:
    """Auto-capture runtime/contract failures, never ordinary policy denial.

    A legitimate ``SCOPE_NOT_AVAILABLE`` result remains observable but does
    not enter the review queue.  Contract-integrity failures and unavailable
    routing infrastructure are review-worthy system defects.
    """

    if store is None:
        return None
    matched = next(
        (
            code
            for code in record.reason_codes
            if code in _SYSTEM_TERMINAL_BADCASE_CODES or code.startswith("SCOPE_GRANT_")
        ),
        None,
    )
    if matched is None:
        return None
    try:
        for existing in store.list():
            if existing.metadata.get("source_request_id") == record.request_id:
                return None
        target_module = {
            "routing": "routing",
            "authorization": "authorization",
            "execution": "execution",
            "evidence": "evidence_mapping",
            "analysis": "analysis",
            "delivery": "other",
        }.get(record.terminal_stage, "routing")
        store.capture_pending(
            record.standalone_query.strip() or record.request_id,
            label="governed_route_terminal_failure",
            metadata={
                "source_request_id": record.request_id,
                "candidate_reason": "governed_route_terminal_failure",
                "target_module": target_module,
                "terminal_stage": record.terminal_stage,
                "disposition": record.disposition,
                "authorization_outcome": record.authorization_outcome,
                "retrieval_invoked": record.retrieval_invoked,
                "execution_invoked": record.execution_invoked,
                "route": record.route,
                "query_type": record.query_type,
                "kb_id": record.kb_id,
                "latency_ms": record.latency_ms,
                "reason_codes": list(record.reason_codes),
                "trigger_code": matched,
                "auto_detected": True,
                "requires_human_review": True,
            },
        )
    except Exception:
        return None
    return None


def _capture_user_correction(
    store: Any | None,
    *,
    request: ChatRequest,
    plan: Any | None,
    record: QueryLogRecord,
) -> None:
    """Record explicit answer correction as review-only flywheel input.

    A user's correction is a signal, not a truth label.  It enters the
    existing pending Bad Case queue and remains outside every live retrieval,
    prompt, and training path until a human reviews it.
    """

    if store is None or getattr(plan, "conversation_action", "") != "correct_previous_answer":
        return None
    try:
        for existing in store.list():
            if existing.metadata.get("source_request_id") == record.request_id:
                return None
        store.capture_pending(
            record.standalone_query.strip() or request.message.strip() or record.request_id,
            label="user_reported_incorrect_answer",
            metadata={
                "source_request_id": record.request_id,
                "feedback": request.message.strip()[:1000],
                "route": record.route,
                "query_type": record.query_type,
                "kb_id": record.kb_id,
                "latency_ms": record.latency_ms,
                "answer_preview": record.answer_preview,
                "auto_detected": False,
                "requires_human_review": True,
            },
        )
    except Exception:
        return None
    return None


def _working_memory_config() -> Mapping[str, Any]:
    try:
        return get_app_config().working_memory
    except Exception:
        return {}


def _shared_context_tool_enabled() -> bool:
    """Read the new rollout flag defensively so an old test settings stub works."""

    try:
        return bool(getattr(get_settings().flags, "shared_context_tool", False))
    except Exception:
        return False


def _current_time_direct_reply(
    *,
    query: str,
    query_envelope: QueryEnvelope | None,
) -> str | None:
    """Return a replay-stable clock answer without involving the LLM."""

    try:
        enabled = bool(getattr(get_settings().flags, "current_time_direct_answer_v1", False))
    except Exception:
        return None
    if not enabled:
        return None
    if query_envelope is None:
        # Compatibility ingress has no immutable request timestamp, so it
        # retains the old generic-chat behavior instead of reading a second
        # clock after routing.
        return None
    return render_current_time_reply(
        query,
        received_at=query_envelope.request_context.received_at,
        timezone_name=query_envelope.query_input.timezone,
    )


def _sales_logistics_primary_interlock_required(
    route_planning: RoutePlanningResult | None,
) -> bool:
    """Block the legacy business path for an executable governed sales plan.

    Route-plan terminal states (clarify/reject) must be handled by the route
    plan guard so their original reason is preserved.  They are not evidence
    that the governed analytics primary is missing.  Only an executable,
    ``proceed`` plan containing a governed analytics goal is eligible for this
    interlock; a missing route plan remains fail-closed for compatibility
    callers that bypass the governed planner entirely.
    """

    if route_planning is not None:
        if (
            route_planning.status != "planned"
            or route_planning.plan is None
            or route_planning.plan.disposition != "proceed"
        ):
            return False

    try:
        enabled = bool(get_settings().flags.sales_logistics_analytics_v1)
    except Exception:
        return True
    if not enabled:
        return False
    if route_planning is None:
        return True
    plan = route_planning.plan
    return any(
        goal.goal_type in {"business.descriptive_analysis", "business.comparison"}
        for goal in plan.goals
    )


def _attachment_full_text_primary_interlock_required(
    route_planning: RoutePlanningResult | None,
) -> bool:
    """Select the attachment primary only for one executable native Goal.

    The feature flag deliberately does not infer intent from request attachments:
    the RoutePlan and its scope grant are the authority.  This keeps ordinary
    attachment chat byte-compatible when the rollout is disabled, and prevents
    any selected full-text request from being adapted back into legacy execution.
    """

    if (
        route_planning is None
        or route_planning.status != "planned"
        or route_planning.plan is None
        or route_planning.plan.disposition != "proceed"
    ):
        return False
    try:
        enabled = bool(
            getattr(get_settings().flags, "chat_attachment_full_text_analysis_v1", False)
        )
    except Exception:
        return False
    return (
        enabled
        and len(route_planning.plan.goals) == 1
        and (route_planning.plan.goals[0].goal_type == "knowledge.attachment_full_text_analysis")
    )


def _project_business_handoff(
    handoff,
    outcome,
    access_factory,
    detail_reader,
    receipt_consumer,
    *,
    approved_evidence=None,
    progress=None,
    include_queries=True,
):
    from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext

    def now():
        return datetime.now(timezone.utc)

    observe_phase(handoff.grant.request_id, "evidence")
    evidence = build_goal_business_evidence(
        handoff,
        outcome.compilation,
        outcome.batch,
        access_factory,
        assessed_at=now(),
        lf_detail_execution=detail_reader,
    )
    if approved_evidence is not None:
        excluded = {"assessed_at", "content_hash"}
        if evidence.model_dump(exclude=excluded) != approved_evidence.model_dump(exclude=excluded):
            raise ValueError("GOAL_PRODUCT_DEPENDENCY_PROOF_CHANGED")
        evidence = approved_evidence
    observe_phase(handoff.grant.request_id, "analysis")
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=now())
    observe_phase(handoff.grant.request_id, "delivery")
    projection = project_goal_business(analysis, handoff.grant, projected_at=now())
    detail_results = [
        r
        for r in outcome.batch.results
        if r.capability_id in PROTECTED_DETAIL_RULES and r.status in {"ok", "empty"}
    ]
    if detail_results:
        context = GoalToolExecutionContext(outcome.compilation, handoff.route, handoff.grant)
        nodes = {n.node_id: n for n in outcome.compilation.plan.nodes}
        pins = {}
        for result in detail_results:
            live = detail_reader.current_versions(
                context, handoff, nodes[result.node_id], "detail_delivery"
            )
            if live != result.source_versions:
                raise PermissionError("LF_DETAIL_SOURCE_CHANGED")
            pins[result.capability_id] = live["definition"]
        if receipt_consumer is not None:
            receipt_consumer(pins)
    if progress is not None:
        progress.business(evidence, outcome, include_queries=include_queries)
    return projection


def _attachment_primary_goal(route_planning: RoutePlanningResult | None) -> str | None:
    """Return one already-validated attachment Goal; never classify from text."""

    if (
        route_planning is None
        or route_planning.status != "planned"
        or route_planning.plan is None
        or route_planning.plan.disposition != "proceed"
        or len(route_planning.plan.goals) != 1
    ):
        return None
    goal_type = route_planning.plan.goals[0].goal_type
    if goal_type in {
        "knowledge.attachment_full_text_analysis",
        "knowledge.attachment_targeted_question",
    }:
        return goal_type
    return None


def _attachment_primary_interlock_required(
    route_planning: RoutePlanningResult | None,
) -> bool:
    """Block legacy execution after either attachment primary Goal is selected.

    A stale targeted RoutePlan remains terminal even if its flag was switched
    off after routing; interpreting it as full-text or legacy execution would
    broaden/reclassify an already authorized request.
    """

    goal_type = _attachment_primary_goal(route_planning)
    if goal_type == "knowledge.attachment_targeted_question":
        return True
    return _attachment_full_text_primary_interlock_required(route_planning)


def _fixed_e0_cockpit_interlock_required(
    route_planning: RoutePlanningResult | None,
    *,
    primary_configured: bool,
) -> bool:
    """Select only the one reviewed, fixed E0 knowledge-answer surface."""

    if (
        route_planning is None
        or route_planning.status != "planned"
        or route_planning.plan is None
        or route_planning.plan.disposition != "proceed"
        or len(route_planning.plan.goals) != 1
        or route_planning.plan.goals[0].goal_type != "knowledge.question_answer"
    ):
        return False
    if not primary_configured:
        return False
    try:
        return bool(getattr(get_settings().flags, "skill_fixed_e0_chat_primary_v1", False))
    except Exception:
        return False


def _context_budget_assembly_enabled() -> bool:
    """Keep budget-driven context selection independently reversible."""

    try:
        return bool(getattr(get_settings().flags, "context_budget_assembly", False))
    except Exception:
        return False


def _conversation_memory_actions_enabled() -> bool:
    """Keep RAGFlow-style memory actions independently reversible."""

    try:
        return bool(getattr(get_settings().flags, "conversation_memory_actions", False))
    except Exception:
        return False


def _trace_lineage_enabled() -> bool:
    """QR-04 requires both the base sink and the typed lineage rollout flag."""

    try:
        flags = get_settings().flags
        return bool(
            getattr(flags, "observability", False) and getattr(flags, "trace_lineage", False)
        )
    except Exception:
        return False


def _record_lineage(
    recorder: TraceLineageRecorder,
    stage: LineageStage,
    projection: LineageProjection,
) -> None:
    try:
        recorder.record(stage, projection)
    except Exception:
        # Trace is control-plane telemetry and must never alter route or answer.
        return None


def _record_knowledge_base_snapshot_lineage(
    recorder: TraceLineageRecorder,
    decision: ResourceRoutingDecision,
) -> None:
    """Record only the bounded catalog ref/hash/count, never KB payloads."""

    snapshot_ref = decision.knowledge_base_snapshot_ref
    snapshot = decision.knowledge_base_snapshot
    if snapshot_ref is None or snapshot is None:
        return
    _record_lineage(
        recorder,
        "resource.catalog.snapshot.bound",
        LineageProjection(
            schema="authorized_kb_catalog_snapshot",
            hash=f"sha256:{snapshot_ref.artifact_hash}",
            ref=f"kb_snapshot:{snapshot_ref.artifact_id}",
            count=len(snapshot.knowledge_bases),
            reason="AUTHORIZED_KB_SNAPSHOT_BOUND",
            duration_ms=decision.duration_ms,
        ),
    )


def _resource_routing_error_text(code: str) -> str:
    """Explain a typed failure without exposing catalog data or changing scope."""

    if code == "KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE":
        return "当前发布版本包含已停用或不可用的资料。请联系知识库管理员核对变更并发布可用版本。"
    if code in {"KNOWLEDGE_BASE_ACCESS_REVOKED", "KNOWLEDGE_BASE_SCOPE_EXPIRED"}:
        return "本次检索的知识库授权已变化或过期，请重新确认账号权限。"
    if code in {
        "KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE",
        "MODEL_RESOURCE_SELECTION_UNAVAILABLE",
        "RESOURCE_ROUTING_SEMANTIC_UNAVAILABLE",
    }:
        return "知识库选库服务暂时不可用，本次未执行检索，请稍后重试。"
    if code in {
        "RESOURCE_ROUTING_NO_CANDIDATE",
        "RESOURCE_SELECTION_NO_CANDIDATE",
        "KNOWLEDGE_BASE_ELIGIBILITY_EMPTY",
    }:
        return "当前授权范围内没有可用的知识库，请确认知识库已发布且可查询。"
    if code == "KNOWLEDGE_BASE_SNAPSHOT_KB_UNAVAILABLE":
        return (
            "本次选择的资料源暂不可用，查询未能完成。请重新选择可用资料，或联系管理员检查资料状态。"
        )
    if code == "KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN":
        return "本次选择的资料尚未完成版本发布，查询未能完成。请先完成发布，或明确选择已发布资料。"
    if code in {
        "REQUESTED_RESOURCE_OUTSIDE_AUTHORIZED_SCOPE",
        "KNOWLEDGE_BASE_ELIGIBILITY_SCOPE_DENIED",
    }:
        return "请求的知识资源不在当前授权范围内，本次未执行检索。"
    if code == "RESOURCE_ROUTING_GRANT_EXPIRED":
        return "当前授权状态已变化或过期，请刷新页面后重试。"
    if code == "RESOURCE_ROUTING_AUTHORIZATION_UNAVAILABLE":
        return "知识库授权校验服务暂时不可用，本次未执行检索，请稍后重试。"
    if code in {
        "RESOURCE_ROUTING_SNAPSHOT_SERVICE_UNAVAILABLE",
        "RESOURCE_ROUTING_SNAPSHOT_UNAVAILABLE",
        "RESOURCE_ROUTING_INDEX_VERSION_UNAVAILABLE",
        "RESOURCE_ROUTING_INDEX_CATALOG_INCOMPLETE",
        "KNOWLEDGE_BASE_ELIGIBILITY_SOURCE_UNAVAILABLE",
        "KNOWLEDGE_BASE_ELIGIBILITY_ARTIFACT_UNAVAILABLE",
        "KNOWLEDGE_BASE_SNAPSHOT_SOURCE_UNAVAILABLE",
        "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_UNAVAILABLE",
        "KNOWLEDGE_BASE_SNAPSHOT_CONTENT_VERSION_UNAVAILABLE",
    }:
        return "知识库版本暂时不可用，本次未执行检索，请稍后重试或联系管理员。"
    if code == "RESOURCE_ROUTING_RETRIEVER_UNAVAILABLE":
        return "知识库检索服务暂时不可用，本次未执行检索，请稍后重试。"
    return "请求的知识库安全校验未通过，本次未执行检索，请刷新后重试或联系管理员。"


async def _primary_progress_events(
    run: Callable[[], Awaitable[Any]],
    request: ChatRequest,
    request_id: str,
    *,
    continue_on_disconnect: bool = False,
    progress: ExecutionProgress | None = None,
    start_emitted: bool = False,
) -> AsyncIterator[BaseModel | ObservedResult[Any]]:
    """One opt-in transport adapter shared by existing governed primary profiles."""
    if request.execution_progress_version is None or not getattr(
        get_settings().flags, "execution_progress_sse_v1", False
    ):
        yield ObservedResult(await run(), None)
        return
    if progress is None and not start_emitted:
        yield StartEvent(
            request_id=request_id,
            session_id=request.session_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
    async with aclosing(
        stream_execution_progress(
            run,
            request_id=request_id,
            continue_on_disconnect=continue_on_disconnect,
            progress=progress,
            sections_enabled=(
                request.stream
                and request.verified_section_stream_version == "verified-section-stream.v1"
                and get_settings().flags.verified_section_sse_v1
            ),
        )
    ) as stream:
        async for update in stream:
            if isinstance(update, ObservedResult):
                yield update
            elif isinstance(update, VerifiedSectionReadyV1):
                from app.schemas.events import VerifiedSectionEvent

                view = update.pending.deliver()
                yield VerifiedSectionEvent(
                    request_id=request_id,
                    trace_id=update.pending.trace_id,
                    sequence=update.sequence,
                    section=view,
                )
            elif isinstance(update, ReportSummaryReadyV1):
                if request.report_delivery_progress_version == "report-delivery-progress.v1":
                    yield ReportSummaryEvent(view_model=update.view_model)
            else:
                yield TaskProgressEvent(progress=update)


async def _route_plan_terminal_events(
    *,
    request: ChatRequest,
    request_id: str,
    started: float,
    disposition: Literal["clarify", "reject"],
    message: str,
    reason: str,
    clarification: ClarificationRequest | None = None,
    sink: ObservabilitySink,
    badcase_store: Any | None,
    release_id: str | None,
    terminal_stage: Literal[
        "routing", "authorization", "execution", "evidence", "analysis", "delivery"
    ],
    authorization_outcome: Literal["full", "partial", "denied", "unavailable"],
    workspace_trace_id: str | None,
    additional_reason_codes: tuple[str, ...] = (),
    execution_invoked: bool = False,
    retrieval_invoked: bool = False,
    omit_content_from_log: bool = False,
) -> AsyncIterator[BaseModel]:
    """Return an SSE-compatible terminal response with truthful execution state."""

    reason_codes = list(dict.fromkeys((reason, *additional_reason_codes)))
    yield StartEvent(
        request_id=request_id,
        session_id=request.session_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    yield RouteEvent(
        route="clarify",
        reason=reason,
        terminal_stage=terminal_stage,
        flags={
            "route_plan_disposition": disposition,
            "retrieval_skipped": not retrieval_invoked,
            "execution_skipped": not execution_invoked,
            "reason_codes": reason_codes,
        },
        clarification=(
            RouteClarificationEvent(
                pending_route_state_id=clarification.pending_route_state_ref,
                resume_token=clarification.resume_token,
                attempt=clarification.attempt,
                max_attempts=clarification.max_attempts,
                expires_at=clarification.expires_at,
                subject_choice=clarification.subject_choice,
                metric_choice_ref=clarification.metric_choice_ref,
                proposal_ref=clarification.proposal_ref,
            )
            if clarification is not None
            else None
        ),
    )
    yield RetrievalEvent(planner="route_plan_guard", table_fact_hits=0, vector_hits=0)
    yield AnswerDeltaEvent(content=message)
    yield CitationsEvent(items=[])
    done = DoneEvent(
        request_id=request_id,
        latency_ms=int((time.monotonic() - started) * 1000),
    )
    yield done
    record = QueryLogRecord(
        request_id=request_id,
        workspace_trace_id=workspace_trace_id,
        route="route_guard",
        query_type="route_terminal",
        kb_id=request.kb_id,
        release_id=release_id,
        latency_ms=done.latency_ms,
        refused=disposition == "reject" and reason != "CANCELLED_BY_USER",
        reason_codes=reason_codes,
        disposition=disposition,
        terminal_stage=terminal_stage,
        authorization_outcome=authorization_outcome,
        execution_invoked=execution_invoked,
        retrieval_invoked=retrieval_invoked,
        standalone_query="" if omit_content_from_log else request.message,
        answer_preview="" if omit_content_from_log else message,
    )
    _record_query_after_done(sink, record)
    _capture_system_terminal_badcase(badcase_store, record)


def _goal_request_cancelled(route) -> bool:
    return (
        not route.goals
        and bool(route.unmapped_requirements)
        and all(
            item.safe_reason_code == "CANCELLED_BY_USER" for item in route.unmapped_requirements
        )
    )


def _goal_stage_terminal_message(route, reason: str) -> str:
    """A stopped stage still accounts for every original requirement, without facts."""
    route = type(route).model_validate(route.model_dump(mode="json"))
    if _goal_request_cancelled(route):
        return "本次任务已取消。"
    if (
        reason == "NO_EXECUTABLE_GOAL"
        and not route.goals
        and len(route.unmapped_requirements) == 1
        and route.unmapped_requirements[0].safe_reason_code == "SEMANTIC_UNCERTAIN"
    ):
        return "请说明现在希望我查什么。如果有多个备选项，请明确选择其中一项。本次未执行查询。"
    explanations = {
        "DOCUMENT_BUSINESS_DATE_UNKNOWN": "缺少可信业务生效日期，本次不交付事实结论",
        "GOAL_EVIDENCE_INSUFFICIENT": "证据未通过准入，本次不交付事实结论",
        "GOAL_ANALYSIS_UNAVAILABLE": "分析能力当前不可用，未形成已核验结论",
        "GOAL_DELIVERY_NOT_READY": "已核验结果未形成可交付输出",
        "MULTI_GOAL_EXECUTION_FAILED": "执行阶段失败，未形成可交付结果",
        GOAL_EXECUTION_REFUSED_REASON: "当前身份、来源或授权不允许继续，未复用受保护结果",
        "MULTI_GOAL_EVIDENCE_FAILED": "证据阶段未通过核验，本次不交付事实结论",
        "MULTI_GOAL_ANALYSIS_FAILED": "分析阶段未通过核验，未形成已核验结论",
        "MULTI_GOAL_DELIVERY_FAILED": "交付阶段失败，未形成可交付结果",
    }
    detail = explanations.get(reason, "本次未通过治理核验，未形成可交付结果")
    if reason.startswith(("KNOWLEDGE_BASE_", "RESOURCE_ROUTING_")):
        detail = _resource_routing_error_text(reason).rstrip("。")
        if len(route.goals) == 1 and not route.unmapped_requirements:
            return detail + "。"
    entries = [
        (goal.ordinal, "依赖结果未获交付，当前目标受阻" if goal.depends_on_goal_ids else detail)
        for goal in route.goals
    ]
    entries.extend(
        (item.ordinal, unmapped_requirement_message(item.safe_reason_code))
        for item in route.unmapped_requirements
    )
    return "本次请求未形成可交付回答，逐项目标状态如下：\n" + "\n".join(
        f"{ordinal}. {message}。" for ordinal, message in sorted(entries)
    )


def _goal_terminal_status_message(
    status: GoalEvidenceStatusBatchV1 | GoalEvidenceStatusBatchV2,
    *,
    undated_validity_goals: frozenset[str] = frozenset(),
) -> str:
    """Explain each sealed Goal status without exposing tool payloads or citations."""
    status = type(status).model_validate(status.model_dump(mode="json"))

    reasons = {
        "GOAL_EXECUTION_TIMEOUT": "执行超时",
        "GOAL_EXECUTION_CANCELLED": "执行已取消",
        "GOAL_EXECUTION_FAILED": "执行失败",
        "GOAL_DEPENDENCY_BLOCKED": "依赖目标未完成",
        "GOAL_DEPENDENCY_INPUT_EMPTY": "前一步查询在可见范围内没有返回记录，本项未执行",
        "GOAL_EVIDENCE_EMPTY": "未检索到证据",
        "GOAL_EVIDENCE_INSUFFICIENT": "证据未通过充分性或时效核验",
        "GOAL_EVIDENCE_SUBJECT_UNVERIFIED": "已检索到资料，但尚不能核验它与本次问题主体的对应关系；请补充完整公司或主体名称，或指定相关文档",
        "DOCUMENT_BUSINESS_DATE_UNKNOWN": "资料业务日期尚未审核，无法核验该目标",
        "GOAL_EVIDENCE_ADAPTER_UNAVAILABLE": "当前没有可用的证据能力",
        "GOAL_NEEDS_CLARIFICATION": "缺少必要条件，需澄清",
        "GOAL_EVIDENCE_GOVERNANCE_UNAVAILABLE": "缺少完整的证据治理证明",
        "GOAL_EVIDENCE_VIEW_UNAVAILABLE": "证据尚未获准交付",
    }
    reasons.update(GOAL_FAILURE_MESSAGES)
    lines = ["本次请求未形成可交付的完整回答，逐项目标状态如下："]
    for entry in status.entries:
        detail = (
            unmapped_requirement_message(entry.reason_code)
            if entry.execution_disposition == "unmapped"
            else reasons.get(entry.reason_code, "该目标尚未形成可核验结论")
        )
        if entry.outcome == "insufficient" and entry.goal_id in undated_validity_goals:
            if entry.reason_code == "GOAL_EVIDENCE_SUBJECT_UNVERIFIED":
                detail = (
                    "尚未核实资料与所问主体的对应关系，业务日期尚未审核，"
                    "无法确认所问时点的实际情况。请指定能核验主体全称和日期的文档"
                )
            if entry.reason_code in {
                "GOAL_EVIDENCE_SUBJECT_UNVERIFIED",
                "DOCUMENT_BUSINESS_DATE_UNKNOWN",
            }:
                detail += "。若要核实总数，请提供注明截至日期、覆盖全部统计范围并逐项列明实际状态的完整清单"
        if entry.period_coverage is not None:
            detail = lf_period_coverage_message(entry.period_coverage).removesuffix("。")
        if len(status.entries) == 1:
            return f"{detail}。"
        lines.append(f"{entry.ordinal}. {detail}。")
    return "\n".join(lines)


def _goal_unexecuted_status_message(
    compilation: GoalExecutionPlanCompilationV1,
    route,
    grant,
) -> str:
    """Explain a sealed plan with no executable nodes, without inventing Evidence."""
    compilation = GoalExecutionPlanCompilationV1.model_validate(compilation.model_dump(mode="json"))
    resolution = compilation.resolution
    if (
        compilation.plan is not None
        or resolution.route_plan_hash != canonical_sha256(route)
        or (
            resolution.request_id,
            resolution.trace_id,
            resolution.actor_id,
            resolution.release_id,
            resolution.grant_hash,
        )
        != (grant.request_id, grant.trace_id, grant.actor_id, grant.release_id, grant.grant_hash)
        or tuple(
            (item.goal_id, item.requirement_id, item.ordinal) for item in compilation.decisions
        )
        != tuple((item.goal_id, item.requirement_id, item.ordinal) for item in route.goals)
        or route.unmapped_requirements != resolution.unmapped_requirements
    ):
        raise ValueError("GOAL_UNEXECUTED_STATUS_LINEAGE_MISMATCH")
    explanations = {
        "unavailable": "当前没有已批准的执行能力",
        "blocked": "依赖目标尚未完成",
        "needs_clarification": "缺少必要条件，需澄清",
        "analysis_only": "缺少已核验证据，无法分析",
        "delivery_only": "缺少已核验结果，无法交付",
    }
    from app.domain.query_routing.lf_metric_intent import analytical_metric_status

    goals = {item.goal_id: item for item in route.goals}
    items = []
    for item in compilation.decisions:
        goal = goals[item.goal_id]
        detail = explanations[item.disposition]
        if (
            item.disposition == "unavailable"
            and goal.goal_type in {"business.descriptive_analysis", "business.comparison"}
            and analytical_metric_status(goal.standalone_query) == "unapproved"
        ):
            detail = "已保留所请求的指标，但其业务口径尚未批准；未替换指标，也未执行查询"
        items.append((item.ordinal, detail))
    items.extend(
        (item.ordinal, unmapped_requirement_message(item.safe_reason_code))
        for item in route.unmapped_requirements
    )
    delivery = (
        "\n已保留交付要求："
        + "、".join(route.delivery_intent.export_formats)
        + "；本次未生成文件。"
        if route.delivery_intent.export_formats
        else ""
    )
    return (
        "本次请求尚未执行，逐项目标状态如下：\n"
        + "\n".join(f"{ordinal}. {detail}。" for ordinal, detail in sorted(items))
        + delivery
    )


def _safe_attachment_failure_reason_codes(exc: Exception) -> tuple[str, ...]:
    """Return only stable, payload-free nested attachment failure codes."""
    from app.application.analysis.attachment_semantic_failures import (
        attachment_failure_reason_codes,
    )

    return attachment_failure_reason_codes(exc)


@dataclass(frozen=True)
class _AttachmentFailureProjection:
    terminal_stage: Literal[
        "routing", "authorization", "execution", "evidence", "analysis", "delivery"
    ]
    execution_invoked: bool
    retrieval_invoked: bool


def _safe_attachment_failure_projection(exc: Exception) -> _AttachmentFailureProjection:
    """Read only the typed, internal failure projection; never infer from text."""

    allowed_stages = {
        "routing",
        "authorization",
        "execution",
        "evidence",
        "analysis",
        "delivery",
    }
    terminal_stage = getattr(exc, "terminal_stage", None)
    if terminal_stage not in allowed_stages:
        terminal_stage = "execution"
    execution_invoked = getattr(exc, "execution_invoked", False)
    retrieval_invoked = getattr(exc, "retrieval_invoked", False)
    if not isinstance(execution_invoked, bool):
        execution_invoked = False
    if not isinstance(retrieval_invoked, bool):
        retrieval_invoked = False
    if retrieval_invoked and not execution_invoked:
        retrieval_invoked = False
    return _AttachmentFailureProjection(
        terminal_stage=terminal_stage,
        execution_invoked=execution_invoked,
        retrieval_invoked=retrieval_invoked,
    )


async def _capture_replay_snapshot(
    service: ReplayCaptureService | None,
    context: ReplayCaptureContext | None,
    *,
    request_id: str,
    route_ref: str,
    effective_query: str,
    selected_history: list[Any],
    context_packet: ContextPacket | None,
    release_id: str | None,
    query_envelope: QueryEnvelope | None,
) -> ReplaySnapshotMetadata | None:
    if service is None or context is None:
        return None
    turns = [
        ReplayTurn(role=role, content=str(turn.content))
        for turn in selected_history
        if (role := str(turn.role)) in {"user", "assistant"} and str(turn.content)
    ]
    source = ReplayCaptureInput(
        effective_query=effective_query,
        selected_history=turns,
        route_ref=route_ref,
        context_packet_ref=(
            context_packet.context_packet_id if context_packet is not None else None
        ),
        release_id=release_id,
        query_envelope=query_envelope,
    )
    return await anyio.to_thread.run_sync(
        lambda: service.capture(
            source,
            request_id=request_id,
            trace_id=request_id,
            context=context,
        )
    )


def _record_replay_lineage(
    recorder: TraceLineageRecorder,
    metadata: ReplaySnapshotMetadata | None,
) -> None:
    if metadata is None:
        return
    _record_lineage(
        recorder,
        "replay.snapshot.created",
        LineageProjection(
            schema="replay_snapshot",
            version=metadata.schema_version,
            hash=metadata.content_hash,
            ref=metadata.snapshot_ref,
            count=_retention_days(metadata),
            reason="RESTRICTED_REPLAY_CAPTURED",
        ),
    )


def _retention_days(metadata: ReplaySnapshotMetadata) -> int:
    created = datetime.fromisoformat(metadata.created_at)
    expires = datetime.fromisoformat(metadata.expires_at)
    return max(0, (expires - created).days)


def _answer_strategy_config() -> Mapping[str, Any]:
    try:
        return get_app_config().answer_strategy
    except Exception:
        return {}


def _generation_config() -> Mapping[str, Any]:
    try:
        return get_app_config().generation
    except Exception:
        return {}


def _memory_rounds(config: Mapping[str, Any]) -> int:
    value = config.get("max_effective_turns", 5)
    if isinstance(value, bool):
        return 5
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return 5
    return parsed if parsed > 0 else 5


def _memory_token_budget(config: Mapping[str, Any]) -> int:
    value = config.get("max_memory_tokens", 4000)
    if isinstance(value, bool):
        return 4000
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return 4000
    return parsed if parsed > 0 else 4000


def _start_span() -> tuple[float, str]:
    return time.monotonic(), utc_now_iso()


def _finish_span(
    sink: ObservabilitySink,
    *,
    request_id: str,
    name: str,
    start_ts: str,
    started: float,
    attributes: dict[str, str | int | bool] | None = None,
    release_id: str | None = None,
    status: str = "ok",
) -> None:
    writer = getattr(sink, "record_span", None)
    if writer is None:
        return None
    try:
        writer(
            SpanRecord(
                trace_id=request_id,
                name=name,
                start_ts=start_ts,
                end_ts=utc_now_iso(),
                duration_ms=max(int((time.monotonic() - started) * 1000), 0),
                status=status,
                attributes=attributes or {},
                release_id=release_id,
            )
        )
    except Exception:
        return None


def _save_evidence_after_done(
    evidence_store: Any | None,
    *,
    request_id: str,
    release_id: str | None,
    kb_id: str | None,
    standalone_query: str,
    query_log: _QueryLogState,
) -> None:
    if evidence_store is None or not query_log.citation_items:
        return None
    source_types = {item.source_type for item in query_log.citation_items}
    if source_types.isdisjoint({"chunk", "table_fact"}):
        return None
    try:
        evidence_store.save(
            request_id=request_id,
            release_id=release_id,
            kb_id=kb_id,
            standalone_query=standalone_query,
            items=[item.model_dump(mode="json") for item in query_log.citation_items],
            answer_text="".join(query_log.answer_parts),
        )
    except Exception:
        return None


def _route_flags(decision: RouteDecision, request: ChatRequest) -> dict[str, Any]:
    flags: dict[str, Any] = {"reason_codes": list(decision.reason_codes)}
    if request.kb_id:
        flags["kb_id"] = request.kb_id
    return flags


async def _run_doc_answer(
    resolution: ContextResolution,
    request: ChatRequest,
    *,
    answer_service: AnswerService | None,
    sub_queries: list[str] | None = None,
    query_log: _QueryLogState | None = None,
    query_class: QueryClass,
    query_type: str = "unknown",
    generator: Any | None = None,
    span_sink: Any | None = None,
    request_id: str = "",
    release_id: str | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
    capability_result_observer: Any | None = None,
    context_assembly_enabled: bool | None = None,
    observe_context_assembly: bool = False,
    document_primary_consumer: Callable[[EvidencePack, int], DocumentRagPrimaryResult],
    delivery_view_consumer: Callable[[AnswerViewModelV1], None] | None = None,
) -> AsyncIterator[BaseModel]:
    if answer_service is None:
        raise RuntimeError("answer service is not configured")
    queries = [q for q in (sub_queries or [resolution.standalone_query]) if q.strip()]
    if not queries:
        queries = [resolution.standalone_query]
    company = resolution.entities.get("company")

    span_started, span_start_ts = _start_span()
    retrieval_started = time.monotonic()
    try:
        results = []
        for query in queries:
            capability_started = time.monotonic()
            result = await anyio.to_thread.run_sync(
                lambda: _stream_answer_from_service(
                    answer_service,
                    query,
                    request.kb_id or "",
                    company=company,
                    query_type=query_type,
                    period_start=period_start,
                    period_end=period_end,
                    context_assembly_enabled=context_assembly_enabled,
                    observe_context_assembly=observe_context_assembly,
                    current_query=request.message,
                )
            )
            await anyio.lowlevel.checkpoint()
            results.append(result)
            if capability_result_observer is not None:
                capability_result_observer(
                    "knowledge_search",
                    result.evidence,
                    int((time.monotonic() - capability_started) * 1000),
                )
    except Exception as exc:
        attributes: dict[str, Any] = {"status": "error"}
        if isinstance(exc, AuthorizedResourceRetrievalError):
            attributes.update(
                {
                    "failure_code": exc.code,
                    "failed_resource_count": exc.failed_resource_count,
                }
            )
        elif isinstance(exc, KnowledgeBaseRealtimeAccessDenied):
            attributes["failure_code"] = exc.code
            if query_log is not None:
                query_log.terminal_stage = "execution"
        _finish_span(
            span_sink,
            request_id=request_id,
            name="chat.retrieval",
            start_ts=span_start_ts,
            started=span_started,
            attributes=attributes,
            release_id=release_id,
            status="error",
        )
        raise
    total_table = sum(r.evidence.table_fact_hits for r in results)
    total_vector = sum(r.evidence.vector_hits for r in results)
    rerank_hits = sum(len(r.evidence.items) if r.evidence.reranked else 0 for r in results)
    all_refused = all(r.refused for r in results)
    diagnostic_attributes = _retrieval_diagnostic_attributes(
        [result.evidence for result in results]
    )
    _finish_span(
        span_sink,
        request_id=request_id,
        name="chat.retrieval",
        start_ts=span_start_ts,
        started=span_started,
        attributes={
            "table_fact_hits": total_table,
            "vector_hits": total_vector,
            "rerank_hits": rerank_hits,
            "refused": all_refused,
            "sub_questions": len(queries),
            **diagnostic_attributes,
        },
        release_id=release_id,
    )
    if query_log is not None:
        query_log.refused = all_refused
        _observe_retrieval_diagnostics(query_log, [result.evidence for result in results])

    primary_result = await anyio.to_thread.run_sync(
        document_primary_consumer,
        _merge_document_evidence(
            resolution.standalone_query,
            [result.evidence for result in results],
        ),
        int((time.monotonic() - retrieval_started) * 1000),
    )
    await anyio.lowlevel.checkpoint()
    if delivery_view_consumer is not None:
        await anyio.to_thread.run_sync(delivery_view_consumer, primary_result.view_model)
        await anyio.lowlevel.checkpoint()

    yield RetrievalEvent(
        planner="table_fact_first_vector_fallback",
        table_fact_hits=total_table,
        vector_hits=total_vector,
        rerank_hits=rerank_hits,
        resource_selection=_resource_selection_trace(results),
    )

    if query_log is not None:
        query_log.answer_strategy = "governed_document_primary_v1"
        query_log.refused = primary_result.view_model.status == "refused"
    if getattr(getattr(primary_result, "view_model", None), "status", None) == "partial":
        yield WarningEvent(
            code="document_answer_partial",
            message="本次知识问答仅完成部分内容，请查看结果中的限制说明。",
        )
    yield AnswerDeltaEvent(content=primary_result.compatibility_text)
    yield CitationsEvent(
        items=[_project_primary_citation(item) for item in primary_result.citations]
    )


def _project_primary_citation(item: Any) -> CitationItem:
    """Map a domain Delivery citation to the unchanged chat SSE contract."""

    return CitationItem(
        citation_id=item.citation_id,
        source_type=item.source_type,
        file_id=item.file_id,
        file_name=item.file_name,
        page=item.page,
        table_id=item.table_id,
        score=item.score,
        source_span=item.source_span,
        preview_text=item.preview_text,
        shipment_number=getattr(item, "shipment_number", None),
    )


_COUNT_INTENT_RE = re.compile(r"(多少种|多少款|几种|几款)")
_SPEC_COLUMN_RE = re.compile(r"规格")
_GRADE_COLUMN_RE = re.compile(r"牌号")


def _model_grade_answer(query: str, items: Any) -> str | None:
    """Deterministic, complete 型号→牌号/规格 answer as a markdown table (rendered as a
    real table on the client). Returns None when the evidence has no parseable
    型号, so callers fall back to the generator/extractive path."""

    groups = _group_models_and_fields(items)
    if not groups:
        return None
    wants_specs = bool(_SPEC_COLUMN_RE.search(query))
    wants_grades = bool(_GRADE_COLUMN_RE.search(query))
    has_specs = any(fields["规格"] for fields in groups.values())
    has_grades = any(fields["牌号"] for fields in groups.values())
    columns = ["型号"]
    if wants_grades and has_grades:
        columns.append("牌号")
    if wants_specs and has_specs:
        columns.append("规格")
    if len(columns) == 1 and has_grades:
        columns.append("牌号")
    rows = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for model, fields in groups.items():
        values = [model]
        if "牌号" in columns:
            values.append("、".join(fields["牌号"]) if fields["牌号"] else "-")
        if "规格" in columns:
            values.append("、".join(fields["规格"]) if fields["规格"] else "-")
        rows.append("| " + " | ".join(values) + " |")
    label = "及对应规格" if "规格" in columns and "牌号" not in columns else "及对应牌号"
    if "规格" in columns and "牌号" in columns:
        label = "及对应牌号、规格"
    if _COUNT_INTENT_RE.search(query):
        subject = f"共 {len(groups)} 种型号，型号{label}如下："
    else:
        subject = f"型号{label}如下："
    company = _company_from_items(items)
    lead = f"{company}{subject}" if company else subject
    return f"{lead}\n\n" + "\n".join(rows)


def _summary_export_answer(query: str, items: Any, *, preview_rows: int = 20) -> str:
    table_items = [item for item in items if getattr(item, "source_type", "") == "table_fact"]
    groups = _group_models_and_fields(table_items)
    company = _company_from_items(table_items)
    preview_limit = max(int(preview_rows), 1)
    preview_items = table_items[:preview_limit]
    preview_groups = _group_models_and_fields(preview_items)
    preview_answer = _model_grade_answer(query, preview_items)
    preview_table = preview_answer.partition("\n\n")[2] if preview_answer else ""
    lead = (
        f"{company}相关结构化记录共 {len(table_items)} 条，覆盖 {len(groups)} 个型号。"
        f"以下为前 {len(preview_groups)} 行预览："
    )
    parts = [lead]
    if preview_table:
        parts.extend(["", preview_table])
    parts.extend(["", "结果较多，以上仅为预览；完整结果请使用管理台导出功能获取。"])
    return "\n".join(parts)


async def _run_map_reduce_answer(
    query: str,
    items: list[Any],
    generator: Any | None,
    *,
    config: MapReduceConfig,
    current_query: str | None = None,
) -> MapReduceResult:
    empty_pack = EvidencePack(query=query, items=[])

    def execute() -> MapReduceResult:
        def generate(prompt: str) -> str:
            if generator is None:
                raise RuntimeError("map-reduce generator is not configured")
            max_tokens = (
                config.map_max_output_tokens
                if prompt.startswith("[MAP]")
                else config.reduce_max_output_tokens
            )
            return str(
                generator.generate(
                    prompt,
                    empty_pack,
                    max_tokens=max_tokens,
                    usage_sink=None,
                )
            )

        return run_map_reduce(query, items, generate, config=config, current_query=current_query)

    return await anyio.to_thread.run_sync(execute)


def _map_reduce_config(config: Mapping[str, Any]) -> MapReduceConfig:
    generation = _generation_config()
    return MapReduceConfig(
        map_token_budget=_positive_config_int(config.get("map_token_budget"), 2048),
        reduce_token_budget=_positive_config_int(
            config.get("reduce_token_budget"),
            4096,
        ),
        map_max_output_tokens=_positive_config_int(
            config.get("map_max_output_tokens"),
            512,
        ),
        reduce_max_output_tokens=_positive_config_int(
            config.get("reduce_max_output_tokens"),
            _positive_config_int(generation.get("long_answer_max_tokens"), 8192),
        ),
    )


def _positive_config_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return parsed if parsed > 0 else default


def _company_from_items(items: Any) -> str:
    for item in items:
        if getattr(item, "source_type", "") != "table_fact":
            continue
        head = str(getattr(item, "text", "")).split(";")[0].strip()
        if head and "=" not in head:
            return head
    return ""


def _parse_kv_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for part in text.split(";"):
        if "=" in part:
            key, _, value = part.partition("=")
            fields[key.strip()] = value.strip()
    return fields


def _group_models_and_fields(items: Any) -> dict[str, dict[str, list[str]]]:
    """Group table-fact evidence by 型号 and collect distinct 牌号/规格."""

    groups: dict[str, dict[str, list[str]]] = {}
    for item in items:
        if getattr(item, "source_type", "") != "table_fact":
            continue
        fields = _parse_kv_fields(str(getattr(item, "text", "")))
        model = fields.get("型号")
        if not model:
            continue
        entry = groups.setdefault(model, {"牌号": [], "规格": []})
        for key in ("牌号", "规格"):
            value = fields.get(key)
            if value and value not in entry[key]:
                entry[key].append(value)
    return groups


async def _decompose_if_multi(decomposer: QuestionDecomposer | None, query: str) -> list[str]:
    """Split a compound turn into standalone sub-questions (doc route only).

    Deterministic gate first (`looks_multi_question`) so simple turns never pay
    for an LLM call; the decomposer runs in a thread since GLM I/O is blocking.
    Any failure degrades to the single-question path."""

    # Exact identifiers are governed lexical anchors. Splitting the query can
    # drop that anchor from one or every model-produced sub-question, turning
    # an exact lookup into an unrelated semantic-neighbour search.
    if extract_identifiers(query):
        return [query]
    # A 型号/牌号 enumeration is answered wholesale by one aggregated table, so
    # splitting "…型号…，…牌号…" would only duplicate the same table twice.
    if _wants_model_grade_enumeration(query):
        return [query]
    if decomposer is None or not looks_multi_question(query):
        return [query]
    try:
        sub_queries = await anyio.to_thread.run_sync(decomposer.decompose, query)
    except Exception:
        return [query]
    cleaned = [str(item).strip() for item in sub_queries if str(item).strip()]
    return cleaned if len(cleaned) > 1 else [query]


async def _run_db_answer(
    query: str,
    *,
    db_service: DbService | None,
    request_id: str = "",
    query_log: _QueryLogState | None = None,
    role: str | None = None,
    span_sink: Any | None = None,
    release_id: str | None = None,
    capability_result_observer: Any | None = None,
) -> AsyncIterator[BaseModel]:
    if db_service is None:
        raise RuntimeError("db service is not configured")
    span_started, span_start_ts = _start_span()
    try:
        result = await anyio.to_thread.run_sync(
            lambda: db_service.query(query, role=role, request_id=request_id or None)
        )
        # Keep the worker slot until bounded I/O completes, then honor pending
        # cancellation before publishing results or starting another capability.
        await anyio.lowlevel.checkpoint()
    except Exception:
        _finish_span(
            span_sink,
            request_id=request_id,
            name="db.query",
            start_ts=span_start_ts,
            started=span_started,
            attributes={"status": "error"},
            release_id=release_id,
            status="error",
        )
        raise
    _finish_span(
        span_sink,
        request_id=request_id,
        name="db.query",
        start_ts=span_start_ts,
        started=span_started,
        attributes={
            "row_count": len(result.rows),
            "warning_count": len(result.warnings),
        },
        release_id=release_id,
    )
    if capability_result_observer is not None:
        capability_result_observer(
            "business_lookup",
            result,
            int((time.monotonic() - span_started) * 1000),
        )
    if query_log is not None:
        query_log.db_query_id = str(result.query_meta.get("query_id") or "") or None
        query_log.refused = bool(result.warnings or not result.rows)
    if result.rows:
        yield _table_event_from_db(result)
    async for chunk in _stream_text(_db_answer_text(result)):
        yield AnswerDeltaEvent(content=chunk)
    yield CitationsEvent(items=citation_items_from_db_result(result))


async def _run_hybrid_answer(
    resolution: ContextResolution,
    request: ChatRequest,
    *,
    answer_service: AnswerService | None,
    db_service: DbService | None,
    request_id: str = "",
    query_log: _QueryLogState | None = None,
    query_class: QueryClass,
    query_type: str = "unknown",
    generator: Any | None = None,
    role: str | None = None,
    span_sink: Any | None = None,
    release_id: str | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
    capability_result_observer: Any | None = None,
    context_assembly_enabled: bool | None = None,
    observe_context_assembly: bool = False,
) -> AsyncIterator[BaseModel]:
    if answer_service is None:
        raise RuntimeError("answer service is not configured")
    if db_service is None:
        raise RuntimeError("db service is not configured")

    span_started, span_start_ts = _start_span()
    try:
        doc_result = await anyio.to_thread.run_sync(
            lambda: _stream_answer_from_service(
                answer_service,
                resolution.standalone_query,
                request.kb_id or "",
                company=resolution.entities.get("company"),
                query_type=query_type,
                period_start=period_start,
                period_end=period_end,
                context_assembly_enabled=context_assembly_enabled,
                observe_context_assembly=observe_context_assembly,
                current_query=request.message,
            )
        )
        await anyio.lowlevel.checkpoint()
    except Exception:
        _finish_span(
            span_sink,
            request_id=request_id,
            name="chat.retrieval",
            start_ts=span_start_ts,
            started=span_started,
            attributes={"status": "error"},
            release_id=release_id,
            status="error",
        )
        raise
    _finish_span(
        span_sink,
        request_id=request_id,
        name="chat.retrieval",
        start_ts=span_start_ts,
        started=span_started,
        attributes={
            "table_fact_hits": doc_result.evidence.table_fact_hits,
            "vector_hits": doc_result.evidence.vector_hits,
            "rerank_hits": len(doc_result.evidence.items) if doc_result.evidence.reranked else 0,
            "refused": doc_result.refused,
            **_retrieval_diagnostic_attributes([doc_result.evidence]),
        },
        release_id=release_id,
    )
    if capability_result_observer is not None:
        capability_result_observer(
            "knowledge_search",
            doc_result.evidence,
            int((time.monotonic() - span_started) * 1000),
        )

    span_started, span_start_ts = _start_span()
    try:
        db_result = await anyio.to_thread.run_sync(
            lambda: db_service.query(
                resolution.standalone_query,
                role=role,
                request_id=request_id or None,
            )
        )
        await anyio.lowlevel.checkpoint()
    except Exception:
        _finish_span(
            span_sink,
            request_id=request_id,
            name="db.query",
            start_ts=span_start_ts,
            started=span_started,
            attributes={"status": "error"},
            release_id=release_id,
            status="error",
        )
        raise
    _finish_span(
        span_sink,
        request_id=request_id,
        name="db.query",
        start_ts=span_start_ts,
        started=span_started,
        attributes={
            "row_count": len(db_result.rows),
            "warning_count": len(db_result.warnings),
        },
        release_id=release_id,
    )
    if capability_result_observer is not None:
        capability_result_observer(
            "business_lookup",
            db_result,
            int((time.monotonic() - span_started) * 1000),
        )
    if query_log is not None:
        query_log.refused = doc_result.refused and bool(db_result.warnings or not db_result.rows)
        query_log.db_query_id = str(db_result.query_meta.get("query_id") or "") or None
        _observe_retrieval_diagnostics(query_log, [doc_result.evidence])

    strategy = decide_answer_strategy(
        query_class,
        doc_result.evidence.items,
        config=_answer_strategy_config(),
    )
    map_result: MapReduceResult | None = None
    if strategy.strategy == "map_reduce" and not doc_result.refused:
        map_result = await _run_map_reduce_answer(
            resolution.standalone_query,
            doc_result.evidence.items,
            generator or getattr(answer_service, "_generator", None),
            config=_map_reduce_config(_answer_strategy_config()),
            current_query=request.message,
        )
    if query_log is not None and map_result is not None:
        query_log.map_groups += map_result.map_groups
        query_log.map_partials += map_result.partials
        query_log.answer_strategy = "map_reduce_degraded" if map_result.degraded else "map_reduce"
    elif query_log is not None:
        query_log.answer_strategy = strategy.strategy

    yield _retrieval_event_from_answer(doc_result)
    if db_result.rows:
        yield _table_event_from_db(db_result)

    structured_answer = None
    if not doc_result.refused:
        structured_answer = render_structured_answer(
            resolution.standalone_query,
            doc_result.evidence.items,
        )
    if map_result is not None and not map_result.degraded:
        yield AnswerDeltaEvent(content=map_result.text)
    elif structured_answer is not None:
        yield AnswerDeltaEvent(content=structured_answer.text)
        if query_log is not None:
            query_log.answer_strategy = structured_answer.strategy_id
    elif strategy.strategy == "summary_export" and not doc_result.refused:
        yield AnswerDeltaEvent(
            content=_summary_export_answer(
                resolution.standalone_query,
                doc_result.evidence.items,
            )
        )
    else:
        async with aclosing(_answer_events_from_chunks(doc_result.chunks)) as events:
            async for event in events:
                yield event
    _observe_answer_usage(query_log, doc_result)
    _observe_context_assembly_result(query_log, doc_result)
    if query_log is not None:
        _observe_retrieval_diagnostics(query_log, [doc_result.evidence])
    async for chunk in _stream_text(_db_answer_text(db_result)):
        yield AnswerDeltaEvent(content=chunk)

    citations = (
        [] if doc_result.refused else citation_items_from_evidence(doc_result.evidence.items)
    )
    citations.extend(citation_items_from_db_result(db_result))
    yield CitationsEvent(items=citations)


async def _answer_events_from_chunks(chunks: Any) -> AsyncIterator[AnswerDeltaEvent]:
    iterator = iter(chunks)
    try:
        # Use the installed transport helper and its bounded AnyIO worker pool.
        # A synchronous provider's next() may perform network I/O.
        async for chunk in iterate_in_threadpool(iterator):
            await anyio.lowlevel.checkpoint()
            if chunk:
                yield AnswerDeltaEvent(content=str(chunk))
    finally:
        close = getattr(iterator, "close", None)
        if callable(close):
            with anyio.CancelScope(shield=True):
                try:
                    await anyio.to_thread.run_sync(close)
                except Exception:
                    logger.warning("answer stream cleanup failed")


def _stream_answer_from_service(
    answer_service: Any,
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
) -> AnswerStream:
    stream_answer = getattr(answer_service, "stream_answer", None)
    if callable(stream_answer):
        try:
            return stream_answer(
                query,
                kb_id,
                company=company,
                query_type=query_type,
                period_start=period_start,
                period_end=period_end,
                context_assembly_enabled=context_assembly_enabled,
                observe_context_assembly=observe_context_assembly,
                **({"current_query": current_query} if current_query else {}),
            )
        except TypeError:
            try:
                return stream_answer(
                    query,
                    kb_id,
                    company=company,
                    query_type=query_type,
                    period_start=period_start,
                    period_end=period_end,
                )
            except TypeError:
                try:
                    return stream_answer(
                        query,
                        kb_id,
                        company=company,
                        query_type=query_type,
                    )
                except TypeError:
                    return stream_answer(query, kb_id, company=company)
    try:
        result = answer_service.answer(
            query,
            kb_id,
            company=company,
            query_type=query_type,
            period_start=period_start,
            period_end=period_end,
            context_assembly_enabled=context_assembly_enabled,
            observe_context_assembly=observe_context_assembly,
            **({"current_query": current_query} if current_query else {}),
        )
    except TypeError:
        try:
            result = answer_service.answer(
                query,
                kb_id,
                company=company,
                query_type=query_type,
                period_start=period_start,
                period_end=period_end,
            )
        except TypeError:
            try:
                result = answer_service.answer(
                    query,
                    kb_id,
                    company=company,
                    query_type=query_type,
                )
            except TypeError:
                result = answer_service.answer(query, kb_id, company=company)
    return AnswerStream(
        evidence=result.evidence,
        chunks=iter([_wire_answer(result)]),
        refused=result.refused,
        max_output_tokens=getattr(result, "max_output_tokens", 0),
        usage=getattr(result, "usage", {}),
        context_assembly_plan=getattr(result, "context_assembly_plan", None),
        context_assembly_applied=getattr(result, "context_assembly_applied", False),
        context_assembly_fallback_reason=getattr(
            result,
            "context_assembly_fallback_reason",
            "",
        ),
    )


def _retrieval_event_from_answer(result: AnswerResult | AnswerStream) -> RetrievalEvent:
    return RetrievalEvent(
        planner="table_fact_first_vector_fallback",
        table_fact_hits=result.evidence.table_fact_hits,
        vector_hits=result.evidence.vector_hits,
        rerank_hits=len(result.evidence.items) if result.evidence.reranked else 0,
        resource_selection=_resource_selection_trace([result]),
    )


def _resource_selection_trace(
    results: list[AnswerResult | AnswerStream],
) -> ResourceSelectionTrace | None:
    decision = next(
        (
            result.resource_routing_decision
            for result in results
            if result.resource_routing_decision is not None
        ),
        None,
    )
    if decision is None:
        return None
    plan = decision.plan
    searched = _ordered_unique(
        resource_id for result in results for resource_id in result.evidence.searched_resource_ids
    )
    hits = _ordered_unique(
        resource_id for result in results for resource_id in result.evidence.hit_resource_ids
    )
    failed = _ordered_unique(
        resource_id for result in results for resource_id in result.evidence.failed_resource_ids
    )
    return ResourceSelectionTrace(
        selection_mode=decision.selection_mode,
        strategy=plan.strategy,
        outcome=plan.outcome,
        selector_version=plan.selector_version,
        catalog_hash=plan.catalog_hash,
        hard_scope_applied=plan.hard_scope_applied,
        candidate_count=len(plan.eligible_resource_ids),
        selected_count=len(plan.selected_resource_ids),
        max_selected=plan.max_selected,
        selected_resources=[
            SelectedResourceMeta(resource_id=resource_id, name=name)
            for resource_id, name in zip(
                plan.selected_resource_ids,
                decision.selected_resource_names,
                strict=False,
            )
        ],
        searched_resource_ids=searched,
        hit_resource_ids=hits,
        failed_resource_ids=failed,
        reason_codes=list(plan.reason_codes),
        duration_ms=decision.duration_ms,
    )


def _ordered_unique(values: Any) -> list[str]:
    return list(dict.fromkeys(str(value) for value in values))


def _merge_document_evidence(
    query: str,
    packs: list[EvidencePack],
) -> EvidencePack:
    """Merge sub-question results without source access or provenance loss."""

    if len(packs) == 1:
        return packs[0]
    items = []
    seen: set[str] = set()
    for pack in packs:
        for item in pack.items:
            fingerprint = canonical_sha256(
                {
                    "kb_id": item.kb_id,
                    "file_id": item.file_id,
                    "page": item.page,
                    "sheet_name": item.sheet_name,
                    "table_id": item.table_id,
                    "row_id": item.row_id,
                    "source_span": item.source_span,
                    "text": item.text,
                    "source_type": item.source_type,
                    "index_version": item.index_version,
                    "knowledge_base_lineage": (
                        item.knowledge_base_lineage.model_dump(mode="json")
                        if item.knowledge_base_lineage is not None
                        else None
                    ),
                }
            )
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            items.append(item)
    versions = {
        str(pack.index_version)
        for pack in packs
        if pack.index_version is not None and str(pack.index_version).strip()
    }
    failed_resource_ids = _ordered_unique(
        resource_id for pack in packs for resource_id in pack.failed_resource_ids
    )
    # Known IDs are counted once across sub-questions. Count-only legacy packs
    # retain their explicit limitations without exposing inaccessible names.
    unavailable_source_count = min(
        10,
        len(failed_resource_ids)
        + sum(
            max(0, pack.unavailable_source_count - len(set(pack.failed_resource_ids)))
            for pack in packs
        ),
    )
    return EvidencePack(
        query=query,
        index_version=(next(iter(versions)) if len(versions) == 1 else None),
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
        context_dropped_count=sum(pack.context_dropped_count for pack in packs),
        context_tokens=sum(pack.context_tokens for pack in packs),
        context_selection_mode="multi_question",
        candidate_source_count=sum(pack.candidate_source_count for pack in packs),
        selected_source_count=len({(item.kb_id, item.file_id) for item in items}),
        max_chunks_per_source=max(
            (pack.max_chunks_per_source for pack in packs),
            default=0,
        ),
        embedding_fingerprint=next(
            (pack.embedding_fingerprint for pack in packs if pack.embedding_fingerprint),
            "",
        ),
        searched_resource_ids=_ordered_unique(
            resource_id for pack in packs for resource_id in pack.searched_resource_ids
        ),
        hit_resource_ids=_ordered_unique(
            resource_id for pack in packs for resource_id in pack.hit_resource_ids
        ),
        failed_resource_ids=failed_resource_ids,
        partial_result=unavailable_source_count > 0,
        unavailable_source_count=unavailable_source_count,
    )


def _wire_answer(result: AnswerResult) -> str:
    return _REFUSAL_TEXT if result.refused else result.answer


def _db_answer_text(result: DbResultDTO) -> str:
    if result.missing_fields:
        return f"未包含字段：{'、'.join(result.missing_fields)}。"
    if "db_slot_not_configured" in result.warnings:
        return "数据库连接未配置，暂时无法查询。"
    if "access_denied" in result.warnings:
        return "当前权限不允许执行该查询。"
    if "query_not_registered" in result.warnings:
        return "已识别查询条件，但当前数据源尚未配置对应查询能力。"
    if "no_db_slots" in result.warnings:
        return _DB_NO_SLOT_TEXT
    if "driver_waybill_lookup_disabled" in result.warnings:
        return "司机运单查询能力尚未启用。"
    # Executor/connection failures (oracle_execution_failed / mysql_execution_failed /
    # executor_failure) must NOT masquerade as an empty result — "未查到匹配记录"
    # told the user the order doesn't exist when the DB was simply unreachable
    # (2026-07-09 screenshot; audit rows carried outcome=error all along).
    if _has_network_failure(result.warnings):
        return _DB_NETWORK_FAILED_TEXT
    if _has_execution_failure(result.warnings):
        return _DB_EXEC_FAILED_TEXT
    if not result.rows:
        return _DB_NO_ROWS_TEXT
    return f"查到 {len(result.rows)} 条记录。"


def _has_network_failure(warnings: list[str]) -> bool:
    return any(warning.endswith("network_unreachable") for warning in warnings)


def _has_execution_failure(warnings: list[str]) -> bool:
    return any(
        warning == "executor_failure" or warning.endswith("execution_failed")
        for warning in warnings
    )


def _table_event_from_db(
    result: DbResultDTO, *, presentation_enabled: bool | None = None
) -> TableEvent:
    enabled = (
        get_settings().flags.table_presentation_v1
        if presentation_enabled is None
        else presentation_enabled
    )
    if enabled:
        presented = present_db_result(result)
        return TableEvent(
            columns=presented.columns,
            rows=presented.rows,
            table_name=presented.title or str(result.query_meta.get("query_type") or "db_result"),
            presentation=TablePresentationMeta(),
            source=_table_source_from_db(result),
        )
    return TableEvent(
        columns=result.columns,
        rows=result.rows,
        table_name=str(result.query_meta.get("query_type") or "db_result"),
        source=_table_source_from_db(result),
    )


def _table_source_from_db(result: DbResultDTO) -> TableSourceMeta | None:
    db_slot = str(result.query_meta.get("db_slot") or "").strip()
    if not db_slot:
        return None
    source_name = str(result.query_meta.get("source_name") or db_slot).strip()
    return TableSourceMeta(
        source_kind="database",
        source_profile="production",
        source_id=db_slot,
        source_name=source_name,
    )


async def run_chat(
    request: ChatRequest,
    *,
    answer_service: AnswerService | None = None,
    db_service: DbService | None = None,
    observability_sink: ObservabilitySink | None = None,
    role: str | None = None,
    generator: Any | None = None,
    question_decomposer: QuestionDecomposer | None = None,
    query_rewriter: QueryRewriter | None = None,
    release_id: str | None = None,
    evidence_store: Any | None = None,
    badcase_store: Any | None = None,
) -> ChatResponse:
    return await chat_response_from_stream(
        run_chat_stream(
            request,
            answer_service=answer_service,
            db_service=db_service,
            observability_sink=observability_sink,
            role=role,
            generator=generator,
            question_decomposer=question_decomposer,
            query_rewriter=query_rewriter,
            release_id=release_id,
            evidence_store=evidence_store,
            badcase_store=badcase_store,
            emit_retrieval_progress=False,
        )
    )


class ChatStreamError(Exception):
    """A buffered response must preserve the same terminal error as SSE."""

    def __init__(self, event: ErrorEvent, request_id: str):
        self.event, self.request_id = event, request_id
        super().__init__(event.code)


async def chat_response_from_stream(events: AsyncIterator[BaseModel]) -> ChatResponse:
    from app.schemas.events import OfficeSkillRunEventV1

    answer_parts: list[str] = []
    office_skill_run = None
    citations = []
    table = None
    route = ""
    request_id = ""
    clarification = None
    error = None
    async for event in events:
        if isinstance(event, AnswerDeltaEvent):
            answer_parts.append(event.content)
        elif isinstance(event, RouteEvent):
            route = event.route
            clarification = event.clarification
        elif isinstance(event, TableEvent):
            table = event.model_dump(mode="json")
        elif isinstance(event, CitationsEvent):
            citations = event.items
        elif isinstance(event, OfficeSkillRunEventV1):
            office_skill_run = event
        elif isinstance(event, DoneEvent):
            request_id = event.request_id
        elif isinstance(event, ErrorEvent):
            error = event
    if error is not None:
        # Consume Done first so memory and diagnostic wrappers finish.
        raise ChatStreamError(error, request_id)
    return ChatResponse(
        office_skill_run=office_skill_run,
        answer="".join(answer_parts),
        table=table,
        route=route,
        citations=citations,
        request_id=request_id,
        clarification=clarification,
    )
