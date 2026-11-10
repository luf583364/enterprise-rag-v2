"""Source-boundary wiring regressions; scripted candidates do not score a live model."""

import logging

import pytest

from app.application.query_routing.goal_routing_service import MultiGoalRoutingCandidateV1
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.context.rewriter import LlmSemanticUnderstander, build_understanding_prompt
from app.domain.query_routing.intent_taxonomy import QUERY_SOURCE_BOUNDARY_RULES
from app.domain.query_routing.semantic_task_context import task_prompt
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_goal_routing_service import _envelope, _packet, _service
from app.tests.test_semantic_task_context import Generator, proposal


@pytest.mark.parametrize("version", ["v1", "v2", "compact"])
def test_all_prompt_paths_share_the_source_boundary(version):
    query = "翻译这句话：Good morning"
    prompt = (
        task_prompt(
            query,
            "user: 查询公司的销售数据",
            ("conversation.social_reply", "knowledge.question_answer"),
        )
        if version == "compact"
        else build_understanding_prompt(query, [], contract_version=version)
    )
    assert QUERY_SOURCE_BOUNDARY_RULES in prompt
    assert "文学作品的默写或背诵" in prompt
    assert "明确要求从内部资料中查找、引用、核对" in prompt
    assert "普通回答与内部查询并存时保留各自目标" in prompt
    assert "数量与格式保留在原文需求中" in prompt
    assert query in prompt


@pytest.mark.parametrize(
    "query",
    [
        "默写一遍醉翁亭记",
        "背诵岳阳楼记全文",
        "解释勾股定理并举例",
        "翻译这句话：Good morning",
        "写一段祝福同事生日快乐的话",
        "给我20条提高办公效率的建议，按序号列出",
        "给我5条会议建议，用表格展示",
        "把这段公开文字概括成3点：先列任务，再明确优先级，最后逐项检查。",
    ],
)
def test_general_candidate_reaches_the_existing_zero_tool_route(query, caplog):
    generator = Generator([proposal(query, "conversation.social_reply", output="answer")])
    service = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    service._multi_goal_route_entry_enabled = True
    service._semantic_task_context_enabled = True
    with caplog.at_level(logging.INFO, logger="app.application.query_routing.goal_routing_service"):
        result = service.route(
            packet=_packet(query), envelope=_envelope(query, workspace_preference="auto")
        )
    assert result.handling_action == "direct_answer_no_tools"
    assert [g.goal_type for g in result.goals] == ["conversation.social_reply"]
    assert "DIRECT_ANSWER_NO_TOOLS" in result.reason_codes
    assert QUERY_SOURCE_BOUNDARY_RULES in generator.calls[0]
    assert "query_rewritten=False" in caplog.text
    assert query not in caplog.text


@pytest.mark.parametrize(
    "query, output",
    [
        ("根据内部培训资料核对古文原文", "answer"),
        ("翻译内部采购合同中的付款条款", "answer"),
        ("总结公司请假制度", "summary"),
        ("比较知识库中两份文档的用途和重点", "comparison"),
        ("对照两份内部合同的条款差异并引用", "comparison"),
    ],
)
def test_private_source_candidate_still_requires_governed_execution(query, output):
    generator = Generator([proposal(query, "knowledge.question_answer", output=output)])
    service = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    service._multi_goal_route_entry_enabled = True
    service._semantic_task_context_enabled = True
    result = service.route(
        packet=_packet(query), envelope=_envelope(query, workspace_preference="auto")
    )
    assert isinstance(result, MultiGoalRoutingCandidateV1)
    assert [g.goal_type for g in result.resolved.candidate.goal_candidates] == [
        "knowledge.question_answer"
    ]
    assert result.resolved.candidate.goal_candidates[0].output_intent == output
    assert "comparison_basis" not in result.resolved.goal_resolutions[0].missing_requirements


def test_context_rewrite_is_observable_without_logging_the_query(caplog):
    query, effective = "它有什么优势", "虚构企业甲的产品有什么优势"
    generator = Generator([proposal(effective, "knowledge.question_answer", output="answer")])
    service = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    service._multi_goal_route_entry_enabled = True
    service._semantic_task_context_enabled = True
    with caplog.at_level(logging.INFO, logger="app.application.query_routing.goal_routing_service"):
        result = service.route(
            packet=_packet(query, effective_query=effective), envelope=_envelope(query)
        )
    assert isinstance(result, MultiGoalRoutingCandidateV1)
    assert "query_rewritten=True" in caplog.text
    assert effective not in caplog.text
    assert query not in caplog.text


def test_mixed_general_and_private_requirements_do_not_become_a_zero_tool_answer():
    first, second = "解释勾股定理；", "再查公司的请假制度"
    query = first + second
    candidate = proposal(query, "conversation.social_reply", output="answer")
    candidate["requirements"][0]["span"]["end"] = len(first)
    candidate["requirements"].append(
        {
            "goal_type": "knowledge.question_answer",
            "span": {"start": len(first), "end": len(query)},
            "output_intent": "answer",
        }
    )
    generator = Generator([candidate])
    service = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    service._multi_goal_route_entry_enabled = True
    service._semantic_task_context_enabled = True
    result = service.route(
        packet=_packet(query), envelope=_envelope(query, workspace_preference="auto")
    )
    assert isinstance(result, MultiGoalRoutingCandidateV1)
    assert [g.goal_type for g in result.resolved.candidate.goal_candidates] == [
        "conversation.social_reply",
        "knowledge.question_answer",
    ]


@pytest.mark.parametrize(
    "repaired_goal", ["conversation.social_reply", "knowledge.question_answer", None]
)
def test_contradictory_ordinary_subject_is_repaired_or_rejected(repaired_goal):
    query = "样本作者还有什么代表作？"
    invalid = proposal(query, "conversation.social_reply", output="answer")
    invalid["requirements"][0]["subjects"] = [{"subject_id": "s1", "label": "样本作者"}]
    repaired = proposal(query, repaired_goal, output="answer") if repaired_goal else invalid
    if repaired_goal == "knowledge.question_answer":
        repaired["requirements"][0]["subjects"] = invalid["requirements"][0]["subjects"]
    generator = Generator([invalid, repaired])
    service = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    service._multi_goal_route_entry_enabled = True
    service._semantic_task_context_enabled = True
    result = service.route(packet=_packet(query), envelope=_envelope(query))
    assert len(generator.calls) == 2
    assert "ordinary_reply_subjects_must_be_empty" in generator.calls[1]
    if repaired_goal == "conversation.social_reply":
        assert result.handling_action == "direct_answer_no_tools"
    elif repaired_goal:
        assert isinstance(result, MultiGoalRoutingCandidateV1)
        assert result.resolved.candidate.goal_candidates[0].subject_mentions[0].label == "样本作者"
    else:
        assert result.status == "reject"
        assert "SEMANTIC_TASK_CANDIDATE_INVALID" in result.reason_codes


@pytest.mark.parametrize("output", ["list", "summary"])
@pytest.mark.parametrize("repair", [True, False])
def test_ordinary_presentation_uses_bounded_repair_without_relaxing_the_direct_guard(
    output, repair
):
    query = (
        "给我20条提高办公效率的通用建议"
        if output == "list"
        else "把这段公开文字概括成3点：先列任务，再明确优先级，最后逐项检查。"
    )
    invalid = proposal(query, "conversation.social_reply", output=output)
    corrected = proposal(query, "conversation.social_reply", output="answer") if repair else invalid
    generator = Generator([invalid, corrected])
    service = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    service._multi_goal_route_entry_enabled = True
    service._semantic_task_context_enabled = True
    planner = RoutePlanService(
        goal_routing=service,
        validator=RoutePlanValidator(service._goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=service._clock,
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
    )
    result = planner.plan(packet=_packet(query), envelope=_envelope(query))
    assert len(generator.calls) == 2
    assert "ordinary_reply_output_must_be_answer" in generator.calls[1]
    assert query in generator.calls[1]
    if repair:
        assert result.plan.disposition == "proceed"
        assert "DIRECT_ANSWER_NO_TOOLS" in result.reason_codes
        assert result.multi_goal_handoff is None
    else:
        assert result.plan.disposition == "reject"
        assert "SEMANTIC_TASK_CANDIDATE_INVALID" in result.reason_codes


@pytest.mark.parametrize("repair", [True, False])
def test_ordinary_incomplete_span_uses_bounded_repair(repair):
    """Paired live writing requests exposed this shape; older candidates remain unknown."""
    query = "写一段50字左右的春天描写。"
    invalid = proposal(query, "conversation.social_reply", output="answer")
    invalid["requirements"][0]["span"]["end"] -= 1
    corrected = proposal(query, "conversation.social_reply", output="answer") if repair else invalid
    generator = Generator([invalid, corrected])
    service = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    service._multi_goal_route_entry_enabled = True
    service._semantic_task_context_enabled = True
    planner = RoutePlanService(
        goal_routing=service,
        validator=RoutePlanValidator(service._goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=service._clock,
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
    )
    result = planner.plan(packet=_packet(query), envelope=_envelope(query))
    assert len(generator.calls) == 2
    assert "上次候选未通过校验" in generator.calls[1]
    assert query in generator.calls[1]
    assert result.multi_goal_handoff is None
    if repair:
        assert result.plan.disposition == "proceed"
        assert "DIRECT_ANSWER_NO_TOOLS" in result.reason_codes
    else:
        assert result.plan.disposition == "reject"
        assert "SEMANTIC_TASK_CANDIDATE_INVALID" in result.reason_codes
