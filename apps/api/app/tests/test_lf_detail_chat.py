"""Ordinary chat service with a synthetic model, LF database and protected identity."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.lf_order_detail_execution import (
    LfDetailGoalTool,
    LfOrderDetailExecution,
)
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.db.lf_order_detail import (
    DETAIL_GOAL_RULES,
    DETAIL_SOURCES,
    GRADE_DETAIL,
    ORDER_GRADE_GOAL,
    PAGE_SIZE,
    SALES_DETAIL,
    SHIPMENT_DETAIL,
    detail_catalog,
)
from app.domain.query_routing.order_grade import ORDER_GRADE_REFERENCE
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import CitationsEvent, RetrievalEvent, RouteEvent
from app.tests import test_multi_goal_route_entry_v1 as entry
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_lf_order_detail import facts
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_route_plan_cutover import _answer_text, _collect, _enable_shared_context


@pytest.mark.parametrize(
    "scenario",
    ["matched", "empty_sales", "empty_logistics", "failed_logistics", "revoked_at_delivery"],
)
def test_chat_sales_precedes_logistics_and_keeps_unmatched_order(
    tmp_path, monkeypatch, facts, scenario
):
    import app.application.conversation.chat_service as chat

    buyer_question = "查测试买方2025年6月的销售订单"
    shipment_question = "逐单列出这些订单关联的运单，保留没有匹配的订单"
    candidate, envelope, packet = _query_context(
        (
            (buyer_question, "business.customer_orders"),
            (shipment_question, "business.order_shipments"),
        )
    )
    first, second = candidate.goal_candidates
    from app.domain.agent_run.understanding import SubjectMentionV1

    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                first.model_copy(
                    update={
                        "subject_mentions": (
                            SubjectMentionV1(subject_id="buyer", label="测试买方"),
                        )
                    }
                ),
                second.model_copy(update={"depends_on_candidate_ids": (first.candidate_id,)}),
            )
        }
    )
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="auto")}
    )
    monkeypatch.setattr(entry, "_case", lambda: (candidate, envelope, packet))
    registry = GoalRegistry(
        registry_version="fixture-detail.v1",
        goals=tuple(
            GoalDefinition(
                goal_type=g,
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
                blocking_slot_types=("time_scope",) if rule == SALES_DETAIL else (),
            )
            for g, rule in DETAIL_GOAL_RULES.items()
        ),
    )
    monkeypatch.setattr(entry, "_GOAL_REGISTRY", registry)
    routing, plans, model, _, _, _ = entry._runtime(tmp_path, enabled=True)
    plans._multi_goal_execution_enabled = True
    if scenario == "empty_sales":
        facts.execute("DELETE FROM DISSUSER.LF_CESHI")
    if scenario == "empty_logistics":
        facts.execute("DELETE FROM EXPUSER.LF_CESHI")
    runtime, reader, calls = synthetic_detail_runtime(facts, routing, monkeypatch, NOW, scenario)
    _enable_shared_context(monkeypatch)
    planned = plans.plan(envelope=envelope, packet=packet)
    assert planned.multi_goal_handoff is not None, (
        planned.status,
        planned.reason_codes,
        planned.plan,
    )
    events = run_planned(planned, plans, envelope, packet, runtime, reader)
    answer = _answer_text(events).replace("\\-", "-")
    if scenario == "empty_sales":
        assert [q.query_id for q in calls] == [SALES_DETAIL], answer
        assert "没有符合条件的销售订单" in answer, answer
        return
    assert [q.query_id for q in calls] == [SALES_DETAIL, SHIPMENT_DETAIL], answer
    assert set(calls[1].params) >= {"A", "B"} and "C" not in calls[1].params
    if scenario == "revoked_at_delivery":
        assert "WB01" not in answer and "2025-06-01" not in answer
    elif scenario == "failed_logistics":
        assert (
            "未能核实" in answer and "2025-06-30" in answer and "本次可见范围内无匹配" not in answer
        ), answer
    elif scenario == "empty_logistics":
        assert answer.count("本次可见范围内无匹配") == 2, answer
    else:
        assert all(
            text in answer
            for text in ("WB01", "未出库", "WB02", "已送达", "B", "本次可见范围内无匹配")
        ), answer
    if scenario in {"matched", "empty_logistics"}:
        assert next(e for e in events if isinstance(e, RouteEvent)).route == "db"
        assert not any(isinstance(e, RetrievalEvent) for e in events)


@pytest.mark.parametrize("case", ["explicit", "followup", "unregistered", "missing", "denied"])
def test_chat_grade_uses_exact_order_and_never_falls_back_to_knowledge(
    tmp_path, monkeypatch, facts, case
):
    order = "RD0000000123"
    query = "它是什么牌号的" if case == "followup" else f"订单 {order} 的牌号是什么？"
    candidate, envelope, packet = _query_context(((query, ORDER_GRADE_GOAL),))
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="all_authorized")}
    )
    if case == "followup":
        packet = packet.model_copy(
            update={
                "query_plan": packet.query_plan.model_copy(
                    update={"rule_hit": ORDER_GRADE_REFERENCE}
                ),
                "recent_window": [
                    ChatTurn(role="user", content=f"订单 {order}"),
                    ChatTurn(role="assistant", content="订单 RD9999999999"),
                ],
            }
        )
    monkeypatch.setattr(entry, "_case", lambda: (candidate, envelope, packet))
    registry = GoalRegistry(
        registry_version="fixture-grade.v1",
        goals=(
            GoalDefinition(
                goal_type=ORDER_GRADE_GOAL,
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
                blocking_slot_types=("business_identifier",),
            ),
        ),
    )
    monkeypatch.setattr(entry, "_GOAL_REGISTRY", registry)
    routing, plans, model, _, _, _ = entry._runtime(tmp_path, enabled=True)
    monkeypatch.setattr(
        routing._understanding,
        "understand",
        lambda *_a, **_kw: pytest.fail("exact grade must bypass the model"),
    )
    plans._multi_goal_execution_enabled = True
    facts.execute("ALTER TABLE DISSUSER.LF_CESHI ADD COLUMN PRODUCT_NAME")
    if case != "missing":
        facts.execute(
            "INSERT INTO DISSUSER.LF_CESHI (ORDER_NUM, PRODUCT_NAME) VALUES (?,?)",
            (order, None if case == "unregistered" else "SYNTHETIC-X123"),
        )
    runtime, reader, calls = synthetic_detail_runtime(facts, routing, monkeypatch, NOW, case)
    _enable_shared_context(monkeypatch)
    planned = plans.plan(envelope=envelope, packet=packet)
    if case == "denied":
        assert planned.status == "failed" and planned.multi_goal_handoff is None and not calls
        assert "MULTI_GOAL_AUTHORIZATION_DENIED" in planned.reason_codes
        return
    assert planned.multi_goal_handoff is not None, (
        planned.status,
        planned.reason_codes,
        planned.plan,
    )
    events = run_planned(planned, plans, envelope, packet, runtime, reader)
    assert [(q.query_id, tuple(q.params)) for q in calls] == [(GRADE_DETAIL, (order,))]
    assert next(e for e in events if isinstance(e, RouteEvent)).route == "db"
    assert not any(isinstance(e, RetrievalEvent) for e in events)
    answer = _answer_text(events).replace("\\-", "-")
    if case == "missing":
        assert "没有匹配记录" in answer and "未登记" not in answer
    elif case == "unregistered":
        assert "未登记" in answer and "没有匹配记录" not in answer
    else:
        assert "SYNTHETIC-X123" in answer and "牌号" in answer
        assert len(next(e for e in events if isinstance(e, CitationsEvent)).items) == 1


def synthetic_detail_runtime(facts, routing, monkeypatch, now, scenario=None):
    import app.application.conversation.chat_service as chat

    registry = routing._goal_registry
    calls = []

    class Sql:
        def execute(self, query, **kwargs):
            calls.append(query)
            if scenario == "failed_logistics" and query.query_id != SALES_DETAIL:
                raise RuntimeError("synthetic database unavailable")
            sql = query.sql.replace("%s", "?").replace(
                f") WHERE ROWNUM<={PAGE_SIZE + 1}", f") LIMIT {PAGE_SIZE + 1}"
            )
            return facts.execute(sql, query.params).fetchall()

    def check(envelope, rule, *, stage):
        if scenario == "denied":
            raise PermissionError("data_query_rule_forbidden")
        if scenario == "revoked_at_delivery" and stage == "detail_delivery":
            raise PermissionError("data_query_authority_changed")
        return SimpleNamespace(
            source_id=DETAIL_SOURCES[rule],
            source_version="synthetic-lf",
            definition_hash="a" * 64,
            revision=1,
        )

    def clock():
        return now + timedelta(seconds=2)

    reader = LfOrderDetailExecution(
        detail_catalog(),
        Sql(),
        SimpleNamespace(require_detail=check),
        SimpleNamespace(detail_source_versions=lambda source, req: {"profile": source}),
        clock=clock,
    )
    routing.lf_detail_rule_access = check
    tools = tuple(LfDetailGoalTool(rule, lambda: reader) for rule in DETAIL_SOURCES)
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor(
            (),
            goal_tools=tools,
            goal_execution_enabled=True,
            goal_result_binding_enabled=True,
            clock=clock,
        ),
        clock=clock,
        goal_resolver=GoalExecutionResolver(RoutePlanValidator(registry), clock=clock),
        goal_validator=MultiGoalRoutePlanValidator(registry),
    )

    class Clock(chat.datetime):
        @classmethod
        def now(cls, tz=None):
            return clock()

    monkeypatch.setattr(chat, "datetime", Clock)
    return runtime, reader, calls


def run_planned(planned, plans, envelope, packet, runtime, reader):
    from app.tests.test_route_plan_cutover import _FixedRoutePlanService

    fixed = _FixedRoutePlanService(planned)
    fixed.terminate_multi_goal_handoff = plans.terminate_multi_goal_handoff
    return _collect(
        ChatRequest(message=packet.effective_query),
        query_envelope=envelope,
        route_plan_service=fixed,
        goal_orchestration_runtime=runtime,
        lf_detail_execution=reader,
    )
