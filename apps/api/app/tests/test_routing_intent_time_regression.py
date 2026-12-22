"""Synthetic regressions for routing-intent-audit-20261024-01 F2/F3."""

from datetime import date

import pytest

from app.domain.analytics.time_model import resolve_time_expression
from app.domain.context.agent import ConversationQueryAgent
from app.schemas.chat import ChatTurn


@pytest.mark.parametrize(
    "query,primary,baseline",
    [
        (
            "比较2025年第二季度和第一季度的销售额",
            (2025, 4, 1, 2025, 6, 30),
            (2025, 1, 1, 2025, 3, 31),
        ),
        (
            "比较2025年第二季度和2024年第二季度的销售额",
            (2025, 4, 1, 2025, 6, 30),
            (2024, 4, 1, 2024, 6, 30),
        ),
        (
            "比较2024年第二季度和2025年第二季度的销售额",
            (2024, 4, 1, 2024, 6, 30),
            (2025, 4, 1, 2025, 6, 30),
        ),
        (
            "以2024年第二季度为基期，2025年第二季度为主期比较销售额",
            (2025, 4, 1, 2025, 6, 30),
            (2024, 4, 1, 2024, 6, 30),
        ),
        (
            "与2024年第二季度相比，2025年第二季度的销售额如何",
            (2025, 4, 1, 2025, 6, 30),
            (2024, 4, 1, 2024, 6, 30),
        ),
        ("2025年第二季度销售额环比第一季度", (2025, 4, 1, 2025, 6, 30), (2025, 1, 1, 2025, 3, 31)),
        (
            "比较2025年上半年和2024年上半年销售额",
            (2025, 1, 1, 2025, 6, 30),
            (2024, 1, 1, 2024, 6, 30),
        ),
    ],
)
def test_discrete_periods_preserve_grain_and_roles(query, primary, baseline):
    result = resolve_time_expression(
        query, reference_date=date(2026, 10, 24), relative_periods=True
    )
    assert result.time_range is not None and result.comparison_time_range is not None
    assert (result.time_range.start, result.time_range.end) == (
        date(*primary[:3]),
        date(*primary[3:]),
    )
    assert (result.comparison_time_range.start, result.comparison_time_range.end) == (
        date(*baseline[:3]),
        date(*baseline[3:]),
    )
    assert result.time_range.timezone == "Asia/Shanghai"


def test_contiguous_quarters_are_one_range():
    result = resolve_time_expression(
        "2025年第一至第二季度销售额", reference_date=date(2026, 10, 24)
    )
    assert result.time_range.start == date(2025, 1, 1)
    assert result.time_range.end == date(2025, 6, 30)
    assert result.comparison_time_range is None


@pytest.mark.parametrize(
    "prefix,end",
    [("前两个月", date(2025, 2, 28)), ("前3个月", date(2025, 3, 31)), ("前13个月", None)],
)
def test_named_year_prefix_months_do_not_fall_back_to_the_full_year(prefix, end):
    result = resolve_time_expression(
        f"查询2025年{prefix}销售订单数", reference_date=date(2026, 11, 10)
    )
    if end is None:
        assert result.time_range is None and result.missing_slots == ["time_range"]
    else:
        assert result.time_range.start == date(2025, 1, 1) and result.time_range.end == end


def test_relative_correction_does_not_replace_product():
    history = [ChatTurn(role="user", content="本轮查询PP在2025年第二季度的销售额，环比第一季度。")]
    plan = ConversationQueryAgent().plan("改成去年。", history, history)
    assert plan.action == "clarify" or (
        "PP" in plan.effective_query
        and "第二季度" in plan.effective_query
        and "销售额" in plan.effective_query
    )


@pytest.mark.parametrize(
    "edit,retained,removed",
    [
        ("再按客户拆一下。", ["PP", "2025年第二季度", "销量", "客户", "Excel"], []),
        ("改成去年。", ["PP", "去年第二季度", "销量", "Excel"], ["2025"]),
        ("改为2024年，季度不变。", ["PP", "2024年第二季度", "销量", "Excel"], ["2025"]),
        (
            "不要环比，改成同比。",
            ["PP", "2025年第二季度", "销量", "同比", "Excel"],
            ["环比", "第一季度"],
        ),
        ("销售额也一起看。", ["PP", "销量", "销售额", "Excel"], []),
        ("不要销售额，只看销量。", ["PP", "销量", "Excel"], ["销售额"]),
    ],
)
def test_independent_user_edits_preserve_other_conditions(edit, retained, removed):
    history = [
        ChatTurn(
            role="user",
            content="查询PP在2025年第二季度的销量和销售额，环比第一季度，导出Excel，先不要查询，只解释需求。",
        ),
        ChatTurn(role="assistant", content="模拟回复：不能作为已确认业务状态。"),
    ]
    plan = ConversationQueryAgent().plan(edit, history, history)
    assert plan.action == "rewrite"
    for token in [*retained, "先不要查询", "只解释需求"]:
        assert token in plan.effective_query
    for token in removed:
        assert token not in plan.effective_query


def test_followup_chain_uses_user_conditions_without_assistant_claims():
    queries = [
        "查询2025年第二季度PP销量，与第一季度环比。",
        "再按客户拆一下。",
        "改成去年。",
        "不要环比，改成同比。",
        "销售额也一起看。",
    ]
    history = [
        turn
        for q in queries
        for turn in (
            ChatTurn(role="user", content=q),
            ChatTurn(role="assistant", content="随便猜测：产品是PE，时间为2020年。"),
        )
    ]
    plan = ConversationQueryAgent().plan("不要销售额，只看销量。", history, history)
    assert plan.action == "rewrite"
    for token in ("PP", "第二季度", "去年", "客户", "同比", "销量"):
        assert token in plan.effective_query
    for token in ("PE", "2020", "销售额", "环比", "第一季度"):
        assert token not in plan.effective_query


def test_real_context_selection_keeps_edit_dependencies_inside_existing_window():
    from app.domain.context.tool import ConversationContextTool
    from app.domain.agent_run.models import AgentRunEnvelope

    history = [
        ChatTurn(role="user", content=q)
        for q in ("查询2025年第二季度PP销量，与第一季度环比。", "再按客户拆一下。", "改成去年。")
    ]
    packet = ConversationContextTool().build_packet(
        full_history=history,
        envelope=AgentRunEnvelope(
            raw_query="不要环比，改成同比。",
            workspace_mode="auto",
            request_id="edit-chain",
            session_id=None,
        ),
    )
    assert packet.selected_count == 3
    assert packet.relevance_reason == "explicit_condition_edit_chain"
    assert all(token in packet.effective_query for token in ("PP", "去年第二季度", "客户", "同比"))
    assert "第一季度" not in packet.effective_query


def test_explicit_edits_recover_user_conditions_outside_working_window():
    from app.domain.agent_run.models import AgentRunEnvelope
    from app.domain.context.tool import ConversationContextTool
    from app.domain.context.rag_adapter import RagConversationContextAdapter

    queries = [
        "查2024年第二季度订单数，按月，只在聊天中展示表格，不生成文件。",
        "改成2025年。",
        "再按客户分组。",
        "不要按月，改成按地区。",
    ]
    history = [
        turn
        for query in queries
        for turn in (
            ChatTurn(role="user", content=query),
            ChatTurn(role="assistant", content="建议改用销售额并导出文件。" * 200),
        )
    ]
    query = "改成2026年。"
    packet = ConversationContextTool(memory_config={"max_effective_turns": 2}).build_packet(
        full_history=history,
        envelope=AgentRunEnvelope(
            raw_query=query, workspace_mode="auto", request_id="edit-chain-long", session_id=None
        ),
    )
    rag = RagConversationContextAdapter().adapt(packet)
    assert rag.query_plan.action == "rewrite"
    assert (
        rag.effective_query
        == "查2026年第二季度订单数，按地区，只在聊天中展示表格，不生成文件；再按客户分组。"
    )
    assert history[0].content == queries[0]


def test_grouping_change_requires_one_target_unless_the_old_group_is_named():
    base = ChatTurn(role="user", content="查询2025年第二季度订单数，按月。")
    addition = ChatTurn(role="user", content="再按地区分组。")
    edit = "把分组改成按客户分组。"
    agent = ConversationQueryAgent()
    assert agent.plan(edit, [base], [base]).effective_query == "查询2025年第二季度订单数，按客户。"
    assert agent.plan(edit, [base, addition], [base, addition]).action == "clarify"
    assert (
        agent.plan(addition.content, [base, addition], [base, addition]).effective_query.count(
            "按地区"
        )
        == 1
    )
    assert agent.plan(
        "不要按月，改成按客户。", [base, addition], [base, addition]
    ).effective_query == ("查询2025年第二季度订单数，按客户；再按地区分组。")


def test_explicit_independent_baseline_conflict_requires_clarification():
    history = [ChatTurn(role="user", content="2025年第二季度销售额，环比2024年第四季度。")]
    plan = ConversationQueryAgent().plan("不要环比，改成同比。", history, history)
    assert plan.action == "clarify"


@pytest.mark.parametrize(
    "addition", ["保留按月，再增加公司维度。", "再添加公司分组。", "新增公司维度。"]
)
def test_add_then_exclusively_replace_grouping_preserves_task_conditions(addition):
    agent = ConversationQueryAgent()
    base = ChatTurn(
        role="user", content="统计2025年第二季度订单数，按月，只在聊天中展示表格，不生成文件。"
    )
    added = agent.plan(addition, [base], [base])
    assert added.action == "rewrite"
    assert "按月" in added.effective_query and "按公司" in added.effective_query
    history = [base, ChatTurn(role="user", content=addition)]
    final = agent.plan("不要按月了，改成只按公司。", history, history)
    assert final.action == "rewrite" and "按月" not in final.effective_query
    assert final.effective_query.count("按公司") == 1
    assert all(
        text in final.effective_query
        for text in ("2025年", "第二季度", "订单数", "不生成文件", "只在聊天")
    )
    assert agent.plan(addition, history, history).effective_query.count("按公司") == 1


def test_grouping_retention_conflict_and_missing_task_clarify():
    agent = ConversationQueryAgent()
    base = ChatTurn(role="user", content="统计2025年第二季度订单数，按月。")
    assert agent.plan("保留按地区，再增加公司维度。", [base], [base]).action == "clarify"
    assert agent.plan("增加公司维度。", [], []).action == "clarify"
    constrained = ChatTurn(
        role="user", content="统计订单数，按月，按要求保留金额单位；再按公司分组。"
    )
    assert (
        agent.plan("不要按月了，改成只按公司。", [constrained], [constrained]).action == "clarify"
    )


def test_explicit_topic_switch_does_not_inherit_business_conditions():
    history = [ChatTurn(role="user", content="查询2025年PP销量并导出Excel，先不要执行。")]
    query = "换个问题，今天几号？"
    plan = ConversationQueryAgent().plan(query, history, history)
    assert plan.effective_query == query


@pytest.mark.parametrize("year", [2024, 2025])
@pytest.mark.parametrize("operator", ["环比", "同比"])
def test_year_edit_preserves_quarter_and_recomputes_implicit_baseline(year, operator):
    from app.domain.analytics.planner import AnalyticsPlanner, comparison_time_range

    history = [ChatTurn(role="user", content=f"查询2025年第二季度销售额{operator}。")]
    query = (
        ConversationQueryAgent().plan(f"改为{year}年，季度不变。", history, history).effective_query
    )
    time = resolve_time_expression(query, reference_date=date(2026, 10, 24), relative_periods=True)
    assert time.time_range.start == date(year, 4, 1)
    # The existing planner owns the implicit comparison operation, not a copied old date.
    decision = AnalyticsPlanner(
        reference_date=date(2026, 10, 24), environment="smoke", relative_time_enabled=True
    ).decide(query, role="admin")
    assert decision.plan is not None
    assert decision.plan.time_range.start == date(year, 4, 1)
    baseline = comparison_time_range(decision.plan)
    assert baseline.start == (date(year, 1, 1) if operator == "环比" else date(year - 1, 4, 1))
    assert baseline.end == (date(year, 3, 31) if operator == "环比" else date(year - 1, 6, 30))
