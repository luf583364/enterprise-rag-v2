"""Semantic candidate -> verified route -> compiler, using synthetic capabilities only."""

import pytest

from app.tests.test_semantic_task_context import runtime, proposal, decision
from app.tests.test_multi_goal_slot_continuation import _reply


def comparison_proposal(query):
    value = proposal(query, "business.comparison", output="comparison")
    value["desired_output"] = "analysis"
    value["deliverable_spec"] = {"response_mode": "inline_analysis", "export_formats": ["xlsx"]}
    item = value["requirements"][0]
    item["constraints"] = [
        dict(
            kind=kind,
            value_candidate=text,
            span=dict(start=query.index(text), end=query.index(text) + len(text)),
        )
        for kind, text in [
            ("time", "2025年第二季度"),
            ("time", "第一季度"),
            ("comparison_basis", "比较"),
            ("entity", "客户"),
        ]
    ]
    return value


def compile_handoff(service, handoff, available):
    from app.application.execution.goal_execution_resolver import GoalExecutionResolver
    from app.application.query_routing.multi_goal_route_plan_validator import (
        MultiGoalRoutePlanValidator,
    )
    from app.application.execution.multi_goal_execution_plan_compiler import (
        MultiGoalExecutionPlanCompiler,
    )
    from app.tests.test_multi_goal_execution_plan_compiler import _PublishedTestTool

    compiler = MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(service._validator, clock=service._clock),
        validator=MultiGoalRoutePlanValidator(service._goal_routing._goal_registry),
        goal_tools=(
            _PublishedTestTool(
                "descriptive_analytics", "descriptive_analytics", "aggregate_metrics.v1"
            ),
        )
        if available
        else (),
    )
    return compiler.compile(
        route=handoff.route,
        grant=handoff.grant,
        envelope=handoff.envelope,
        packet=handoff.packet,
        resolved=handoff.resolved,
        goal_ids=handoff.goal_ids,
        document_decision=handoff.document_decision,
        pending_state=handoff.pending_state,
        previous_pending_state=handoff.previous_pending_state,
        transition=handoff.transition,
        max_calls=4,
        max_elapsed_ms=20000,
    )


@pytest.mark.parametrize("metric", ["PP销量", "销售额"])
@pytest.mark.parametrize("available", [False, True])
def test_comparison_and_excel_survive_all_handoffs_without_granting_export(metric, available):
    query = f"查询2025年第二季度{metric}，与第一季度比较，按客户拆分，并导出Excel。"
    service, model, _, _, envelope, packet = runtime(query, tasks=[comparison_proposal(query)])
    envelope = envelope.model_copy(
        update={
            "delivery_preference": envelope.delivery_preference.model_copy(
                update={"mode": "answer"}
            )
        }
    )
    service._multi_goal_execution_enabled = True
    result = service.plan(packet=packet, envelope=envelope)
    handoff = result.multi_goal_handoff
    assert handoff is not None, result
    assert handoff.route.disposition == "proceed"
    assert (
        envelope.delivery_preference.mode == "answer"
        and not envelope.delivery_preference.export_formats
    )
    assert handoff.route.delivery_intent.mode == "analysis"
    assert handoff.route.delivery_intent.export_formats == ("xlsx",)
    assert handoff.route.goals[0].standalone_query == query
    assert handoff.route.goals[0].output_intent == "comparison"
    local = handoff.resolved.goal_resolutions[0]
    assert (local.time_scope.start.isoformat(), local.time_scope.end.isoformat()) == (
        "2025-04-01",
        "2025-06-30",
    )
    assert any(ref.startswith("slot:comparison_basis:") for ref in local.resolved_slot_refs)
    assert {c.kind for c in handoff.resolved.candidate.goal_candidates[0].per_goal_constraints} == {
        "time",
        "comparison_basis",
        "entity",
    }
    compiled = compile_handoff(service, handoff, available)
    assert [d.disposition for d in compiled.decisions] == [
        "scheduled" if available and metric == "销售额" else "unavailable"
    ]
    if compiled.plan is None:
        from app.application.conversation.chat_service import _goal_unexecuted_status_message

        message = _goal_unexecuted_status_message(compiled, handoff.route, handoff.grant)
        assert "xlsx" in message and "未生成文件" in message
        assert ("业务口径尚未批准" in message) == (metric == "PP销量")
    assert len(model.calls) == 1


def test_unconfirmed_metric_remains_a_question_after_customer_followup():
    from app.domain.context.agent import ConversationQueryAgent
    from app.schemas.chat import ChatTurn

    original = "我的产品是PP，时间是2025年第二季度，指标尚未确认，请不要替我决定指标。"
    history = [ChatTurn(role="user", content=original)]
    plan = ConversationQueryAgent().plan("再按客户拆一下。", history, history)
    query = plan.effective_query
    service, _, _, _, envelope, packet = runtime(
        query, tasks=[proposal(query, "business.descriptive_analysis")]
    )
    result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "clarify", result
    assert "objective" in result.clarification.missing_requirements
    assert "指标" in result.clarification.safe_question


def test_delegated_year_edit_keeps_quarter_and_clears_stale_export_preference():
    from app.domain.context.tool import ConversationContextTool
    from app.schemas.chat import ChatTurn

    raw = "改成 2025 年。"
    previous = "查2024年第二季度订单数，按月，只在聊天中展示表格，不生成文件。"
    effective = previous.replace("2024年", "2025 年")
    service, _, _, _, envelope, original = runtime(
        raw,
        tasks=[proposal(effective, "business.descriptive_analysis", output="answer")],
        operational=True,
    )
    envelope = envelope.model_copy(
        update={
            "delivery_preference": envelope.delivery_preference.model_copy(
                update={"mode": "answer", "export_formats": ("xlsx",)}
            )
        }
    )
    packet = ConversationContextTool().build_packet(
        envelope=original.envelope, full_history=[ChatTurn(role="user", content=previous)]
    )
    service._multi_goal_execution_enabled = True
    result = service.plan(packet=packet, envelope=envelope)
    handoff = result.multi_goal_handoff
    assert handoff is not None, result
    assert handoff.route.goals[0].standalone_query == effective
    assert not handoff.route.delivery_intent.export_formats
    time_scope = handoff.resolved.goal_resolutions[0].time_scope
    assert (time_scope.start.isoformat(), time_scope.end.isoformat()) == (
        "2025-04-01",
        "2025-06-30",
    )


def test_metric_clarification_can_resume_without_losing_time():
    query = "分析2025年第二季度数据，指标尚未确认。"
    service, model, _, _, envelope, packet = runtime(
        query, tasks=[proposal(query, "business.descriptive_analysis")], replies=[decision()]
    )
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify", first
    final = _reply(service, envelope, packet, first, request_id="metric-reply", text="销售额")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",), final
    assert (
        len(model.calls) == 1
    )  # A bare registered metric completes the server-selected objective.


@pytest.mark.parametrize(
    ("period", "metric", "start", "end", "model_calls"),
    [
        ("2019年", "销售额", "2019-01-01", "2019-12-31", 1),
        ("2025年第二季度", "看销售订单数", "2025-04-01", "2025-06-30", 2),
    ],
)
def test_projected_sales_question_keeps_conditions_on_a_raw_metric_reply(
    period, metric, start, end, model_calls
):
    from app.domain.context.tool import ConversationContextTool
    from app.domain.query_routing.pending_state import PendingRouteResume
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )
    from app.tests.test_multi_goal_original_context_store import _Secrets

    query = f"{period}的销售数据是多少啊？"
    service, model, _, sessions, envelope, packet = runtime(
        query,
        tasks=[proposal(query, "business.descriptive_analysis", output="summary")],
        replies=[decision()],
    )
    service._goal_routing.attach_data_query_rule_guard(
        lambda *_: None,
        enable_single_lf_projection=True,
        goal_analytics_available=True,
    )
    service._multi_goal_execution_enabled = True
    service._goal_continuation_references = SqliteGoalContinuationStore(
        sessions, _Secrets(), enabled=True
    )
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify" and first.clarification.missing_requirements == ("objective",)
    assert start in first.clarification.safe_question and end in first.clarification.safe_question
    resume = PendingRouteResume(
        pending_route_state_id=first.clarification.pending_route_state_ref,
        resume_token=first.clarification.resume_token,
    )
    request_id = "metric-supplement"
    current = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"request_id": request_id, "trace_id": request_id}
            ),
            "query_input": envelope.query_input.model_copy(update={"raw_query": metric}),
        }
    )
    plan = service.prepare_subject_reply(envelope=current, continuation=resume, query_rewriter=None)
    followup = ConversationContextTool().build_packet(
        envelope=packet.envelope.model_copy(update={"request_id": request_id, "raw_query": metric}),
        full_history=[],
        query_plan=plan,
    )
    assert followup.effective_query == metric
    final = service.plan(envelope=current, packet=followup, continuation=resume)
    handoff = final.multi_goal_handoff
    assert handoff and handoff.route.disposition == "proceed", final
    (goal,) = handoff.route.goals
    assert goal.standalone_query == query
    assert goal.analysis_binding.metric_id == (
        "sales_amount_total" if metric == "销售额" else "sales_order_count"
    )
    assert goal.analysis_binding.primary_period.directive_scope == f"{start}/{end}"
    (local,) = handoff.resolved.goal_resolutions
    assert (local.time_scope.start.isoformat(), local.time_scope.end.isoformat()) == (start, end)
    assert (
        handoff.route.lineage.resumes_pending_state_id
        == first.clarification.pending_route_state_ref
    )
    assert len(model.calls) == model_calls


@pytest.mark.parametrize("topic", ["介绍一下东华能源的碳纤维产业", "概述青栖集团的储能业务"])
def test_new_named_topic_retires_metric_clarification_without_reply_model(topic):
    query = "2019年的销售数据是多少？"
    service, model, store, _, envelope, packet = runtime(
        query,
        tasks=[
            proposal(query, "business.descriptive_analysis", output="summary"),
            proposal(topic, "knowledge.question_answer", output="answer"),
        ],
    )
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify"
    result = _reply(service, envelope, packet, first, request_id="new-topic", text=topic)
    assert (
        result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",) or result.status == "planned"
    ), result
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=service._clock(),
        )
        is None
    )
    assert len(model.calls) == 2 and query not in model.calls[-1]


@pytest.mark.parametrize(
    "query",
    [
        "介绍一下",
        "介绍一下它的产业",
        "说明这家公司的销售数据",
        "介绍一下要补的条件",
        "说明指标",
        "2019年整年",
        "销售额",
    ],
)
def test_short_or_context_dependent_requests_are_not_topic_switches(query):
    from app.domain.context.resolver import introduces_named_topic

    assert not introduces_named_topic(query)


def test_report_format_cannot_be_injected_without_a_request_source():
    import json
    from app.domain.agent_run.understanding import MultiGoalUnderstandingError
    from app.domain.query_routing.semantic_task_context import adapt_task_candidate

    query = "生成报告。"
    candidate = proposal(query, "delivery.report_request", output="report")
    candidate["deliverable_spec"]["export_formats"] = ["pdf"]
    with pytest.raises(MultiGoalUnderstandingError, match="DELIVERY_INTENT_SOURCE_MISMATCH"):
        adapt_task_candidate(json.dumps(candidate), query, ("delivery.report_request",))


def test_added_metric_cannot_lose_time_through_cross_goal_local_constraint():
    import json
    from pathlib import Path
    from app.domain.context.rewriter import LlmSemanticUnderstander
    from app.domain.agent_run.understanding import MultiGoalUnderstandingError
    from app.domain.query_routing.semantic_task_context import adapt_task_candidate
    from app.tests.test_semantic_task_context import Generator

    query = "查询2025年第二季度PP销量，与第一季度环比；销售额也一起看。"
    raw = (
        Path(__file__).parent / "fixtures/routing_intent_audit_20261024/add-metric-cross-goal.json"
    ).read_text(encoding="utf-8")
    goals = ("business.comparison", "business.descriptive_analysis")
    with pytest.raises(MultiGoalUnderstandingError, match="SHARED_CONDITION_SCOPE_AMBIGUOUS"):
        adapt_task_candidate(raw, query, goals)
    repaired = proposal(query, "business.comparison", output="comparison")
    repaired["desired_output"] = "analysis"
    generator = Generator([raw, repaired])
    candidate = json.loads(
        LlmSemanticUnderstander(generator, contract_version="v2").generate(
            query, [], semantic_goals=goals
        )
    )
    assert len(generator.calls) == 2
    assert candidate["goal_candidates"][0]["standalone_query"] == query
    service, _, _, _, envelope, packet = runtime(query, tasks=[repaired])
    service._multi_goal_execution_enabled = True
    result = service.plan(packet=packet, envelope=envelope)
    assert result.multi_goal_handoff.route.disposition == "proceed"
    resolution = result.multi_goal_handoff.resolved.goal_resolutions[0]
    assert not resolution.missing_requirements
    assert resolution.time_scope.start.isoformat() == "2025-04-01"
