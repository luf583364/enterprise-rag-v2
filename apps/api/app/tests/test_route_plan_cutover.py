from __future__ import annotations

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.application.orchestration.answer_service import AnswerResult
from app.application.conversation.chat_service import (
    _capture_system_terminal_badcase,
    run_chat_stream,
)
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
    LegacyExecutionIntentDenied,
)
from app.application.query_routing.route_plan_service import RoutePlanService, RoutePlanningResult
from app.application.model_access.model_runtime_stream import model_runtime_stream
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.targets import DestinationDenied
from app.domain.query_routing.route_plan import ClarificationRequest
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.observability.badcase import BadCaseStore
from app.domain.observability.badcase_review_link import BadCaseReviewInputV1
from app.domain.observability.models import QueryLogRecord
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
    RetrievalEvent,
    RouteEvent,
    StartEvent,
)
from app.tests.test_route_plan_fixtures import (
    NOW,
    _FakeGoalRouting,
    _clarification,
    _clarify,
    _env,
    _packet,
    _proceed,
    _validator,
)


class _FixedRoutePlanService:
    subject_clarification_enabled = False

    def __init__(self, result) -> None:
        self.result = result

    def plan(self, **_kwargs):
        return self.result


class _FailingRoutePlanService:
    def plan(self, **_kwargs):
        raise RuntimeError("shadow unavailable")


class _ExplodingAdapter:
    def adapt(self, **_kwargs):
        raise RuntimeError("adapter unavailable")


class _DenyingAdapter:
    def adapt(self, **_kwargs):
        raise LegacyExecutionIntentDenied("SCOPE_GRANT_ACTOR_MISMATCH")


class _CaptureSink:
    def __init__(self) -> None:
        self.spans = []
        self.queries = []

    def record_span(self, record) -> None:
        self.spans.append(record)

    def record_query(self, record) -> None:
        self.queries.append(record)

    def record_audit(self, _record) -> None:
        return None


class _AnswerService:
    def __init__(self) -> None:
        self.queries: list[str] = []
        self.periods: list[tuple[date | None, date | None]] = []

    def answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> AnswerResult:
        self.queries.append(query)
        self.periods.append((period_start, period_end))
        return AnswerResult(
            answer="governed answer",
            evidence=EvidencePack(
                query=query,
                items=[
                    EvidenceItem(
                        text="approved evidence",
                        score=0.9,
                        source_type="chunk",
                        kb_id=kb_id,
                        file_id="file-1",
                        source_span="page:1",
                    )
                ],
            ),
            refused=False,
        )


class _PrimaryRuntime:
    def run(self, _observation, **_kwargs):
        return SimpleNamespace(
            view_model=SimpleNamespace(status="ready"),
            compatibility_text="governed answer",
            citations=(),
        )


class _ForbiddenTool:
    def answer(self, *_args, **_kwargs):
        raise AssertionError("answer tool must not run")

    def query(self, *_args, **_kwargs):
        raise AssertionError("database tool must not run")

    def stream(self, *_args, **_kwargs):
        raise AssertionError("business tool must not run")


def test_adapter_requires_a_current_matching_grant() -> None:
    result = _planned_proceed()
    adapter = LegacyExecutionIntentAdapter(_validator(), clock=lambda: NOW)

    intent = adapter.adapt(plan=result.plan, grant=result.grant, envelope=_env("request-1"))

    assert intent.route == "doc"
    assert intent.grant_id == result.grant.grant_id
    assert intent.request_id == intent.trace_id == "request-1"
    assert intent.actor_id == "actor-1"
    assert intent.workspace == "knowledge"
    assert intent.release_id == "release-1"
    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_MISSING"):
        adapter.adapt(
            plan=result.plan,
            grant=None,
            envelope=_env("request-1"),
        )
    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_MISMATCH"):
        adapter.adapt(
            plan=result.plan,
            grant=result.grant.model_copy(update={"grant_id": "other-grant"}),
            envelope=_env("request-1"),
        )
    expired = LegacyExecutionIntentAdapter(
        _validator(),
        clock=lambda: NOW + timedelta(minutes=10),
    )
    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_EXPIRED"):
        expired.adapt(
            plan=result.plan,
            grant=result.grant,
            envelope=_env("request-1"),
        )
    rejected = _planned_reject()
    with pytest.raises(LegacyExecutionIntentDenied, match="ROUTE_PLAN_NOT_EXECUTABLE"):
        adapter.adapt(
            plan=rejected.plan,
            grant=rejected.grant,
            envelope=_env("request-1"),
        )


def test_main_cutover_uses_route_plan_execution_intent(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)

    def forbidden_legacy_route(*_args, **_kwargs):
        raise AssertionError("authoritative RoutePlan must not recompute the old route")

    monkeypatch.setattr(
        "app.application.conversation.chat_service.decide_route", forbidden_legacy_route
    )
    result = _planned_proceed()
    answers = _AnswerService()

    events = _collect(
        ChatRequest(message="ordinary wording without router keywords", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=answers,
        document_rag_primary_runtime=_PrimaryRuntime(),
    )

    route = next(event for event in events if isinstance(event, RouteEvent))
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert route.route == "doc"
    assert "ROUTE_PLAN_EXECUTION_ADAPTED" in route.reason
    assert answer.endswith("governed answer")
    assert answers.queries == ["ordinary wording without router keywords"]


def test_multi_goal_clarification_chat_never_invokes_legacy_execution(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    clarification = ClarificationRequest(
        clarification_id="clarification:multi",
        pending_route_state_ref="pending:multi",
        missing_requirements=("document_identity",),
        safe_question="请明确第 2 项所指的文档完整名称。",
        attempt=1,
        max_attempts=3,
        expires_at=NOW + timedelta(minutes=10),
        resume_token="x" * 32,
    )
    forbidden = _ForbiddenTool()
    events = _collect(
        ChatRequest(message="多目标提问", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(
            RoutePlanningResult(
                status="clarify",
                clarification=clarification,
                reason_codes=("PER_GOAL_DOCUMENT_IDENTITY_UNRESOLVED",),
            )
        ),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.clarification.pending_route_state_id == "pending:multi"
    assert _answer_text(events) == clarification.safe_question
    assert route.flags["execution_skipped"] is True


@pytest.mark.parametrize("outcome", ("full", "denied"))
def test_multi_goal_terminal_records_true_authorization_outcome(monkeypatch, outcome) -> None:
    _enable_shared_context(monkeypatch)
    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message="多目标提问", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(
            RoutePlanningResult(
                status="failed",
                authorization_outcome=outcome,
                reason_codes=(
                    "MULTI_GOAL_EXECUTION_NOT_ENABLED"
                    if outcome == "full"
                    else "MULTI_GOAL_AUTHORIZATION_DENIED",
                ),
            )
        ),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        answer_service=_ForbiddenTool(),
        observability_sink=sink,
    )
    assert (
        next(event for event in events if isinstance(event, RouteEvent)).flags["execution_skipped"]
        is True
    )
    if outcome == "full":
        assert "多目标执行尚未启用" in _answer_text(events)
    else:
        assert "部分目标未获授权" in _answer_text(events)
        assert "稍后重试" not in _answer_text(events)
    assert sink.queries[0].authorization_outcome == outcome


def test_main_cutover_passes_route_plan_time_scope_to_knowledge_answer(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    result = _planned_proceed()
    time_scope = "2026-07-22/2026-07-22"
    goal = result.plan.goals[0]
    requirement = goal.evidence_requirements[0].model_copy(update={"time_scope": time_scope})
    plan = result.plan.model_copy(
        update={
            "goals": (goal.model_copy(update={"evidence_requirements": (requirement,)}),),
            "scope": result.plan.scope.model_copy(
                update={
                    "scope_intent": result.plan.scope.scope_intent.model_copy(
                        update={"time_scope": time_scope}
                    )
                }
            ),
        }
    )
    answers = _AnswerService()

    _collect(
        ChatRequest(message="昨天的知识总结", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result.model_copy(update={"plan": plan})),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=answers,
    )

    assert answers.periods == [(date(2026, 7, 22), date(2026, 7, 22))]


def test_clarification_stops_before_any_data_tool(monkeypatch, tmp_path) -> None:
    _enable_shared_context(monkeypatch)
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_clarify()),
        validator=_validator(),
        clarification=_clarification(tmp_path),
        pending_enabled=True,
        clock=lambda: NOW,
    )
    result = service.plan(packet=_packet("analyse sales", "request-1"), envelope=_env("request-1"))
    forbidden = _ForbiddenTool()

    events = _collect(
        ChatRequest(message="analyse sales", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
    )

    route = next(event for event in events if isinstance(event, RouteEvent))
    retrieval = next(event for event in events if isinstance(event, RetrievalEvent))
    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    assert route.flags["route_plan_disposition"] == "clarify"
    assert route.flags["execution_skipped"] is True
    assert retrieval.planner == "route_plan_guard"
    assert retrieval.table_fact_hits == retrieval.vector_hits == 0
    assert route.clarification is not None
    assert route.clarification.pending_route_state_id == "pending-1"
    assert len(route.clarification.resume_token) >= 24
    assert route.clarification.expires_at.tzinfo is not None
    serialized_expiry = route.model_dump(mode="json")["clarification"]["expires_at"]
    assert serialized_expiry.endswith(("Z", "+00:00"))


def test_rejection_stops_before_any_data_tool_with_complete_terminal_sse(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_reject()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )
    result = service.plan(
        packet=_packet("restricted request", "request-1"),
        envelope=_env("request-1"),
    )
    forbidden = _ForbiddenTool()

    sink = _CaptureSink()
    badcases = BadCaseStore()
    events = _collect(
        ChatRequest(message="restricted request", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
        observability_sink=sink,
        badcase_store=badcases,
    )

    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    route = events[1]
    retrieval = events[2]
    assert route.flags["route_plan_disposition"] == "reject"
    assert route.flags["execution_skipped"] is True
    assert retrieval.table_fact_hits == retrieval.vector_hits == 0
    assert len(sink.queries) == 1
    terminal = sink.queries[0]
    assert terminal.disposition == "reject"
    assert terminal.terminal_stage == "authorization"
    assert terminal.authorization_outcome == "denied"
    assert terminal.execution_invoked is False
    assert terminal.retrieval_invoked is False
    # Ordinary policy denial is observable, but not an automatic Bad Case.
    assert badcases.list() == []


@pytest.mark.parametrize(
    "reason",
    (
        "CAPABILITY_NOT_AVAILABLE",
        "COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE",
        "GOAL_MAPPING_NOT_AVAILABLE",
        "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",
    ),
)
def test_unsupported_projects_to_non_retryable_capability_rejection(monkeypatch, reason) -> None:
    _enable_shared_context(monkeypatch)
    routed = _clarify().model_copy(
        update={
            "status": "reject",
            "handling_action": "unsupported",
            "reason_codes": (reason,),
            "missing_requirements": (),
        }
    )
    result = RoutePlanService(
        goal_routing=_FakeGoalRouting(routed),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("unsupported request", "request-1"), envelope=_env("request-1"))

    assert result.plan is not None
    assert result.plan.disposition == "reject"
    assert result.plan.rejection is not None
    assert result.plan.rejection.rejection_code == reason
    assert result.plan.rejection.safe_message_key == "route.capability.not_available"
    assert result.plan.rejection.retryable is False

    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message="unsupported request", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        observability_sink=sink,
    )
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert answer == "当前请求所需的能力尚未就绪，本次未执行。"
    assert events[1].terminal_stage == "routing"
    assert reason in events[1].flags["reason_codes"]
    assert isinstance(events[-1], DoneEvent)
    assert next(event for event in events if isinstance(event, CitationsEvent)).items == []
    assert sink.queries[0].authorization_outcome == "unavailable"
    assert sink.queries[0].terminal_stage == "routing"
    assert sink.queries[0].execution_invoked is False
    assert sink.queries[0].retrieval_invoked is False


@pytest.mark.parametrize(
    ("reason", "handling_action", "message"),
    [
        (
            "DATA_QUERY_RULE_FORBIDDEN",
            None,
            "当前账号没有这项数据查询规则的使用权限，请联系管理员核对来源和规则授权。",
        ),
        (
            "DATA_QUERY_RULE_UNAVAILABLE",
            "unavailable",
            "这项数据查询规则暂不可用，请联系管理员核对规则启用状态和数据来源。",
        ),
        (
            "LF_ANALYTICS_SCOPE_UNSUPPORTED",
            "unsupported",
            "无法按这组条件统计，本次未查询数据。请核对统计范围。",
        ),
        (
            "LF_ANALYTICS_METRIC_NOT_APPROVED",
            "unsupported",
            "当前汇总查询不支持你要求的统计口径。"
            "本次未查询数据，也未改用其他指标。"
            "可联系管理员核对该指标是否有可用的查询规则。",
        ),
        (
            "LF_ANALYTICS_METRIC_NOT_APPROVED",
            None,
            "当前授权范围无法完成该请求。",
        ),
        (
            "UNRECOGNIZED_REJECTION",
            "unsupported",
            "当前请求未通过路由校验，请调整问题后重试。",
        ),
    ],
)
def test_rule_routing_rejection_explains_failure_without_execution(
    monkeypatch, reason, handling_action, message
):
    _enable_shared_context(monkeypatch)
    routed = _clarify().model_copy(
        update={
            "status": "reject",
            "handling_action": handling_action,
            "reason_codes": (reason,),
            "missing_requirements": (),
        }
    )
    planned = RoutePlanService(
        goal_routing=_FakeGoalRouting(routed),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("sales question", "request-1"), envelope=_env("request-1"))
    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message="sales question", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        observability_sink=sink,
    )
    assert _answer_text(events) == message
    assert sink.queries[0].disposition == "reject"
    assert sink.queries[0].execution_invoked is False
    assert sink.queries[0].retrieval_invoked is False
    assert sink.queries[0].authorization_outcome == (
        "denied" if handling_action is None else "unavailable"
    )
    assert sink.queries[0].terminal_stage == (
        "authorization" if handling_action is None else "routing"
    )
    assert reason in events[1].flags["reason_codes"]
    assert isinstance(events[-1], DoneEvent)


def test_semantic_unavailability_is_retryable_and_reports_routing_failure(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    routed = _clarify().model_copy(
        update={
            "status": "reject",
            "handling_action": "unavailable",
            "reason_codes": ("SEMANTIC_UNDERSTANDING_UNAVAILABLE",),
            "missing_requirements": (),
        }
    )
    planned = RoutePlanService(
        goal_routing=_FakeGoalRouting(routed),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("knowledge question", "request-1"), envelope=_env("request-1"))

    assert planned.plan is not None
    assert planned.plan.clarification is None
    assert planned.pending_state is None
    assert planned.plan.rejection is not None
    assert planned.plan.rejection.safe_message_key == "route.semantic_understanding.unavailable"
    assert planned.plan.rejection.retryable is True

    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message="knowledge question", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        observability_sink=sink,
    )

    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert answer == "语义理解服务暂时不可用，请稍后重试。"
    assert events[1].flags["route_plan_disposition"] == "reject"
    assert events[2].planner == "route_plan_guard"
    assert sink.queries[0].terminal_stage == "routing"
    assert sink.queries[0].authorization_outcome == "unavailable"
    assert sink.queries[0].retrieval_invoked is False


@pytest.mark.parametrize("adapter", [_DenyingAdapter(), _ExplodingAdapter()])
def test_adapter_failure_is_terminal_and_never_falls_back_to_the_old_router(
    monkeypatch, adapter
) -> None:
    _enable_shared_context(monkeypatch)
    forbidden = _ForbiddenTool()

    events = _collect(
        ChatRequest(message="ordinary wording", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(_planned_proceed()),
        legacy_execution_intent_adapter=adapter,
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
    )

    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    assert events[1].flags["route_plan_disposition"] == "reject"
    assert events[1].flags["execution_skipped"] is True


@pytest.mark.parametrize(
    "denial", [EgressPolicyDenied("egress_source_denied"), DestinationDenied()]
)
def test_main_route_plan_policy_denial_keeps_reason_without_legacy_execution(
    monkeypatch, denial
) -> None:
    _enable_shared_context(monkeypatch)
    forbidden = _ForbiddenTool()

    class Blocked:
        def plan(self, **_kwargs):
            raise denial

    async def collect():
        stream = run_chat_stream(
            ChatRequest(message="synthetic connection probe", kb_id="kb-1"),
            request_id_override="request-1",
            query_envelope=_env("request-1"),
            route_plan_service=Blocked(),
            legacy_execution_intent_adapter=_ExplodingAdapter(),
            answer_service=forbidden,
            db_service=forbidden,
            business_service=forbidden,
        )
        return [
            event
            async for event in model_runtime_stream(stream, runtime=None, request_id="request-1")
        ]

    events = asyncio.run(collect())
    error = next(event for event in events if isinstance(event, ErrorEvent))
    assert error.code == denial.code
    assert isinstance(events[-1], DoneEvent) and events[-1].request_id == "request-1"
    assert not any(
        isinstance(event, (RouteEvent, AnswerDeltaEvent, CitationsEvent)) for event in events
    )


def test_main_route_plan_build_failure_is_terminal_without_legacy_execution(
    monkeypatch, caplog
) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace(sales_logistics_analytics_v1=True)),
    )
    forbidden = _ForbiddenTool()

    sink = _CaptureSink()
    badcases = BadCaseStore()
    events = _collect(
        ChatRequest(message="ordinary wording", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FailingRoutePlanService(),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
        observability_sink=sink,
        badcase_store=badcases,
    )

    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    assert events[1].reason == "ROUTE_PLAN_BUILD_FAILED"
    assert len(sink.queries) == 1
    assert sink.queries[0].terminal_stage == "routing"
    assert sink.queries[0].reason_codes == [
        "ROUTE_PLAN_BUILD_FAILED",
        "ROUTE_PLAN_EXCEPTION_RUNTIMEERROR",
    ]
    captured = badcases.list()
    assert len(captured) == 1
    assert captured[0].label == "governed_route_terminal_failure"
    assert captured[0].metadata["target_module"] == "routing"
    assert "error_type=RuntimeError" in caplog.text and "shadow unavailable" not in caplog.text


def test_main_path_records_route_plan_and_adapter_once_on_the_same_trace(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service._trace_lineage_enabled", lambda: True
    )
    sink = _CaptureSink()
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )

    events = _collect(
        ChatRequest(message="governed query", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=service,
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=_AnswerService(),
        document_rag_primary_runtime=_PrimaryRuntime(),
        observability_sink=sink,
    )

    assert _route_label(events) == "doc"
    route_plan_spans = [span for span in sink.spans if span.name == "route.plan.created"]
    adapter_spans = [span for span in sink.spans if span.name == "legacy.execution.adapted"]
    assert len(route_plan_spans) == 1
    assert adapter_spans == []
    assert route_plan_spans[0].trace_id == "request-1"


def test_attachment_full_text_primary_bypasses_legacy_adapter_and_emits_delivery_text(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                chat_attachment_full_text_analysis_v1=True,
                sales_logistics_analytics_v1=False,
            )
        ),
    )
    base = _planned_proceed()
    attachment_goal = base.plan.goals[0].model_copy(
        update={"goal_type": "knowledge.attachment_full_text_analysis"}
    )
    planned = base.model_copy(
        update={"plan": base.plan.model_copy(update={"goals": (attachment_goal,)})}
    )
    delivered = []
    attempted = []

    class _AttachmentPrimary:
        async def run(self, **kwargs):
            assert kwargs["session_id"] == "default"
            assert kwargs["route_plan"] == planned.plan
            return SimpleNamespace(
                view_model=SimpleNamespace(status="ready"),
                compatibility_text="受治理的附件全文结论",
            )

    events = _collect(
        ChatRequest(message="分析已上传附件", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        attachment_full_text_primary=_AttachmentPrimary(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=delivered.append,
        delivery_view_attempted=lambda: attempted.append(True),
    )

    assert [event.type.value for event in events] == [
        "start",
        "context",
        "route",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]
    assert _answer_text(events) == "受治理的附件全文结论"
    assert events[2].flags == {"attachment_full_text_primary": True}
    assert events[5].items == []
    assert len(delivered) == 1
    assert attempted == [True]


def test_attachment_full_text_primary_failure_is_terminal_without_legacy_fallback(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                chat_attachment_full_text_analysis_v1=True,
                sales_logistics_analytics_v1=False,
            )
        ),
    )
    base = _planned_proceed()
    attachment_goal = base.plan.goals[0].model_copy(
        update={"goal_type": "knowledge.attachment_full_text_analysis"}
    )
    planned = base.model_copy(
        update={"plan": base.plan.model_copy(update={"goals": (attachment_goal,)})}
    )

    class _PrimaryUnavailable(RuntimeError):
        code = "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE"
        reason_codes = (
            "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
            "ANALYSIS_CLAIM_NOT_BACKED",
        )
        terminal_stage = "analysis"
        execution_invoked = True
        retrieval_invoked = True

    class _AttachmentPrimary:
        async def run(self, **_kwargs):
            raise _PrimaryUnavailable()

    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message="分析已上传附件", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        attachment_full_text_primary=_AttachmentPrimary(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=lambda _view: None,
        observability_sink=sink,
    )

    assert [event.type.value for event in events] == [
        "start",
        "route",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]
    assert events[1].flags["route_plan_disposition"] == "reject"
    assert events[1].flags["execution_skipped"] is False
    assert events[1].reason == "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE"
    assert events[1].terminal_stage == "analysis"
    assert events[1].flags["retrieval_skipped"] is False
    assert sink.queries[0].reason_codes == [
        "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
        "ANALYSIS_CLAIM_NOT_BACKED",
        "ATTACHMENT_FULL_TEXT_LEGACY_FALLBACK_BLOCKED",
    ]
    assert sink.queries[0].terminal_stage == "analysis"
    assert sink.queries[0].execution_invoked is True
    assert sink.queries[0].retrieval_invoked is True


def test_attachment_delivery_view_consumer_failure_is_projected_as_delivery(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                chat_attachment_full_text_analysis_v1=True,
                sales_logistics_analytics_v1=False,
            )
        ),
    )
    base = _planned_proceed()
    attachment_goal = base.plan.goals[0].model_copy(
        update={"goal_type": "knowledge.attachment_full_text_analysis"}
    )
    planned = base.model_copy(
        update={"plan": base.plan.model_copy(update={"goals": (attachment_goal,)})}
    )

    class _AttachmentPrimary:
        async def run(self, **_kwargs):
            return SimpleNamespace(
                view_model=SimpleNamespace(status="ready"),
                compatibility_text="受治理的附件全文结论",
            )

    def _consumer_failure(_view) -> None:
        raise RuntimeError("synthetic delivery view consumer failure")

    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message="分析已上传附件", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        attachment_full_text_primary=_AttachmentPrimary(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=_consumer_failure,
        observability_sink=sink,
    )

    terminal_route = next(event for event in events if isinstance(event, RouteEvent))
    assert terminal_route.reason == "ATTACHMENT_PRIMARY_DELIVERY_VIEW_CONSUMER_FAILED"
    assert terminal_route.terminal_stage == "delivery"
    assert terminal_route.flags["execution_skipped"] is False
    assert terminal_route.flags["retrieval_skipped"] is False
    assert sink.queries[0].terminal_stage == "delivery"
    assert sink.queries[0].execution_invoked is True
    assert sink.queries[0].retrieval_invoked is True


@pytest.mark.parametrize(
    ("terminal_stage", "target_module"),
    (("evidence", "evidence_mapping"), ("delivery", "other")),
)
def test_system_terminal_badcase_maps_runtime_stage_to_review_contract(
    terminal_stage: str,
    target_module: str,
) -> None:
    store = BadCaseStore()
    record = QueryLogRecord(
        request_id=f"request-{terminal_stage}",
        route="route_guard",
        query_type="route_terminal",
        latency_ms=10,
        reason_codes=["SCOPE_GRANT_TEST_FAILURE"],
        disposition="reject",
        terminal_stage=terminal_stage,
        authorization_outcome="full",
    )

    _capture_system_terminal_badcase(store, record)

    captured = store.list()
    assert len(captured) == 1
    assert captured[0].metadata["target_module"] == target_module
    validated = BadCaseReviewInputV1(
        label="governed_route_terminal_failure",
        target_module=captured[0].metadata["target_module"],
    )
    assert validated.target_module == target_module


def test_attachment_targeted_primary_dispatches_once_without_full_text_or_legacy_fallback(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    base = _planned_proceed()
    targeted_goal = base.plan.goals[0].model_copy(
        update={"goal_type": "knowledge.attachment_targeted_question"}
    )
    planned = base.model_copy(
        update={"plan": base.plan.model_copy(update={"goals": (targeted_goal,)})}
    )
    delivered = []
    selected = []

    class _TargetedProfile:
        async def run(self, **kwargs):
            assert kwargs["route_plan"] == planned.plan
            return SimpleNamespace(
                view_model=SimpleNamespace(status="ready"),
                compatibility_text="定向片段结论",
                citations=(),
                lineage_refs=(),
                reason_codes=("ATTACHMENT_TARGETED_DELIVERY_COMPLETED_WITH_LIMITATIONS",),
            )

    class _Dispatcher:
        async def dispatch(self, *, route_plan, run_profile):
            assert route_plan == planned.plan
            profile = _TargetedProfile()
            selected.append(profile)
            return await run_profile(profile)

    class _FullTextMustNotRun:
        async def run(self, **_kwargs):
            raise AssertionError("targeted Goal must not invoke full-text profile")

    events = _collect(
        ChatRequest(message="第八条违约责任是什么？", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        attachment_full_text_primary=_FullTextMustNotRun(),
        attachment_primary_dispatcher=_Dispatcher(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=delivered.append,
    )

    assert len(selected) == 1
    assert _answer_text(events) == "定向片段结论"
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "attachment_targeted_primary"
    assert route.flags == {"attachment_targeted_primary": True}
    assert next(event for event in events if isinstance(event, CitationsEvent)).items == []
    assert len(delivered) == 1


def test_targeted_primary_failure_is_terminal_without_full_text_or_legacy_fallback(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    base = _planned_proceed()
    targeted_goal = base.plan.goals[0].model_copy(
        update={"goal_type": "knowledge.attachment_targeted_question"}
    )
    planned = base.model_copy(
        update={"plan": base.plan.model_copy(update={"goals": (targeted_goal,)})}
    )

    class _TargetedFailure(RuntimeError):
        code = "ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT"

    class _Dispatcher:
        async def dispatch(self, *, route_plan, run_profile):
            del route_plan, run_profile
            raise _TargetedFailure()

    class _FullTextMustNotRun:
        async def run(self, **_kwargs):
            raise AssertionError("targeted failure must not fall back to full-text")

    events = _collect(
        ChatRequest(message="第九十九条在哪里？", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        attachment_full_text_primary=_FullTextMustNotRun(),
        attachment_primary_dispatcher=_Dispatcher(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=lambda _view: None,
    )

    assert [event.type.value for event in events] == [
        "start",
        "route",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]
    assert "ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT" in events[1].reason


def test_fixed_e0_cockpit_primary_uses_existing_sse_and_bypasses_legacy_execution(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                skill_fixed_e0_chat_primary_v1=True,
                chat_attachment_full_text_analysis_v1=False,
                sales_logistics_analytics_v1=False,
            )
        ),
    )
    planned = _planned_proceed()
    delivered = []
    sink = _CaptureSink()

    class _ResourceRouter:
        def select(self, **_kwargs):
            return SimpleNamespace(
                plan=SimpleNamespace(selected_resource_ids=("kb-1",)),
                knowledge_base_snapshot_ref=None,
                knowledge_base_snapshot=None,
            )

        def bind_answer_service(self, answer_service, _decision):
            return answer_service

    class _FixedE0Primary:
        async def run(self, **kwargs):
            assert kwargs["route_plan"] == planned.plan
            assert kwargs["grant"] == planned.grant
            assert kwargs["resource_routing"].plan.selected_resource_ids == ("kb-1",)
            return SimpleNamespace(
                view_model=SimpleNamespace(
                    status="ready",
                    blocks=(SimpleNamespace(kind="summary", headline=None, body="已授权证据"),),
                ),
                citations=(
                    SimpleNamespace(
                        citation_id="citation-fixed-e0-1",
                        source_type="chunk",
                        file_id="file-1",
                        file_name="制度.pdf",
                        page=1,
                        table_id=None,
                        score=0.99,
                        source_span="p1:c1",
                        preview_text="已授权证据",
                    ),
                ),
                skill_id="knowledge.answer-policy",
                skill_version="1.0.0",
            )

    events = _collect(
        ChatRequest(message="公司年休假制度是什么？", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        fixed_e0_chat_primary=_FixedE0Primary(),
        authorized_resource_routing_service=_ResourceRouter(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        observability_sink=sink,
        delivery_view_consumer=delivered.append,
    )

    assert [event.type.value for event in events] == [
        "start",
        "context",
        "route",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]
    assert events[2].flags == {
        "fixed_e0_primary": True,
        "skill_id": "knowledge.answer-policy",
        "skill_version": "1.0.0",
    }
    assert events[4].content == "已授权证据"
    assert events[5].items[0].citation_id == "citation-fixed-e0-1"
    assert len(delivered) == 1
    routing_spans = [span for span in sink.spans if span.name == "fixed_e0.query_routing"]
    assert len(routing_spans) == 1
    assert routing_spans[0].trace_id == "request-1"
    assert routing_spans[0].duration_ms >= 0
    assert "公司年休假制度是什么" not in str(routing_spans[0].model_dump(mode="json"))


def test_fixed_e0_cockpit_primary_failure_is_terminal_without_legacy_fallback(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                skill_fixed_e0_chat_primary_v1=True,
                chat_attachment_full_text_analysis_v1=False,
                sales_logistics_analytics_v1=False,
            )
        ),
    )
    planned = _planned_proceed()

    class _ResourceRouter:
        def select(self, **_kwargs):
            return SimpleNamespace(
                plan=SimpleNamespace(selected_resource_ids=("kb-1",)),
                knowledge_base_snapshot_ref=None,
                knowledge_base_snapshot=None,
            )

        def bind_answer_service(self, answer_service, _decision):
            return answer_service

    class _Failure(RuntimeError):
        code = "FIXED_E0_SCOPE_NOT_EXECUTABLE"

    class _FixedE0Primary:
        async def run(self, **_kwargs):
            raise _Failure()

    events = _collect(
        ChatRequest(message="公司年休假制度是什么？", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        fixed_e0_chat_primary=_FixedE0Primary(),
        authorized_resource_routing_service=_ResourceRouter(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=lambda _view: None,
    )

    assert [event.type.value for event in events] == [
        "start",
        "route",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]
    assert events[1].flags["execution_skipped"] is True
    assert "FIXED_E0_SCOPE_NOT_EXECUTABLE" in events[1].reason


def test_fixed_e0_cockpit_switch_off_keeps_the_existing_document_path(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                skill_fixed_e0_chat_primary_v1=False,
                chat_attachment_full_text_analysis_v1=False,
                sales_logistics_analytics_v1=False,
            )
        ),
    )
    planned = _planned_proceed()

    class _FixedE0MustNotRun:
        async def run(self, **_kwargs):
            raise AssertionError("fixed E0 must not run when its cockpit switch is off")

    events = _collect(
        ChatRequest(message="公司年休假制度是什么？", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        fixed_e0_chat_primary=_FixedE0MustNotRun(),
        answer_service=_AnswerService(),
        document_rag_primary_runtime=_PrimaryRuntime(),
    )

    assert _route_label(events) == "doc"
    assert _answer_text(events).endswith("governed answer")


def _planned_proceed():
    return RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("governed query", "request-1"), envelope=_env("request-1"))


def _planned_reject():
    return RoutePlanService(
        goal_routing=_FakeGoalRouting(_reject()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("restricted request", "request-1"), envelope=_env("request-1"))


def _reject():
    routed = _proceed()
    denied_grant = routed.grant.model_copy(
        update={
            "authorized_goal_types": (),
            "authorized_capability_ids": (),
            "authorized_source_ids": (),
            "scope_outcome": "denied",
            "limitation_codes": (),
            "denied_reason_codes": ("SCOPE_NOT_AVAILABLE",),
        }
    )
    return routed.model_copy(
        update={
            "status": "reject",
            "grant": denied_grant,
            "reason_codes": ("SCOPE_NOT_AVAILABLE",),
        }
    )


def _enable_shared_context(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )


def _collect(request: ChatRequest, **kwargs) -> list:
    async def _run():
        return [event async for event in run_chat_stream(request, **kwargs)]

    return asyncio.run(_run())


def _route_label(events: list) -> str:
    return next(event.route for event in events if isinstance(event, RouteEvent))


def _answer_text(events: list) -> str:
    return "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
