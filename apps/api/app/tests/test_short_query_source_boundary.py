"""Regressions from the three 2026-10-26 requests; no live model or business data."""

import pytest

from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.rewriter import build_understanding_prompt
from app.domain.query_routing.semantic_task_context import task_prompt
from app.tests.test_semantic_task_context import proposal, runtime


@pytest.mark.parametrize("query", ["你是谁", "你是谁啊？", "会什么", "1+1", "定义熵", "查库存"])
def test_short_standalone_input_reaches_semantic_routing_without_length_clarification(query):
    # The caller has already excluded unrelated history; short is not incomplete.
    plan = ConversationQueryAgent().plan(query, [], [])
    assert plan.action == "pass_through"
    assert plan.router_required
    assert plan.effective_query == query


@pytest.mark.parametrize("query", ["你是谁", "你是谁啊？", "能做什么"])
def test_identity_question_reaches_real_route_plan_instead_of_creating_pending_task(query):
    service, generator, _, _, envelope, packet = runtime(
        query, tasks=[proposal(query, "conversation.social_reply")]
    )
    plan = ConversationQueryAgent().plan(query, [], [])
    result = service.plan(packet=packet.model_copy(update={"query_plan": plan}), envelope=envelope)
    assert result.plan.disposition == "proceed"
    assert result.plan.clarification is None
    assert [g.goal_type for g in result.plan.goals] == ["conversation.social_reply"]
    assert len(generator.calls) == 1


@pytest.mark.parametrize("query", ["它呢？", "改成去年。", "再查一下", "", "   "])
def test_unresolved_context_and_empty_input_still_clarify(query):
    plan = ConversationQueryAgent().plan(query, [], [])
    assert plan.action == "clarify"
    assert not plan.router_required


@pytest.mark.parametrize("version", ["v1", "v2", "compact"])
def test_company_fact_policy_and_general_knowledge_share_all_prompt_paths(version):
    query = "介绍示例企业及其产业布局"
    prompt = (
        task_prompt(query, "", ("conversation.social_reply", "knowledge.question_answer"))
        if version == "compact"
        else build_understanding_prompt(query, [], contract_version=version)
    )
    assert "具体企业的介绍、主营业务、产品、基地和产业布局" in prompt
    assert "不能因为模型可能知道这些公开信息就改走普通回答" in prompt
    assert "数学和代码讲解" in prompt


def test_contradictory_company_subject_repair_keeps_source_decision_before_shape():
    from app.domain.context.rewriter import LlmSemanticUnderstander
    from app.tests.test_semantic_task_context import Generator

    query = "介绍示例企业及其产业布局"
    wrong = proposal(query, "conversation.social_reply")
    wrong["requirements"][0]["subjects"] = [{"subject_id": "s1", "label": "示例企业"}]
    repaired = proposal(query, "knowledge.question_answer", output="answer")
    repaired["requirements"][0]["subjects"] = wrong["requirements"][0]["subjects"]
    generator = Generator([wrong, repaired])
    service, _, _, _, envelope, packet = runtime(query)
    service._goal_routing._understanding._understander = LlmSemanticUnderstander(
        generator, contract_version="v2"
    )
    result = service._goal_routing.route(packet=packet, envelope=envelope)
    assert "不能仅删除subjects" in generator.calls[1]
    assert len(generator.calls) == 2
    candidate = result.resolved.candidate
    assert [g.goal_type for g in candidate.goal_candidates] == ["knowledge.question_answer"]
    assert candidate.goal_candidates[0].subject_mentions[0].label == "示例企业"
