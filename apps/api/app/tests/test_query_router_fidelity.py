"""Synthetic, unfrozen regressions for shared Query Routing fidelity defects."""

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.domain.agent_run.models import AgentRunEnvelope
from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.query_plan import QueryPlan
from app.domain.context.rewriter import (
    LlmQueryRewriter,
    build_query_plan_prompt,
    build_understanding_prompt,
    parse_query_plan,
    parse_rewrite,
)
from app.domain.context.tool import ConversationContextTool
from app.domain.db.slots import extract_slots
from app.domain.network_policy.errors import EgressPolicyDenied


def _history(*queries):
    from app.schemas.chat import ChatTurn

    return [ChatTurn(role="user", content=query) for query in queries]


@pytest.mark.parametrize("year", [1999, 2024, 2040])
@pytest.mark.parametrize("query", ["那{year}年呢？", "不是{year}年成立吗？", "在{year} 年成立"])
def test_calendar_expression_cannot_create_a_brand_slot(year, query):
    slots = extract_slots(query.format(year=year))
    assert slots.brand_number is None
    assert not slots.has_valid_slot


@pytest.mark.parametrize("brand", ["T03", "T300", "ZT7H", "中简ZT7H", "碳纤300"])
def test_calendar_guard_keeps_explicit_brands_and_order_priority(brand):
    slots = extract_slots(f"2024年查询牌号{brand}的库存")
    assert slots.brand_number == brand
    order = extract_slots(f"2024年订单RD1731801090025，牌号{brand}")
    assert order.order_number == "RD1731801090025"
    assert order.brand_number is None


@pytest.mark.parametrize("company", ["宝武碳业", "日本东丽", "样本化工有限公司"])
def test_subject_replacement_keeps_attribute_and_unchanged_constraints(company):
    previous = "东华能源的法人是谁？仅查询子公司，金额单位万元，不比较母公司。"
    history = _history(previous)
    agent = ConversationQueryAgent()
    plan = agent.plan(f"我说的是{company}", history, history)
    assert plan.conversation_action == "continue_topic"
    assert plan.effective_query == previous.replace("东华能源", company, 1)
    packet = ConversationContextTool().build_packet(
        envelope=AgentRunEnvelope(
            request_id="fidelity",
            session_id="session",
            release_id="release",
            workspace_mode="knowledge",
            raw_query=f"我说的是{company}",
        ),
        full_history=history,
    )
    assert packet.effective_query == plan.effective_query
    assert packet.query_plan.raw_query == f"我说的是{company}"


def test_two_subject_switches_reconstruct_from_user_turns_without_assistant_guess():
    history = _history("东华能源的法人是谁？不比较母公司。", "我说的是宝武碳业")
    from app.schemas.chat import ChatTurn

    history.append(ChatTurn(role="assistant", content="助手猜测主体是其它企业。"))
    plan = ConversationQueryAgent().plan("我是说日本东丽", history, history)
    assert plan.effective_query == "日本东丽的法人是谁？不比较母公司。"
    feedback_history = [*history, *_history("我是说日本东丽")]
    verdict = QueryPlan(
        raw_query="这个答案不对",
        action="rewrite",
        relation_type="recent_context_followup",
        effective_query="不能采用模型改写",
        history_scope="recent",
        conversation_action="correct_previous_answer",
    )
    feedback = ConversationQueryAgent(SimpleNamespace(plan=lambda *args: verdict)).plan(
        "这个答案不对", feedback_history, feedback_history
    )
    assert feedback.conversation_action == "correct_previous_answer"
    assert feedback.effective_query == plan.effective_query


@pytest.mark.parametrize("year", [2024, 2025, 2030])
@pytest.mark.parametrize("query", ["那{year}年呢？", "我说的是{year}年销售额"])
def test_year_replacement_keeps_subject_metric_units_and_negation(year, query):
    previous = "东华能源的2023年销售额是多少？仅查询子公司，金额单位万元，不比较母公司。"
    history = _history(previous)
    plan = ConversationQueryAgent().plan(query.format(year=year), history, history)
    assert plan.action == "rewrite"
    assert plan.effective_query == previous.replace("2023年", f"{year}年", 1)
    assert "2023" not in plan.effective_query


def test_negated_year_remains_a_proposed_value_to_check():
    history = _history("东华能源是什么时候成立的？")
    query = "不是2024年成立吗？"
    plan = ConversationQueryAgent().plan(query, history, history)
    assert plan.effective_query == "东华能源" + query
    assert plan.conversation_action == "continue_topic"


@pytest.mark.parametrize("predicate", ["生产", "制造"])
@pytest.mark.parametrize("reply", ["宝武碳业呢？", "我说的是宝武碳业"])
def test_subject_boundary_cannot_consume_the_product_attribute(predicate, reply):
    previous = f"新创碳谷{predicate}什么型号的碳纤维？"
    history = _history(previous)
    plan = ConversationQueryAgent().plan(reply, history, history)
    assert plan.effective_query == previous.replace("新创碳谷", "宝武碳业", 1)


def test_predicate_character_inside_full_company_name_is_not_a_boundary():
    history = _history("样本生产资料有限公司的法人是谁？")
    plan = ConversationQueryAgent().plan("我说的是宝武碳业", history, history)
    assert plan.effective_query == "宝武碳业的法人是谁？"


@pytest.mark.parametrize("query", ["不是母公司，是子公司", "我说的是子公司", "那2024年呢？"])
def test_unresolved_replacement_cannot_be_guessed_by_a_model(query):
    calls = []
    planner = SimpleNamespace(plan=lambda *args: calls.append(args))
    history = _history("东华能源和宝武碳业的法人分别是谁？")
    plan = ConversationQueryAgent(planner).plan(query, history, history)
    assert plan.action == "clarify"
    assert calls == []


def _candidate(original, effective, *, action="rewrite"):
    return dict(
        raw_query=original,
        action=action,
        relation_type="standalone" if action == "pass_through" else "recent_context_followup",
        effective_query=effective,
        history_scope="none" if action == "pass_through" else "recent",
        confidence=0.99,
    )


def test_pass_through_allows_outer_whitespace_but_no_semantic_change():
    original = "请核对东华能源成立年份"
    assert QueryPlan(**_candidate(" " + original, original + " ", action="pass_through"))
    invalid = _candidate(original, "介绍东华能源", action="pass_through")
    with pytest.raises(ValidationError):
        QueryPlan(**invalid)
    assert parse_query_plan(json.dumps(invalid), original=original) is None


@pytest.mark.parametrize("pronoun", ["他", "她", "他们", "她们", "它", "它们"])
def test_person_and_object_pronouns_allow_subject_resolution_without_losing_the_request(pronoun):
    original = f"{pronoun}还有什么代表作？"
    effective = "样本作者还有什么代表作？"
    assert parse_query_plan(json.dumps(_candidate(original, effective)), original=original)
    assert (
        parse_query_plan(
            json.dumps(_candidate(original, "样本作者是什么职业？")), original=original
        )
        is None
    )


def test_query_plan_prompt_requires_insertion_only_continuation():
    prompt = build_query_plan_prompt("把刚才的说明概括成3点。", _history("这是一段公开样例说明。"))
    for requirement in ("continue_topic", "只插入", "不删除", "不改写", "数量", "单位", "否定"):
        assert requirement in prompt


@pytest.mark.parametrize("method", ["plan", "rewrite"])
@pytest.mark.parametrize(
    "change",
    [None, ("3点", "5点"), ("万元", "元"), ("不比较", "比较"), ("概括", "翻译")],
    ids=["insertion", "quantity", "unit", "negation", "operation"],
)
def test_embedded_reference_fidelity_matches_parsers_and_typed_or_legacy_planners(change, method):
    original = "把刚才的说明概括成3点，金额单位万元，不比较母公司。"
    effective = original.replace("刚才的说明", "刚才的说明（公开样例）")
    if change is not None:
        effective = effective.replace(*change)
    parsed = parse_query_plan(json.dumps(_candidate(original, effective)), original=original)
    legacy = parse_rewrite(
        json.dumps(dict(rewritten=True, standalone_query=effective)), original=original
    )
    if change is None:
        assert parsed is not None and parsed.effective_query == effective
        assert legacy == effective
    else:
        assert parsed is None
        assert legacy is None

    history = _history("这是一段公开样例说明。")
    calls = []

    def planner(query, selected_history):
        calls.append((query, selected_history))
        return QueryPlan(**_candidate(original, effective)) if method == "plan" else effective

    plan = ConversationQueryAgent(SimpleNamespace(**{method: planner})).plan(
        original, history, history
    )
    assert calls == [(original, history)]
    if change is None:
        assert plan.action == "rewrite"
        assert plan.conversation_action == "continue_topic"
        assert plan.effective_query == effective
    else:
        assert plan.action == "clarify"
        assert plan.rule_hit == "llm_fallback_context_dependent"


@pytest.mark.parametrize("query", ["他还有什么代表作？", "她有哪些作品？"])
def test_unresolved_person_reference_is_not_treated_as_a_complete_new_question(query):
    plan = ConversationQueryAgent(SimpleNamespace(plan=lambda *args: None)).plan(
        query, _history("介绍样本作者"), _history("介绍样本作者")
    )
    assert plan.action == "clarify"


@pytest.mark.parametrize(
    "original,effective",
    [
        ("它的法人是谁？", "东华能源的成立时间是什么"),
        ("那2024年销售额呢？单位万元，不比较母公司", "东华能源2025年销售额，单位元，比较母公司"),
        ("它不是2024年成立吗？", "东华能源2024年成立吗"),
    ],
)
def test_rewrite_rejects_dropped_attributes_values_units_and_negation(original, effective):
    assert parse_query_plan(json.dumps(_candidate(original, effective)), original=original) is None
    assert (
        parse_rewrite(
            json.dumps(dict(rewritten=True, standalone_query=effective)), original=original
        )
        is None
    )


def test_invalid_candidate_fallback_uses_original_or_clarifies_without_retry():
    for original, action in [
        ("东华能源的法人是谁？", "pass_through"),
        ("它的法人是谁？", "clarify"),
    ]:
        calls = []

        def planner(query, history):
            calls.append(query)
            return QueryPlan.model_construct(
                **_candidate(query, "介绍东华能源", action="pass_through")
            )

        history = _history("介绍一下日本东丽")
        plan = ConversationQueryAgent(SimpleNamespace(plan=planner)).plan(
            original, history, history
        )
        assert plan.action == action
        assert plan.effective_query == (original if action == "pass_through" else None)
        assert calls == [original]


@pytest.mark.parametrize("method", ["plan", "rewrite"])
def test_model_failure_preserves_permission_denial(method):
    denied = EgressPolicyDenied("egress_source_denied")

    def fail(*args):
        raise denied

    history = _history("介绍日本东丽")
    with pytest.raises(EgressPolicyDenied) as caught:
        ConversationQueryAgent(SimpleNamespace(**{method: fail})).plan(
            "它的法人是谁？", history, history
        )
    assert caught.value is denied


@pytest.mark.parametrize("position", [0, 1, 2])
def test_selected_user_conditions_survive_memory_and_both_prompts(position):
    constraint = "仅查询子公司，金额单位万元，不比较母公司。"
    parts = ["请查询东华能源2023年销售额。", "背景说明。" * 70]
    parts.insert(position, constraint)
    query = "".join(parts)
    history = _history(query)
    packet = ConversationContextTool(
        memory_config={
            "summary_threshold_tokens": 1,
            "long_answer_summary_threshold_tokens": 2,
            "max_memory_tokens": 4000,
        }
    ).build_packet(
        envelope=AgentRunEnvelope(
            request_id="fidelity",
            session_id="session",
            release_id="release",
            workspace_mode="knowledge",
            raw_query="那2024年呢？",
        ),
        full_history=history,
    )
    assert packet.selected_turns[0].content == query
    assert constraint in packet.effective_query
    assert query in build_query_plan_prompt("那2024年呢？", packet.selected_turns)
    assert query in build_understanding_prompt(packet.effective_query, packet.selected_turns)


def test_over_budget_history_is_not_silently_truncated_or_sent_to_model():
    history = _history("请查询东华能源。" + "背景" * 1100 + "不比较母公司")
    with pytest.raises(ValueError, match="QUERY_HISTORY_BUDGET_EXCEEDED"):
        build_query_plan_prompt("它的法人是谁？", history)
    calls = []
    rewriter = LlmQueryRewriter(SimpleNamespace(generate=lambda *args: calls.append(args)))
    plan = ConversationQueryAgent(rewriter).plan("它的法人是谁？", history, history)
    assert plan.action == "clarify"
    assert calls == []


def test_oversized_legacy_rewrite_is_rejected_without_truncating_a_condition():
    original = "它的法人是谁？"
    effective = "背景" * 300 + "它的法人是谁？不比较母公司"
    assert (
        parse_rewrite(
            json.dumps(dict(rewritten=True, standalone_query=effective)), original=original
        )
        is None
    )
