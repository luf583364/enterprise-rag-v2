"""Audit failures replayed through real routing contracts with synthetic authority."""

import json
from pathlib import Path

import pytest

from app.domain.context.query_plan import QueryPlan
from app.domain.context.rewriter import LlmSemanticUnderstander
from app.domain.query_routing.intent_taxonomy import requests_requirement_explanation
from app.domain.agent_run.understanding import MultiGoalUnderstandingError
from app.tests.test_semantic_task_context import Generator, proposal, runtime


@pytest.mark.parametrize(
    "query",
    [
        "我准备看2025年第二季度PP销量，先不要查询，只告诉我你理解的需求。",
        "先不要查询订单RD00000000，只复述你理解的需求。",
        "先不要检索报销制度，只解释你对查找差旅报销材料这个需求的理解。",
        "先不要读取文件，不生成文件，也不要查询数据；只解释接下来怎样核对表格内容，简短说明即可。",
        "无需检索，只说明处理方案。",
        "暂时别执行，仅告诉我核对的方法。",
        "先不要查询。",
        "先不要查询2025年第二季度的销售额。",
    ],
)
@pytest.mark.parametrize("operational", [False, True])
def test_explanation_is_zero_business_goal_even_with_available_capability(query, operational):
    service, generator, _, _, envelope, packet = runtime(query, operational=operational)
    result = service.plan(packet=packet, envelope=envelope)
    assert result.plan is not None, result.reason_codes
    assert result.plan.disposition == "proceed", result.plan
    assert [g.goal_type for g in result.plan.goals] == ["conversation.social_reply"]
    assert result.plan.goals[0].standalone_query == query
    assert result.multi_goal_handoff is None
    assert not generator.calls


@pytest.mark.parametrize(
    "query",
    [
        "不要只解释，请直接查询2025年销售额。",
        "不要查物流，只查销售。",
        "不要导出Excel，只展示结果。",
        "改写这句话：“先不要查询，只解释需求。”",
        '解释这段引用文字："不要查询"。',
        "不生成文件，只解释合同付款条款。",
        "不要读取附件，只说明核对方法，同时查询销售额。",
        "改写这句话：‘不要读取文件，只解释核对方法。’",
    ],
)
def test_negative_scope_is_not_a_global_execution_ban(query):
    assert not requests_requirement_explanation(query)


@pytest.mark.parametrize(
    "query,goal",
    [
        ("不要只解释，请直接查询2025年第二季度销售额。", "business.descriptive_analysis"),
        ("不要查物流，只查2025年第二季度销售额。", "business.descriptive_analysis"),
        ("查询2025年第二季度销售额，不要导出Excel，只展示结果。", "business.descriptive_analysis"),
        ("改写这句话：‘先不要查询，只解释需求。’", "conversation.social_reply"),
        ('解释这段引用文字："不要查询"。', "conversation.social_reply"),
    ],
)
def test_negative_scope_pairs_reach_correct_route(query, goal):
    service, _, _, _, envelope, packet = runtime(
        query, tasks=[proposal(query, goal, output="answer")], operational=True
    )
    service._multi_goal_execution_enabled = True
    result = service.plan(packet=packet, envelope=envelope)
    route = result.multi_goal_handoff.route if result.multi_goal_handoff else result.plan
    assert route is not None, result
    assert [g.goal_type for g in route.goals] == [goal]
    assert not route.delivery_intent.export_formats


@pytest.mark.parametrize("operational", [False, True])
@pytest.mark.parametrize("metric", ["PP销量", "销售额"])
def test_explanation_stream_does_not_dispatch_retrieve_or_query(monkeypatch, operational, metric):
    from unittest.mock import Mock
    from app.application.execution.goal_execution_resolver import GoalExecutionResolver
    from app.schemas.chat import ChatRequest
    from app.schemas.events import ErrorEvent, RouteEvent
    from app.tests.test_route_plan_cutover import (
        _collect,
        _answer_text,
        _FixedRoutePlanService,
        _enable_shared_context,
    )

    query = f"我准备看2025年第二季度{metric}，先不要查询，只告诉我你理解的需求。"
    service, _, _, _, envelope, packet = runtime(query, operational=operational)
    planned = service.plan(packet=packet, envelope=envelope)
    if operational:
        from app.tests.test_routing_intent_delivery_regression import compile_handoff

        normal_query = "查询2025年第二季度销售额。"
        normal, _, _, _, normal_envelope, normal_packet = runtime(
            normal_query,
            tasks=[proposal(normal_query, "business.descriptive_analysis")],
            operational=True,
        )
        normal._multi_goal_execution_enabled = True
        executable = normal.plan(packet=normal_packet, envelope=normal_envelope).multi_goal_handoff
        assert [d.disposition for d in compile_handoff(normal, executable, True).decisions] == [
            "scheduled"
        ]
    _enable_shared_context(monkeypatch)
    retrieval, database, business = (Mock() for _ in range(3))
    model = Generator([f"你希望了解2025年第二季度{metric}；本轮仅复述需求，尚未查询或核实。"])
    events = _collect(
        ChatRequest(message=query),
        query_envelope=envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_execution_resolver=GoalExecutionResolver(service._validator, clock=service._clock),
        answer_service=retrieval,
        db_service=database,
        business_service=business,
        generator=model,
    )
    assert not [event for event in events if isinstance(event, ErrorEvent)], events
    assert next(event.route for event in events if isinstance(event, RouteEvent)) == "chat"
    assert f"2025年第二季度{metric}" in _answer_text(events)
    assert model.calls
    assert not retrieval.mock_calls and not database.mock_calls and not business.mock_calls


def test_context_clarification_is_not_replaced_by_goal_rejection():
    query = "改成去年。"
    service, generator, _, _, envelope, packet = runtime(query)
    packet = packet.model_copy(
        update={
            "query_plan": QueryPlan(
                raw_query=query,
                action="clarify",
                relation_type="ambiguous",
                history_scope="none",
                router_required=False,
                execution_mode="clarification",
            )
        }
    )
    result = service.plan(packet=packet, envelope=envelope)
    assert result.plan.disposition == "clarify", result
    assert result.plan.clarification.safe_question
    assert not generator.calls


def test_query_plan_clarification_then_complete_user_supplement_recovers_task():
    from app.domain.query_routing.pending_state import PendingRouteResume

    query = "改成去年。"
    reply = "先不要查询2025年第二季度PP销量，只解释需求。"
    service, generator, _, _, envelope, packet = runtime(query)
    packet = packet.model_copy(
        update={
            "query_plan": QueryPlan(
                raw_query=query,
                action="clarify",
                relation_type="ambiguous",
                history_scope="none",
                router_required=False,
                execution_mode="clarification",
            )
        }
    )
    first = service.plan(packet=packet, envelope=envelope)
    clarification = first.plan.clarification
    current = envelope.model_copy(
        update={
            "query_input": envelope.query_input.model_copy(update={"raw_query": reply}),
            "request_context": envelope.request_context.model_copy(
                update={"request_id": "query-reply", "trace_id": "query-reply"}
            ),
        }
    )
    packet = packet.model_copy(
        update={
            "effective_query": reply,
            "query_plan": QueryPlan(
                raw_query=reply,
                action="pass_through",
                effective_query=reply,
                relation_type="standalone",
                history_scope="none",
            ),
        }
    )
    final = service.plan(
        packet=packet,
        envelope=current,
        continuation=PendingRouteResume(
            pending_route_state_id=clarification.pending_route_state_ref,
            resume_token=clarification.resume_token,
        ),
    )
    assert final.plan.disposition == "proceed", final
    assert final.plan.goals[0].standalone_query == reply
    assert final.plan.goals[0].goal_type == "conversation.social_reply"
    assert not generator.calls


def test_real_invalid_analysis_enum_is_repaired_within_original_budget():
    query = "为什么上季度PP销量下降了？按客户分析。"
    raw = (
        Path(__file__).parent / "fixtures/routing_intent_audit_20261024/premise-invalid.json"
    ).read_text(encoding="utf8")
    repaired = json.loads(raw)
    repaired["requirements"][0]["output_intent"] = "summary"
    generator = Generator([raw, repaired])
    result = json.loads(
        LlmSemanticUnderstander(generator, contract_version="v2").generate(
            query, [], semantic_goals=("business.descriptive_analysis",)
        )
    )
    assert result["desired_output"] == "analysis"
    assert result["goal_candidates"][0]["output_intent"] == "summary"
    assert len(generator.calls) == 2
    assert '"output_intent"' in generator.calls[1] and '"literal_error"' in generator.calls[1]
    generator = Generator([raw, raw])
    with pytest.raises(MultiGoalUnderstandingError, match="SEMANTIC_TASK_CANDIDATE_INVALID"):
        LlmSemanticUnderstander(generator, contract_version="v2").generate(
            query, [], semantic_goals=("business.descriptive_analysis",)
        )
    assert len(generator.calls) == 2


def test_history_prompt_explains_condition_edits_without_relaxing_confidence():
    from unittest.mock import Mock
    from app.domain.context.rewriter import LlmQueryRewriter

    for confidence, expected in [(0.8, None), (0.85, None), (0.9, True)]:
        generator = Mock()
        generator.generate.return_value = json.dumps(
            {"needs_history": True, "confidence": confidence}
        )
        assert LlmQueryRewriter(generator).requires_history("不要销售额，只看销量。") is expected
        generator.generate.assert_called_once()
        assert "没有重述完整任务" in generator.generate.call_args.args[0]


def test_named_document_repair_locates_original_subject_without_widening_scope():
    query = "仅根据《产品资料(一).docx》介绍企业，不使用其他文件。"
    task = proposal(query)
    task["requirements"][0]["goal_type"] = "knowledge.question_answer"
    task["requirements"][0]["output_intent"] = "answer"
    task["requirements"][0]["subjects"] = []
    repaired = json.loads(json.dumps(task))
    label = "产品资料(一).docx"
    start = query.index(label)
    repaired["requirements"][0]["subjects"] = [
        {
            "subject_id": "document-1",
            "label": label,
            "span": {"start": start, "end": start + len(label)},
        }
    ]
    generator = Generator([task, repaired])
    result = json.loads(
        LlmSemanticUnderstander(generator, contract_version="v2").generate(
            query, [], semantic_goals=("knowledge.question_answer",)
        )
    )
    assert len(generator.calls) == 2
    assert "named_documents" in generator.calls[1] and label in generator.calls[1]
    assert result["goal_candidates"][0]["subject_mentions"][0]["label"] == label
