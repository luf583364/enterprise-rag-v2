"""Metamorphic checks with synthetic files. No golden answers, DB or model service."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.domain.context.rewriter import LlmSemanticUnderstander
from app.domain.context.temporary_attachment_scope import TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
from app.domain.query_routing.attachment_order_question import (
    OrderIntentProposal,
    attachment_order_question,
)
from app.domain.query_routing.route_plan import GoalSpec
from app.tests.test_attachment_order_calculation import ORDERS, _run
from app.tests.test_p6_attachment_single_goal_recovery import _candidate, _case
from app.tests.test_semantic_task_context import Generator, proposal


# Only the totals in the three selected calendar months may affect the answer.
@pytest.mark.parametrize("year,amounts", [(2029, (2, 5, 1)), (2031, (9, 0, 7)), (2021, (6, 1, 24))])
@pytest.mark.parametrize(
    "question",
    [
        "请统计{year}年1月至3月的销售额合计",
        "帮我算一下{year}年1月至3月销售额合计",
        "{year}年1月到3月的销售额加起来是多少万元",
        "销售金额总计，{year}年前三个月。",
        "按附件，{year}年第一季度一共卖了多少钱？",
        "{year}Q1的销售总额是多少？",
    ],
)
def test_interval_rephrasing_and_data_changes(tmp_path, monkeypatch, year, amounts, question):
    file = tmp_path / f"book-{year}.csv"
    rows = [(i * 10000, f"{year}-{m:02}-17", f"P{m}") for m, i in enumerate(amounts, 1)]
    rows.insert(1, (810000, f"{year}-04-01", "EXTRA"))
    file.write_text(
        "sales_amount_cny,sale_date,order_id\n"
        + "".join(f"{value},{day},{ref}\n" for value, day, ref in reversed(rows)),
        encoding="utf8",
    )
    query = question.format(year=year)
    intent = attachment_order_question(query)
    assert intent and intent.month == date(year, 1, 1) and intent.through == date(year, 3, 1)
    answer = _run(tmp_path, monkeypatch, query, file)
    assert f"合计为销售额 {sum(amounts)} 万元" in answer
    for m, i in enumerate(amounts, 1):
        assert f"{year}年{m}月 销售额 {i} 万元" in answer
    assert "81 万元" not in answer


@pytest.mark.parametrize(
    "template",
    [
        "{period}销售额合计",
        "请问附件中{period}销售金额是多少万元？",
        "帮我统计一下{period}的销售额",
        "销售总额，{period}",
        "{period}卖了多少钱？",
    ],
)
def test_monthly_equivalence_and_unsupported_modifiers(template):
    for period in ("2022年三月", "2022年03月份", "2022-03"):
        query = template.format(period=period)
        expected = attachment_order_question("2022年3月销售额合计")
        assert expected is not None and attachment_order_question(query) == expected
        for condition in (
            "不含退货",
            "只统计华北",
            "取平均",
            "不包括客户乙",
            "只看含税订单",
            "另算利润",
        ):
            assert attachment_order_question(query + "，" + condition) is None


@pytest.mark.parametrize(
    "basis,aliases",
    [
        ("同比", ("同比", "与去年同期相比", "较上年同月", "对比去年同期", "和上年同期相比")),
        ("环比", ("环比", "与上月相比", "较上个月", "对比上月", "和上个月相比")),
    ],
)
def test_comparison_equivalence(basis, aliases):
    for alias in aliases:
        q = attachment_order_question(f"2029年4月销售金额{alias}变化率")
        assert q and q.comparisons == (basis,) and q.month == date(2029, 4, 1)


def _route_intent(query, hint, compact):
    goal = TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    response = proposal(query, goal, output="summary") if compact else _candidate(query)
    response["requirements" if compact else "goal_candidates"][0]["order_intent"] = hint
    provider = Generator([response])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    routing, _, _, _, envelope, packet = _case(query=query)
    routing._order_calculation_enabled = True
    routing._understanding._understander = model
    routing._semantic_task_context_enabled = compact
    routing.attachment_shipment_continuation_enabled = compact
    result = routing.route(packet=packet, envelope=envelope)
    assert len(provider.calls) == 1 and "row_scope" in provider.calls[0]
    assert result.status == "proceed", result.reason_codes
    (resolved,) = result.goals
    return resolved


@pytest.mark.parametrize("compact", [True, False])
def test_semantic_projection_and_replay_validation(compact):
    query = "2032年五月卖出去了多少钱？"
    hint = dict(period="2032年五月", metric="卖出去了多少钱", operation="sum", comparisons=[])
    resolved = _route_intent(query, hint, compact)
    question = resolved.attachment_order_question
    assert (
        question
        and question.month == date(2032, 5, 1)
        and question.proposal.metric == hint["metric"]
    )
    assert (
        question.operation == "sum"
        and question.metric == "sales_amount_cny"
        and question.unit == "万元"
    )
    saved = resolved.model_dump(mode="json")
    assert GoalSpec.model_validate(saved) == resolved
    saved["attachment_order_question"]["month"] = "2032-06-01"
    with pytest.raises(ValidationError, match="ATTACHMENT_ORDER_INTENT_MISMATCH"):
        GoalSpec.model_validate(saved)


@pytest.mark.parametrize(
    "change",
    [
        {"period": "2021年7月"},
        {"metric": "毛利额"},
        {"operation": "compare", "comparisons": ["环比"]},
    ],
)
def test_model_cannot_invent_an_order_slot_or_erase_filters(change):
    query = "2021年8月销售了多少钱"
    values = dict(metric="销售了多少钱", period="2021年8月", operation="sum")
    assert (
        attachment_order_question(query, proposal=OrderIntentProposal(**(values | change))) is None
    )
    assert (
        attachment_order_question("仅限线上订单，" + query, proposal=OrderIntentProposal(**values))
        is None
    )


def test_disabled_route_keeps_old_serialized_shape():
    query = "2029年3月销售额合计"
    routing, _, _, _, envelope, packet = _case(query=query)
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "proceed" and len(result.goals) == 1
    assert "attachment_order_question" not in result.goals[0].model_dump(mode="json")


def test_deterministic_operands_do_not_depend_on_candidate_wording():
    query = "2030年10月销售金额环比"
    hint = OrderIntentProposal(
        period="2030年10月", metric="销售金额", operation="compare", comparisons=("环比",)
    )
    resolved = attachment_order_question(query, proposal=hint)
    conflicting = attachment_order_question(
        query, proposal=hint.model_copy(update={"comparisons": ("同比",)})
    )
    assert resolved.proposal == hint and conflicting.proposal is None
    assert resolved.calculation_terms() == conflicting.calculation_terms()
    assert resolved.calculation_terms().comparisons == ("环比",)
    assert "proposal" not in resolved.calculation_terms().model_dump()


@pytest.mark.parametrize(
    "query",
    [
        "2031年1月至3月，不含退款的销售额合计",
        "2031年1月至3月销售额合计，另列利润",
        "2031年1月至3月销售额合计，单位美元",
        "2031年1月和3月销售额合计",
        "2031年1、2月销售额合计",
        "2031年1， 2月销售额合计",
        "2031年1 2月销售额合计",
        "2031年2月30日销售额",
        "2031年第一季度销售额合计，只看仓库一",
        "2031年2月销售额，不要合计",
        "2031年1月至3月销售额，按去年价格计算",
    ],
)
def test_ordinary_route_cannot_drop_an_unhandled_constraint(query):
    response = _candidate(query)
    response["goal_candidates"][0].update(
        standalone_query="2031年1月至3月销售额合计",
        order_intent=dict(period="2031年1月至3月", metric="销售额", operation="sum"),
    )
    routing, _, _, _, envelope, packet = _case(query=query, response=response)
    routing._order_calculation_enabled = True
    result = routing.route(packet=packet, envelope=envelope)
    assert all(goal.attachment_order_question is None for goal in result.goals)


@pytest.mark.parametrize(
    "source",
    ["依据这份文件", "按我刚才上传的销售订单明细表", "从附件里的记录", "就用这个 CSV", ""],
)
@pytest.mark.parametrize(
    "measure",
    ["请把{period}的销售额合起来算", "销售金额在{period}一共是多少", "{period}总销售额有多少"],
)
@pytest.mark.parametrize(
    "unit",
    ["金额请用万元表示", "单位为人民币万元", "换算到万元", "以万元为单位", ""],
)
def test_orthogonal_order_slots(source, measure, unit):
    expected = attachment_order_question("2033年11月销售额")
    assert expected
    question = measure.format(period="2033年11月")
    for clauses in ((source, question, unit), (unit, question, source), (question, source, unit)):
        query = "，".join(clauses)
        assert attachment_order_question(query) == expected
        assert attachment_order_question(query + "，按渠道") is None


@pytest.mark.parametrize(
    "baseline,expected",
    [
        ("与2031年12月相比", "环比"),
        ("相对于2031年1月份", "同比"),
        ("比上一个月", "环比"),
        ("跟上一年同一个月比较", "同比"),
        ("与2032年12月相比", None),
        ("与2031年11月相比", None),
        ("与12月相比", None),
        ("同比对比2031年12月", None),
        ("比2031年1月15日", None),
        ("比上一季度", None),
        ("和2031年12月", None),
    ],
)
def test_explicit_reference_period_is_checked_against_the_requested_month(baseline, expected):
    resolved = attachment_order_question(f"2032年1月的销售额{baseline}变动多少万元")
    if expected:
        assert resolved and resolved.comparisons == (expected,)
    else:
        assert resolved is None


@pytest.mark.parametrize(
    "period", ["2033年11月至2034年1月", "2033-11 至 2034-01", "2033/11 到 2034/01"]
)
def test_interval_and_comparison_have_distinct_semantics(period):
    resolved = attachment_order_question(f"请把{period}期间的销售额合计一下")
    assert resolved and resolved.month == date(2033, 11, 1)
    assert resolved.through == date(2034, 1, 1)
    for extra in ("按周", "同比", "只要北区", "不包括最后一个月"):
        assert attachment_order_question(f"{period}的销售额合计，{extra}") is None


def test_source_description_does_not_absorb_detail_output_or_unknown_measures():
    query = "2035年8月销售金额"
    by_source = attachment_order_question(f"根据这份销售明细，核对{query}")
    assert by_source and not by_source.details
    for detail in ("订单明细", "订单编号", "行号"):
        requested = attachment_order_question(f"列出{query}的{detail}")
        assert requested and requested.details
    for condition in ("，并按业务员列示", "，卖了多少吨", "，卖了多少", "，算一笔订单"):
        assert attachment_order_question(query + condition) is None


def test_explicit_comparison_on_another_year_uses_verified_baseline(tmp_path, monkeypatch):
    path = tmp_path / "ledger.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny\n"
        "R1,2034-01-03,20000\nR2,2034-12-31,80000\nR3,2035-01-01,60000\n",
        encoding="utf8",
    )
    for comparison, prior, difference in (
        ("2034年12月", "2034-12", "环比减少 2 万元"),
        ("2034年1月", "2034-01", "同比增加 4 万元"),
    ):
        answer = _run(
            tmp_path / prior, monkeypatch, f"2035年1月销售额相比{comparison}变化多少万元", path
        )
        assert difference in answer and prior in answer


def _intent(**updates):
    return (
        dict(
            period="2030年5月",
            metric="销售额",
            operation="sum",
            row_scope="all",
            constraints=[],
            phrasing=[],
        )
        | updates
    )


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize(
    "framing",
    [
        "劳驾",
        "方便的话帮我过目一下",
        "辛苦您给我个准数",
        "能把数报给我听听吗",
    ],
)
def test_semantic_framing_is_grounded_in_both_prompts(compact, framing):
    query = f"2030年5月，{framing}，销售额合计" if compact else f"{framing}，2030年5月销售额合计"
    query = "全部订单，" + query
    assert attachment_order_question(query) is None
    bound = _route_intent(query, _intent(phrasing=[framing]), compact)
    question = bound.attachment_order_question
    assert (
        question
        and question.calculation_terms()
        == attachment_order_question("2030年5月销售额合计").calculation_terms()
    )
    saved = bound.model_dump(mode="json")
    assert GoalSpec.model_validate(saved) == bound
    saved["attachment_order_question"]["proposal"]["phrasing"] = ["排除退货"]
    with pytest.raises(ValidationError, match="ATTACHMENT_ORDER_INTENT_MISMATCH"):
        GoalSpec.model_validate(saved)


@pytest.mark.parametrize(
    "condition",
    [
        "排除退货",
        "仅含直营网点",
        "客户甲",
        "华东",
        "按部门分开",
        "超过五万元",
        "另算运费",
        "实际应付",
        "订单号",
        "同比",
        "环比",
        "上个月",
        "三季度",
        "元",
        "不要计算",
        "按美元",
        "税前",
        "门店A",
        "2028年",
        "只看有发票的",
        "平均",
        "分产品",
        "重新计算",
        "导出",
        "利润",
        "前十名",
        "不包括零售",
        "仅限境内",
    ],
)
def test_model_cannot_suppress_a_constraint_as_framing(condition):
    query = f"劳驾，{condition}，2030年5月销售额合计"
    for phrases in (["劳驾"], ["劳驾", condition], [f"劳驾，{condition}"]):
        hint = OrderIntentProposal(**_intent(phrasing=phrases))
        result = attachment_order_question(query, proposal=hint)
        # Supported fields still have to survive an incomplete proposal.
        if phrases == ["劳驾"] and condition in {"实际应付", "订单号"}:
            assert result and (result.payable if condition == "实际应付" else result.details)
        else:
            assert result is None


@pytest.mark.parametrize(
    "change",
    [
        {"row_scope": "filtered"},
        {"row_scope": "uncertain"},
        {"row_scope": None},
        {"constraints": ["只看已付款"]},
        {"metric": "毛利额"},
        {"period": "2030年6月"},
        {"operation": "compare", "comparisons": ["同比"]},
        {"phrasing": ["辛苦了"]},
        {"phrasing": ["劳驾", "劳驾"]},
        {"phrasing": ["劳驾", "销售额"]},
        {"phrasing": ["劳驾", "合计"]},
    ],
)
def test_incomplete_or_contradictory_projection_does_not_authorize_totals(change):
    hint = OrderIntentProposal(**(_intent(phrasing=["劳驾"]) | change))
    assert attachment_order_question("劳驾，2030年5月销售额合计", proposal=hint) is None


def test_unknown_modifiers_and_disjoint_filters_do_not_disappear():
    hint = OrderIntentProposal(**_intent(phrasing=["劳驾"]))
    for q in (
        "劳驾，2030年5月礼品卡销售额合计",
        "仅劳驾限2030年5月销售额合计",
        "劳驾，2030年5月销售额合计，劳驾",
        "劳驾，2030年5月销售额合计，青岛仓",
    ):
        assert attachment_order_question(q, proposal=hint) is None
    for change in (
        dict(row_scope="filtered"),
        dict(row_scope="uncertain"),
        dict(constraints=["只看甲"]),
    ):
        assert (
            attachment_order_question(
                "2030年5月销售额合计", proposal=OrderIntentProposal(**_intent(**change))
            )
            is None
        )


@pytest.mark.parametrize("amount,delta", [(9, "增加 5"), (3, "减少 1"), (0, "减少 4")])
def test_semantic_request_through_chat_and_csv(tmp_path, monkeypatch, amount, delta):
    query = "麻烦您费心，2030年5月销售额跟上个月相比，能把数报给我听听吗？"
    query = "全部订单，" + query
    hint = _intent(
        operation="compare", comparisons=["环比"], phrasing=["麻烦您费心", "能把数报给我听听吗"]
    )
    path = tmp_path / f"sheet-{amount}.csv"
    path.write_text(
        "sale_date,sales_amount_cny,order_id\n"
        f"2030-05-02,{amount * 10000},B\n2030-04-03,40000,A\n2030-06-04,880000,C\n",
        encoding="utf-8",
    )
    model_answer = _candidate(query)
    model_answer["goal_candidates"][0]["order_intent"] = hint
    monkeypatch.setattr(
        "app.tests.test_p6_attachment_chat_recovery._candidate", lambda _: model_answer
    )
    answer = _run(tmp_path, monkeypatch, query, path)
    assert f"销售额合计 {amount} 万元" in answer and f"环比{delta} 万元" in answer
    assert "88 万元" not in answer and "2030-04" in answer


def test_untrusted_framing_cannot_change_currency_period_or_aggregate():
    for phrase in (
        "请看南京",
        "请查新零售",
        "能帮我排除退款吗",
        "请只算北方",
        "只要客单价谢谢",
        "请按千元算",
        "请改为去年",
        "请给我看华南的金额",
        "顺便帮我做个排名",
        "能不能换成旧版",
    ):
        query = f"2030年5月销售额合计，{phrase}"
        hint = OrderIntentProposal(**_intent(phrasing=[phrase]))
        assert attachment_order_question(query, proposal=hint) is None


@pytest.mark.parametrize(
    "prefix", ["能不能帮忙核一下", "请", "请帮我看一下", "按客户", "按客户所属销售区域"]
)
def test_optional_framing_never_loses_independently_resolved_business_slots(prefix):
    query = f"{prefix}，2030年5月销售额环比变化"
    original = attachment_order_question(query)
    assert original
    hint = OrderIntentProposal(
        **_intent(operation="compare", comparisons=["环比"], phrasing=[prefix])
    )
    assert attachment_order_question(query, proposal=hint) == original
    assert (
        attachment_order_question(query, proposal=hint.model_copy(update={"row_scope": "filtered"}))
        is None
    )


@pytest.mark.parametrize("selector", ["昆明", "经销商甲", "家装组", "蓝色包装", "海运"])
@pytest.mark.parametrize("template", ["请给我{}", "劳驾{}的", "{}谢谢"])
def test_untrusted_phrase_cannot_absorb_an_unknown_selector(selector, template):
    quote = template.format(selector)
    hint = OrderIntentProposal(**_intent(phrasing=[quote]))
    query = f"{quote}，2030年5月销售额合计"
    assert attachment_order_question(query, proposal=hint) is None


@pytest.mark.parametrize("compact", [True, False])
def test_unsupported_scope_keeps_original_question_in_both_model_paths(compact):
    quote = "请给我经销商甲"
    query = f"{quote}，2030年5月销售额合计"
    query = "全部订单，" + query
    goal = _route_intent(query, _intent(phrasing=[quote]), compact)
    assert goal.standalone_query == query
    assert goal.attachment_order_question is None


@pytest.mark.parametrize("phrase", ["请帮我算", "请给我看一下", "能不能帮忙核一下"])
def test_optional_known_requests_do_not_invalidate_a_second_framing_span(phrase):
    query = f"{phrase}，2030年5月销售额合计，劳驾"
    baseline = attachment_order_question(
        query, proposal=OrderIntentProposal(**_intent(phrasing=["劳驾"]))
    )
    assert baseline
    for quotes in ([phrase, "劳驾"], ["劳驾", phrase]):
        result = attachment_order_question(
            query, proposal=OrderIntentProposal(**_intent(phrasing=quotes))
        )
        assert result and result.calculation_terms() == baseline.calculation_terms()


@pytest.mark.parametrize(
    "text,quotes",
    [
        ("请给我个数", ["请给我个数"]),
        ("劳驾您", ["劳驾", "您"]),
        ("劳驾请", ["请", "劳驾请"]),
        ("请劳驾您", ["请", "劳驾"]),
    ],
)
def test_ambiguous_quantity_or_non_independent_phrasing_stays_out(text, quotes):
    hint = OrderIntentProposal(**_intent(phrasing=quotes))
    assert attachment_order_question(f"{text}，2030年5月销售额合计", proposal=hint) is None


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize(
    "period,base,basis",
    [
        ("2036年1月", "2035年12月", "环比"),
        ("2027年五月", "2026年5月", "同比"),
        ("2024-04", "2024年3月", "环比"),
    ],
)
def test_model_selects_focus_period_independently_of_clause_order(compact, period, base, basis):
    hint = _intent(period=period, metric="销售金额", operation="compare", comparisons=[basis])
    control = attachment_order_question(f"{period}销售金额{basis}变化率")
    assert control
    for query in (
        f"与{base}相比，{period}的销售金额变化率",
        f"销售金额，相比{base}，{period}的变化率",
        f"{period}的销售金额跟{base}比较，变化率",
    ):
        goal = _route_intent(query, hint, compact)
        question = goal.attachment_order_question
        assert question and question.calculation_terms() == control.calculation_terms()
        assert question.proposal == OrderIntentProposal(**hint)
        assert goal.standalone_query == query
        assert GoalSpec.model_validate(goal.model_dump(mode="json")) == goal


@pytest.mark.parametrize(
    "period,first,last",
    [
        ("2036年上半年", 1, 6),
        ("2036年下半年度", 7, 12),
        ("2036年第三季", 7, 9),
        ("2036年Q4", 10, 12),
    ],
)
def test_proposed_whole_calendar_block_matches_explicit_months(period, first, last):
    query = f"请按附件核对{period}的销售额合计"
    hint = OrderIntentProposal(**_intent(period=period))
    baseline = attachment_order_question(f"2036年{first}至{last}月销售额合计")
    assert baseline
    assert attachment_order_question(query) is None
    selected = attachment_order_question(query, proposal=hint)
    assert selected and selected.calculation_terms() == baseline.calculation_terms()
    for extra in ("，仅看直销", "，按周", "，对比上个月", "，不含首月", "，单位元", "，再给利润"):
        assert attachment_order_question(query + extra, proposal=hint) is None


@pytest.mark.parametrize(
    "query",
    [
        "2037年5月和2037年6月销售额",
        "与2037年4月相比，2037年6月销售额变化多少",
        "与2037年7月相比，2037年6月销售额变化多少",
        "与2037年5月相比，2037年6月销售额变化多少，按渠道",
        "与2037年5月相比，2037年6月销售额变化多少，仅含总部",
        "与2037年5月相比，2037年6月15日销售额变化多少",
        "与2037年5月相比，2037年6月销售额同比",
        "与2037年5月相比，2037年6月销售额和2037年7月销售额",
    ],
)
def test_proposal_cannot_promote_unresolved_comparison_to_monthly_calculation(query):
    hint = OrderIntentProposal(
        **_intent(period="2037年6月", operation="compare", comparisons=["环比"])
    )
    assert attachment_order_question(query, proposal=hint) is None


def test_model_cannot_split_an_explicit_interval_into_two_comparison_operands():
    query = "2037年5月至2037年6月销售额合计"
    hint = OrderIntentProposal(
        **_intent(period="2037年6月", operation="compare", comparisons=["环比"])
    )
    result = attachment_order_question(query, proposal=hint)
    assert result and result == attachment_order_question(query)
    assert result.month == date(2037, 5, 1) and result.through == date(2037, 6, 1)
    assert not result.comparisons and result.proposal is None


def test_focus_period_requires_verbatim_evidence_and_consistent_roles():
    query = "与2037年5月相比，2037年6月销售额变化多少"
    hint = OrderIntentProposal(
        **_intent(period="2037年6月", operation="compare", comparisons=["环比"])
    )
    assert attachment_order_question(query) is None
    for conflict in (
        dict(period="2037年5月"),
        dict(period="2037年六月"),
        dict(metric="毛利额"),
        dict(operation="sum"),
        dict(comparisons=("同比",)),
        dict(row_scope=None),
        dict(row_scope="filtered"),
        dict(constraints=("排除赠品",)),
    ):
        assert attachment_order_question(query, proposal=hint.model_copy(update=conflict)) is None
    assert attachment_order_question(query, replacement=True, proposal=hint) is None


@pytest.mark.parametrize("basis", ["同比", "环比"])
def test_basis_label_before_target_is_not_a_reference_verb(basis):
    control = attachment_order_question(f"2032年4月销售额{basis}")
    assert control and attachment_order_question(f"{basis}2032年4月销售额") == control


@pytest.mark.parametrize("base", ["2039年9月", "2040年8月"])
def test_future_reference_never_becomes_the_focus_even_without_a_proposal(base):
    query = f"与{base}相比，2039年8月销售额多少"
    assert attachment_order_question(query) is None
    for period in (base, "2039年8月"):
        for basis in ("环比", "同比"):
            hint = _intent(period=period, operation="compare", comparisons=[basis])
            assert attachment_order_question(query, proposal=OrderIntentProposal(**hint)) is None


@pytest.mark.parametrize("compact", [True, False])
def test_two_explicit_comparison_roles_and_replay(compact):
    query = "与2038年12月相比，2039年1月销售额变化多少？再与2038年1月相比。"
    hint = _intent(period="2039年1月", operation="compare", comparisons=["环比", "同比"])
    result = _route_intent(query, hint, compact)
    question = result.attachment_order_question
    assert question and question.month == date(2039, 1, 1)
    assert question.comparisons == ("环比", "同比")
    assert attachment_order_question(query) is None
    saved = result.model_dump(mode="json")
    assert GoalSpec.model_validate(saved) == result
    saved["attachment_order_question"]["proposal"]["period"] = "2038年12月"
    with pytest.raises(ValidationError, match="ATTACHMENT_ORDER_INTENT_MISMATCH"):
        GoalSpec.model_validate(saved)
    for changes in (
        dict(comparisons=["同比"]),
        dict(comparisons=["同比", "环比"]),
        dict(comparisons=["环比", "环比"]),
        dict(period="2038年1月"),
    ):
        assert (
            attachment_order_question(query, proposal=OrderIntentProposal(**(hint | changes)))
            is None
        )
    for invalid in (
        query.replace("2038年1月", "2038年12月"),
        query.replace("2038年1月", "2037年1月"),
        query + "同时与2037年1月相比",
        query + "排除礼品",
    ):
        assert attachment_order_question(invalid, proposal=question.proposal) is None


@pytest.mark.parametrize("current,delta", [(2, "减少 3"), (11, "增加 6")])
def test_role_bound_comparisons_reach_csv_calculation_and_delivery(
    tmp_path, monkeypatch, current, delta
):
    path = tmp_path / "checks.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny\n"
        f"N,2039-01-03,{current * 10000}\nP,2038-12-02,50000\n"
        "Y,2038-01-01,10000\nX,2039-02-01,880000\n",
        encoding="utf8",
    )
    query = "跟2038年12月比较，2039年1月销售额变化多少？再与2038年1月相比。"
    response = _candidate(query)
    response["goal_candidates"][0]["order_intent"] = _intent(
        period="2039年1月", operation="compare", comparisons=["环比", "同比"]
    )
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._candidate", lambda _: response)
    answer = _run(tmp_path, monkeypatch, query, path)
    assert f"2039-01 的销售额合计 {current} 万元" in answer
    assert f"2038-12 销售额为 5 万元，环比{delta} 万元" in answer
    assert f"2038-01 销售额为 1 万元，同比增加 {current - 1} 万元" in answer
    assert "88 万元" not in answer


@pytest.mark.parametrize("missing", [False, True])
def test_quoted_calendar_coverage_is_checked_against_rows(tmp_path, monkeypatch, missing):
    query = "按上传的文件，2033年下半年销售额合计多少万元？"
    path = tmp_path / "coverage.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny\n"
        + "".join(f"R{m},2033-{m:02}-05,10000\n" for m in range(6, 13) if not missing or m != 9),
        encoding="utf8",
    )
    response = _candidate(query)
    response["goal_candidates"][0]["order_intent"] = _intent(period="2033年下半年")
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._candidate", lambda _: response)
    answer = _run(tmp_path, monkeypatch, query, path)
    if missing:
        assert "缺少2033年9月" in answer and "小计为销售额 5 万元" in answer
        assert "合计为" not in answer
    else:
        assert "合计为销售额 6 万元" in answer
    assert "2033年6月" not in answer


@pytest.mark.parametrize("attachment,enabled", [(True, True), (True, False), (False, True)])
def test_semantic_operand_guidance_has_one_scope_for_both_adapters(attachment, enabled):
    from app.domain.context.rewriter import build_understanding_prompt
    from app.domain.query_routing.attachment_order_question import ORDER_INTENT_GUIDANCE
    from app.domain.query_routing.semantic_task_context import task_prompt

    query = "核对附件数据"
    options = dict(attachment_context=attachment, order_calculation_enabled=enabled)
    compact = task_prompt(query, "", (TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,), **options)
    compatible = build_understanding_prompt(query, [], contract_version="v2", **options)
    assert "比较基准" in ORDER_INTENT_GUIDANCE and "本期" in ORDER_INTENT_GUIDANCE
    for prompt in (compact, compatible):
        assert prompt.count(ORDER_INTENT_GUIDANCE) == int(attachment and enabled)


def test_compatible_explicit_labels_still_use_original_order_on_replay():
    query = "2034年9月销售额同比和环比"
    hint = _intent(period="2034年9月", operation="compare", comparisons=["环比", "同比"])
    goal = _route_intent(query, hint, compact=True)
    assert goal.attachment_order_question.comparisons == ("同比", "环比")
    assert goal.attachment_order_question.proposal == OrderIntentProposal(**hint)
    assert GoalSpec.model_validate(goal.model_dump(mode="json")) == goal


@pytest.mark.parametrize(
    "period",
    [
        "上半年",
        "去年下半年",
        "2031年末",
        "2031年上半年或下半年",
        "2031年0季",
        "2031年Q5",
        "2031年Q3只看甲组",
    ],
)
def test_quoted_period_cannot_supply_missing_context_or_hide_limits(period):
    hint = OrderIntentProposal(**_intent(period=period))
    query = f"请核对{period}的销售额合计"
    assert attachment_order_question(query, proposal=hint) is None


@pytest.mark.parametrize("metric", ["销售金额合计", "总计销售额", "销售额总和"])
@pytest.mark.parametrize("compact", [False, True])
def test_metric_span_boundaries_do_not_change_verified_operands(compact, metric):
    period = "2038年上半年"
    query = f"{period}{metric}"
    label = "销售金额" if "销售金额" in metric else "销售额"
    control = _route_intent(query, _intent(period=period, metric=label), compact)
    expanded = _route_intent(query, _intent(period=period, metric=metric), compact)
    assert control.attachment_order_question
    assert expanded.attachment_order_question
    assert (
        expanded.attachment_order_question.calculation_terms()
        == control.attachment_order_question.calculation_terms()
    )
    assert GoalSpec.model_validate(expanded.model_dump(mode="json")) == expanded


@pytest.mark.parametrize(
    "extra",
    ["销售额和利润", "销售额合计不含税", "实际应付合计", "销售额平均", "销售额合计及订单号"],
)
def test_metric_span_cannot_hide_another_business_requirement(extra):
    period = "2038年上半年"
    hint = OrderIntentProposal(**_intent(period=period, metric=extra))
    assert attachment_order_question(period + extra, proposal=hint) is None


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize("constraints", [["万元"], ["单位为万元"], ["附件", "万元"]])
def test_resolved_annotations_do_not_veto_grounded_operands(compact, constraints):
    query = "请按附件核对2041年下半年销售金额合计，以万元表示"
    hint = _intent(
        period="2041年下半年",
        metric="销售金额",
        constraints=constraints,
        phrasing=["请按附件"],
    )
    goal = _route_intent(query, hint, compact)
    question = goal.attachment_order_question
    assert question and question.month == date(2041, 7, 1) and question.through == date(2041, 12, 1)
    assert goal.standalone_query == query
    assert GoalSpec.model_validate(goal.model_dump(mode="json")) == goal


@pytest.mark.parametrize(
    "extra",
    ["只看线上", "不算退款", "按客户分开", "人民币元", "美元", "按季度", "另附利润", "按旧版文件"],
)
def test_repeated_display_slot_does_not_clear_another_condition(extra):
    query = "按附件，2030年5月销售额合计，单位万元"
    for text, constraints in (
        (query, ["万元", extra]),
        (query + "，" + extra, ["万元"]),
        (query + "，" + extra, ["万元", extra]),
    ):
        hint = OrderIntentProposal(**_intent(constraints=constraints))
        assert attachment_order_question(text, proposal=hint) is None


@pytest.mark.parametrize("scope", ["uncertain", "filtered", None])
def test_annotation_needs_explicit_scope(scope):
    hint = OrderIntentProposal(**_intent(row_scope=scope, constraints=["万元"]))
    assert attachment_order_question("2030年5月销售额合计，单位万元", proposal=hint) is None


@pytest.mark.parametrize(
    "phrase,query",
    [
        ("以万元表示", "2030年5月销售额合计"),
        ("按附件", "2030年5月销售额合计"),
        ("销售额", "2030年5月销售额合计，万元"),
        ("销售额按万元", "2030年5月销售额合计，单位万元"),
        ("仅按附件", "附件2030年5月销售额合计"),
    ],
)
def test_unproven_constraints_remain_unresolved(phrase, query):
    hint = OrderIntentProposal(**_intent(constraints=[phrase]))
    assert attachment_order_question(query, proposal=hint) is None


def test_verified_scope_survives_reordered_clauses_and_changed_csv(tmp_path, monkeypatch):
    query = "单位万元，与2040年12月相比，2041年1月的销售额变化多少"
    hint = _intent(
        period="2041年1月", operation="compare", comparisons=["环比"], constraints=["万元"]
    )
    response = _candidate(query)
    response["goal_candidates"][0]["order_intent"] = hint
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._candidate", lambda _: response)
    path = tmp_path / "orders.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny\n"
        "A,2040-12-13,60000\nB,2041-01-09,90000\nC,2041-02-09,800000\n",
        encoding="utf8",
    )
    answer = _run(tmp_path, monkeypatch, query, path)
    assert "环比增加 3 万元" in answer and "+50.00%" in answer and "80 万元" not in answer


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize("basis,reference", [("同比", "去年同期"), ("环比", "上个月")])
def test_model_binds_relative_basis_without_a_fixed_comparison_phrase(compact, basis, reference):
    query = f"2030年5月销售额，{reference}，变化率多少？"
    assert attachment_order_question(query) is None
    hint = _intent(operation="compare", comparisons=[basis])
    goal = _route_intent(query, hint, compact)
    bound = goal.attachment_order_question
    assert bound and bound.comparisons == (basis,) and bound.month == date(2030, 5, 1)
    assert GoalSpec.model_validate(goal.model_dump(mode="json")) == goal
    for change in (dict(comparisons=["环比" if basis == "同比" else "同比"]), dict(row_scope=None)):
        assert (
            attachment_order_question(query, proposal=OrderIntentProposal(**(hint | change)))
            is None
        )


@pytest.mark.parametrize(
    "suffix",
    [
        "和上个月",
        "上个月和上个月变化率",
        "上个月排除赠品变化率",
        "上个月变化率美元",
        "不和上个月比变化率",
    ],
)
def test_model_cannot_create_comparison_or_ignore_conditions(suffix):
    query = "2030年5月销售额" + suffix
    hint = OrderIntentProposal(**_intent(operation="compare", comparisons=["环比"]))
    assert attachment_order_question(query, proposal=hint) is None


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize("reference,basis", [("2029年5月", "同比"), ("2030-04", "环比")])
def test_model_assigns_explicit_period_roles_without_a_comparison_template(
    compact, reference, basis
):
    hint = _intent(operation="compare", comparisons=[basis])
    for query in (
        f"{reference}与2030年5月，销售额变化率",
        f"销售额，2030年5月和{reference}的变化率",
    ):
        assert attachment_order_question(query) is None
        goal = _route_intent(query, hint, compact)
        bound = goal.attachment_order_question
        assert bound and bound.month == date(2030, 5, 1) and bound.comparisons == (basis,)
        assert GoalSpec.model_validate(goal.model_dump(mode="json")) == goal
        for changes in [
            {"period": reference},
            {"metric": "利润"},
            {"comparisons": ["环比" if basis == "同比" else "同比"]},
            {"row_scope": None},
        ]:
            assert not attachment_order_question(
                query, proposal=OrderIntentProposal(**(hint | changes))
            )


@pytest.mark.parametrize(
    "text",
    [
        "2030年4月和2030年5月销售额合计",
        "2030年4月和2030年5月销售额",
        "2030年4月和2030年5月销售额变化，限华南",
        "2030年4月、2030年5月、2030年6月销售额变化",
        "2030年4月上半月和2030年5月销售额变化",
        "2030年4月及2030年5月销售额变化，按千元",
        "2030年5月与2030年6月的销售额变化",
        "2030年5月和2030年3月销售额变化",
    ],
)
def test_two_dates_are_not_authority_to_compare(text):
    hint = OrderIntentProposal(**_intent(operation="compare", comparisons=["环比"]))
    assert attachment_order_question(text, proposal=hint) is None


def _review_case(
    phrase, *, compact=True, change=None, extra="", review=None, repair=False, clarify=False
):
    query = f"{phrase}，2030年5月销售额合计{extra}"
    query = "全部订单，" + query
    hint = _intent(phrasing=[phrase]) | (change or {})
    task = (
        proposal(query, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, output="summary")
        if compact
        else _candidate(query)
    )
    task["requirements" if compact else "goal_candidates"][0]["order_intent"] = hint
    responses = [task, {"verdict": "framing_only", "intent": hint if review is None else review}]
    if repair:
        invalid = _candidate(query)
        invalid["goal_candidates"][0]["requirement_span"]["start"] = 1
        responses.insert(0, "{" if compact else invalid)
    provider = Generator(responses)
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    routing, _, _, _, envelope, packet = _case(query=query)
    routing._order_calculation_enabled = True
    routing._understanding._understander = model
    routing._semantic_task_context_enabled = compact
    routing.attachment_shipment_continuation_enabled = compact
    result = routing.route(packet=packet, envelope=envelope)
    if clarify or hint["row_scope"] == "uncertain":
        assert result.status == "clarify" and result.missing_requirements == (
            "attachment_order_scope",
        )
    else:
        assert result.status == "proceed", result.reason_codes
    (goal,) = result.goals
    assert goal.standalone_query == query
    return goal, provider.calls


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize("phrase", ["烦请您帮我捋一捋", "有劳您费神瞧瞧", "能请您搭把手吗"])
def test_independent_order_scope_review_and_replay(compact, phrase):
    goal, calls = _review_case(phrase, compact=compact)
    assert len(calls) == 2
    assert goal.standalone_query in calls[1]
    assert calls[1].count(phrase) == 2  # original and the server-indexed fragment
    assert "order_intent" not in calls[1] and "phrasing" not in calls[1]
    question = goal.attachment_order_question
    assert question and question.month == date(2030, 5, 1)
    assert question.framing_review_sha256 and "framing_review_sha256" not in calls[0]
    assert "framing_review_sha256" not in question.calculation_terms().model_dump()
    saved = goal.model_dump(mode="json")
    assert GoalSpec.model_validate(saved) == goal
    for field, value in [("framing_review_sha256", "0" * 64), ("framing_review_sha256", None)]:
        changed = dict(saved["attachment_order_question"], **{field: value})
        with pytest.raises(ValidationError, match="ATTACHMENT_ORDER_INTENT_MISMATCH"):
            GoalSpec.model_validate(dict(saved, attachment_order_question=changed))
    with pytest.raises(ValidationError, match="ATTACHMENT_ORDER_INTENT_MISMATCH"):
        GoalSpec.model_validate(dict(saved, standalone_query=goal.standalone_query + "。"))
    assert len(calls) == 2


@pytest.mark.parametrize("compact", [True, False])
def test_prior_repair_leaves_no_scope_review_budget(compact):
    goal, calls = _review_case("请帮忙琢磨琢磨", compact=compact, repair=True)
    assert len(calls) == 2 and goal.attachment_order_question is None


@pytest.mark.parametrize(
    "change",
    [
        {"row_scope": "filtered"},
        {"row_scope": "uncertain"},
        {"constraints": ["只看渠道"]},
        {"metric": "利润"},
        {"period": "2032年8月"},
        {"operation": "compare"},
        {"comparisons": ["环比"]},
        {"phrasing": ["别的措辞"]},
        {"phrasing": []},
        {"framing_review_sha256": "f" * 64},
    ],
)
def test_scope_review_cannot_change_or_silently_drop_a_slot(change):
    phrase = "请帮忙琢磨琢磨"
    goal, calls = _review_case(phrase, review=_intent(phrasing=[phrase]) | change)
    assert len(calls) == 2 and goal.attachment_order_question is None


@pytest.mark.parametrize(
    "phrase,extra",
    [
        ("请帮我排除退款", ""),
        ("只看北区", ""),
        ("请给我客户甲", ""),
        ("请改按美元", ""),
        ("请查仓号A", ""),
        ("请另算同比", ""),
        ("请别统计", ""),
        ("能只看国内吗", ""),
        ("请按地区拆开", ""),
        ("请帮忙琢磨琢磨", "，不要赠品"),
        ("请帮忙琢磨琢磨", "，单位美元"),
        ("请帮忙琢磨琢磨", "，请帮忙琢磨琢磨"),
        ("华东", ""),
        ("直销", ""),
        ("请停一下", ""),
        ("请帮我苏州", ""),
        ("请帮我泉州", ""),
        ("请帮忙海运", ""),
        ("请给我昆明", ""),
        ("请帮我看蓝色包装", ""),
    ],
)
def test_known_limits_cannot_spend_review_budget_or_be_erased(phrase, extra):
    goal, calls = _review_case(phrase, extra=extra)
    assert len(calls) == 1 and goal.attachment_order_question is None


@pytest.mark.parametrize("verdict", ["restricted", "uncertain", "not_valid", "timeout", "denied"])
def test_no_review_evidence_no_calculation(monkeypatch, verdict):
    from app.domain.network_policy.errors import EgressPolicyDenied

    original = Generator.generate

    def generate(self, prompt, evidence):
        result = original(self, prompt, evidence)
        if len(self.calls) == 1:
            return result
        assert not evidence.items and evidence.query in prompt
        if verdict == "timeout":
            raise TimeoutError
        if verdict == "denied":
            raise EgressPolicyDenied()
        return '{"verdict":"' + verdict + '","intent":null}'

    monkeypatch.setattr(Generator, "generate", generate)
    if verdict == "denied":
        with pytest.raises(EgressPolicyDenied):
            _review_case("请帮忙琢磨琢磨")
    else:
        goal, calls = _review_case("请帮忙琢磨琢磨", clarify=verdict in {"restricted", "uncertain"})
        assert len(calls) == 2 and goal.attachment_order_question is None


@pytest.mark.parametrize("enabled", [True, False])
def test_reviewed_request_through_csv_and_delivery(tmp_path, monkeypatch, enabled):
    phrase = "您要是得闲帮忙理一理"
    query = f"2030年5月销售额合计，{phrase}。"
    query = "全部订单，" + query
    hint = _intent(phrasing=[phrase])
    candidate = _candidate(query)
    candidate["goal_candidates"][0]["order_intent"] = hint
    candidate["goal_candidates"][0]["objective"] = "first-only-sentinel"
    provider = Generator([candidate, {"verdict": "framing_only", "intent": hint}])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._Model", lambda _: model)
    path = tmp_path / "monthly.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny\n"
        "A,2030-05-17,70000\nB,2030-05-19,50000\nC,2030-04-21,990000\n",
        encoding="utf8",
    )
    answer = _run(tmp_path, monkeypatch, query, path, enabled=enabled)
    if enabled:
        assert len(provider.calls) == 2
        assert "first-only-sentinel" not in provider.calls[1]
        assert "70000" not in provider.calls[1] and "monthly.csv" not in provider.calls[1]
        assert "销售额合计 12 万元" in answer and "99 万元" not in answer
    else:
        assert len(provider.calls) == 1 and "销售额合计 12 万元" not in answer


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize(
    "change",
    [
        {"row_scope": "filtered"},
        {"row_scope": "uncertain"},
        {"row_scope": None},
        {"constraints": ["境外"]},
        {"metric": "销售数量"},
        {"phrasing": ["其他措辞"]},
        {"period": "2028年1月"},
        {"phrasing": []},
    ],
)
def test_review_never_repairs_missing_or_unsafe_operands(compact, change):
    goal, calls = _review_case("能请您搭把手吗", compact=compact, change=change)
    assert len(calls) == 1 and goal.attachment_order_question is None


def test_framing_verdict_still_requires_independent_clauses_and_one_attempt():
    from app.domain.query_routing.attachment_order_question import OrderReviewWindow

    phrase = "能请您搭把手吗"
    hint = OrderIntentProposal(**_intent(phrasing=[phrase]))
    calls = []

    def review(q):
        calls.append(q)
        return hint

    base = "2030年5月，全部订单，销售额合计"
    for text in [phrase + base, base + phrase, phrase + "，" + base + "，" + phrase]:
        assert not OrderReviewWindow(review).resolve(text, hint, replacement=False)
    # Inline phrases can now request a full review, never accept a framing-only response.
    assert calls == [phrase + base, base + phrase]
    calls.clear()
    text = phrase + "，" + base
    assert not OrderReviewWindow(review).resolve(text, hint, replacement=True)
    assert calls == []
    window = OrderReviewWindow(review)
    assert window.resolve(text, hint, replacement=False)
    assert not window.resolve(text, hint, replacement=False)
    assert calls == [text]


def test_denied_attachment_never_calls_reviewer():
    from app.tests.test_p6_attachment_single_goal_recovery import REF

    query = "能请您搭把手吗，2030年5月销售额合计"
    candidate = _candidate(query)
    candidate["goal_candidates"][0]["order_intent"] = _intent(phrasing=["能请您搭把手吗"])
    provider = Generator([candidate])
    routing, _, store, _, envelope, packet = _case(query=query)
    record, _ = store._manifests[REF]
    store._manifests[REF] = (record, "invalid manifest")
    routing._order_calculation_enabled = True
    routing._understanding._understander = LlmSemanticUnderstander(
        provider, contract_version="v2", order_calculation_enabled=True
    )
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "reject" and result.grant.scope_outcome == "denied"
    assert len(provider.calls) == 1


def _whole_review_case(parts, *, hint=None, compact=True, change=None, mutate=None, repair=False):
    parts = [*parts, ("request", "，全部订单")]
    query = "".join(text for role, text in parts)
    original = _intent() if hint is None else hint
    task = (
        proposal(query, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, output="summary")
        if compact
        else _candidate(query)
    )
    task["requirements" if compact else "goal_candidates"][0]["order_intent"] = original
    second = dict(
        verdict="whole_period",
        intent={**original, "phrasing": [], "constraints": []} | (change or {}),
        segments=[dict(role=k, text=v) for k, v in parts],
    )
    if mutate:
        mutate(second)
    provider = Generator((["{"] if repair else []) + [task, second])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    routing, _, _, _, envelope, packet = _case(query=query)
    routing._order_calculation_enabled = True
    routing._understanding._understander = model
    routing._semantic_task_context_enabled = compact
    routing.attachment_shipment_continuation_enabled = compact
    result = routing.route(packet=packet, envelope=envelope)
    if second.get("verdict") == "uncertain":
        assert result.status == "clarify" and result.missing_requirements == (
            "attachment_order_scope",
        )
    else:
        assert result.status == "proceed", result.reason_codes
    (goal,) = result.goals
    assert goal.standalone_query == query
    assert len(provider.calls) <= 2
    return goal, provider.calls


def _whole_parts():
    return [
        ("request", "能帮我理一理"),
        ("period", "2030年5月"),
        ("request", "的"),
        ("metric", "销售额"),
        ("request", "到底有多少，"),
        ("unit", "用万元表示"),
    ]


@pytest.mark.parametrize("compact", [True, False])
def test_whole_period_review_without_preselected_framing(compact):
    goal, calls = _whole_review_case(_whole_parts(), compact=compact)
    assert len(calls) == 2
    assert goal.standalone_query in calls[1]
    bound = goal.attachment_order_question
    assert bound and bound.month == date(2030, 5, 1) and bound.comparisons == ()
    assert "scope_partition" not in bound.calculation_terms().model_dump()
    saved = goal.model_dump(mode="json")
    assert GoalSpec.model_validate(saved) == goal
    saved["attachment_order_question"]["scope_partition"][0]["end"] += 1
    with pytest.raises(ValidationError, match="ATTACHMENT_ORDER_INTENT_MISMATCH"):
        GoalSpec.model_validate(saved)


@pytest.mark.parametrize(
    "change",
    [
        {"period": "2031年5月"},
        {"metric": "毛利"},
        {"operation": "compare"},
        {"comparisons": ["环比"]},
        {"row_scope": "filtered"},
        {"row_scope": "uncertain"},
        {"constraints": ["客户甲"]},
    ],
)
def test_complete_review_cannot_replace_original_operands(change):
    goal, calls = _whole_review_case(_whole_parts(), change=change)
    assert len(calls) == 2 and goal.attachment_order_question is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["segments"].pop(),
        lambda d: d["segments"].reverse(),
        lambda d: d["segments"][0].update(text="查询"),
        lambda d: d["segments"][3].update(role="request"),
        lambda d: d["segments"][5].update(role="request"),
        lambda d: d.update(verdict="uncertain"),
        lambda d: d.update(verdict="framing_only"),
        lambda d: d.pop("segments"),
        lambda d: d["intent"].pop("constraints"),
    ],
)
def test_whole_review_requires_exact_ordered_coverage(mutate):
    goal, calls = _whole_review_case(_whole_parts(), mutate=mutate)
    assert len(calls) == 2 and goal.attachment_order_question is None


@pytest.mark.parametrize(
    "extra",
    [
        "，仅限经销渠道",
        "，只算有发票的",
        "，不包括退款",
        "，用美元",
        "，改用元",
        "，除去礼品",
        "，按客户",
        "，求平均",
        "，另查系统",
        "，前两周",
        "，订单号",
        "，按网点分组",
        "，2029年也要",
        "，华南",
    ],
)
def test_even_coincident_model_errors_cannot_hide_scope_in_request(extra):
    goal, _ = _whole_review_case([*_whole_parts(), ("request", extra)])
    assert goal.attachment_order_question is None


def test_no_second_review_after_repair_or_when_fast_path_bound():
    goal, calls = _whole_review_case(_whole_parts(), repair=True)
    assert len(calls) == 2 and not goal.attachment_order_question
    goal, calls = _whole_review_case([("period", "2030年5月"), ("metric", "销售额")])
    assert len(calls) == 1 and goal.attachment_order_question


@pytest.mark.parametrize("modifier", ["退货", "昆明", "每日", "换旧版", "计算均值", "特价品"])
@pytest.mark.parametrize("position", ["before", "between", "merged"])
def test_opaque_selectors_do_not_become_requests(modifier, position):
    parts = [("period", "2030年5月"), ("metric", "销售额"), ("request", "能帮我弄清楚到底有多少吗")]
    if position == "merged":
        parts[-1] = ("request", modifier + parts[-1][1])
    else:
        parts.insert(int(position == "between"), ("request", modifier))
    goal, _ = _whole_review_case(parts)
    assert not goal.attachment_order_question


@pytest.mark.parametrize("mislabel", ["unit", "source", "basis"])
def test_whole_review_rejects_hidden_or_fragmented_operands(mislabel):
    parts = [
        ("source", "按附件"),
        ("request", "麻烦帮我梳理一下"),
        ("period", "2030年5月"),
        ("metric", "销售额"),
        ("basis", "同比"),
        ("request", "变化多少，"),
        ("unit", "以万元表示"),
    ]
    hint = _intent(operation="compare", comparisons=["同比"])
    goal, calls = _whole_review_case(parts, hint=hint)
    assert len(calls) == 2 and goal.attachment_order_question.comparisons == ("同比",)

    def fragment(d):
        segments = d["segments"]
        i = next(i for i, segment in enumerate(segments) if segment["role"] == mislabel)
        segments[i : i + 1] = [
            {"role": "request", "text": letter} for letter in segments[i]["text"]
        ]

    goal, calls = _whole_review_case(parts, hint=hint, mutate=fragment)
    assert len(calls) == 2 and goal.attachment_order_question is None


def test_whole_review_interval_and_count_must_be_consistent():
    parts = [
        ("request", "麻烦帮我梳理一下"),
        ("period", "2043年10月到12月"),
        ("request", "这三个月"),
        ("metric", "销售额"),
        ("request", "合计多少"),
    ]
    hint = _intent(period=parts[1][1])
    goal, calls = _whole_review_case(parts, hint=hint)
    assert len(calls) == 2
    answer = goal.attachment_order_question
    assert answer and (answer.month, answer.through) == (date(2043, 10, 1), date(2043, 12, 1))
    parts[2] = ("request", "这两个月")
    goal, calls = _whole_review_case(parts, hint=hint)
    assert len(calls) == 1 and goal.attachment_order_question is None


@pytest.mark.parametrize("amount,delta,rate", [(9, "增加 3", "+50.00%"), (3, "减少 3", "-50.00%")])
def test_complete_review_follows_changed_rows_to_cited_delivery(
    tmp_path, monkeypatch, amount, delta, rate
):
    parts = [
        ("request", "麻烦帮我梳理一下"),
        ("period", "2030年5月"),
        ("metric", "销售额"),
        ("basis", "环比"),
        ("request", "变化率是多少"),
    ]
    parts = [*parts, ("request", "，全部订单")]
    query = "".join(text for _, text in parts)
    hint = _intent(operation="compare", comparisons=["环比"])
    task = _candidate(query)
    task["goal_candidates"][0].update(order_intent=hint, objective="first-only-sentinel")
    provider = Generator(
        [
            task,
            dict(
                verdict="whole_period",
                intent=hint,
                segments=[dict(role=k, text=v) for k, v in parts],
            ),
        ]
    )
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._Model", lambda _: model)
    path = tmp_path / "synthetic.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny\n"
        f"A,2030-05-17,{(amount - 1) * 10000}\nB,2030-05-02,10000\n"
        "C,2030-04-21,60000\nD,2030-03-15,970000\n",
        encoding="utf8",
    )
    answer = _run(tmp_path, monkeypatch, query, path)
    assert len(provider.calls) == 2 and query in provider.calls[1]
    assert all(
        secret not in provider.calls[1]
        for secret in ("synthetic.csv", "970000", "first-only-sentinel")
    )
    assert f"销售额合计 {amount} 万元" in answer and "97 万元" not in answer
    assert f"环比{delta} 万元" in answer and rate in answer


@pytest.mark.parametrize("selector", ["广州", "直营", "电子商务", "绿色包装"])
@pytest.mark.parametrize(
    "template",
    ["请帮我看{}", "请给我{}", "麻烦统计{}", "请帮忙{}", "统计{}", "{}的", "{}帮我看看", "只算{}"],
)
def test_whole_period_review_does_not_erase_a_possible_verb_object(selector, template):
    parts = [("request", template.format(selector)), ("period", "2030年5月"), ("metric", "销售额")]
    goal, _ = _whole_review_case(parts)
    assert goal.attachment_order_question is None


@pytest.mark.parametrize("text", ["我想弄明白", "我想弄清楚"])
def test_opaque_final_words_are_conservative_even_for_ordinary_questions(text):
    # With this partition the suffix also fits a request for a specific buyer.
    goal, calls = _whole_review_case([("request", text), *_whole_parts()[1:]])
    assert len(calls) == 2 and not goal.attachment_order_question


@pytest.mark.parametrize(
    "phrases",
    [
        ["能帮我", "能帮我理一理"],
        ["能帮我", "能帮我"],
        ["销售额"],
        ["2030年5月"],
    ],
)
def test_complete_review_cannot_double_label_the_same_input(phrases):
    goal, calls = _whole_review_case(_whole_parts(), hint=_intent(phrasing=phrases))
    assert len(calls) == 1 and not goal.attachment_order_question


def test_whole_review_comparisons_must_follow_source_order():
    parts = [
        *_whole_parts()[:4],
        ("basis", "同比"),
        ("request", "和"),
        ("basis", "环比"),
        ("request", "变化多少"),
    ]
    for labels in (["同比", "环比"], ["环比", "同比"]):
        goal, calls = _whole_review_case(
            parts, hint=_intent(operation="compare", comparisons=labels)
        )
        if labels[0] == "同比":
            assert len(calls) == 2 and goal.attachment_order_question.comparisons == tuple(labels)
        else:
            assert len(calls) == 1 and not goal.attachment_order_question


def _dual_result(
    parts,
    *,
    compact=True,
    change=None,
    verdict="whole_period",
    mutate=None,
    repair=False,
    hint=None,
):
    parts = [*parts, ("request", "，全部订单")]
    query = "".join(v for _, v in parts)
    segments = [dict(role=k, text=v) for k, v in parts]
    primary = (hint or _intent()) | dict(segments=segments) | (change or {})
    task = (
        proposal(query, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, output="summary")
        if compact
        else _candidate(query)
    )
    task["requirements" if compact else "goal_candidates"][0]["order_intent"] = primary
    second = dict(
        verdict=verdict,
        intent=(hint or _intent()) if verdict == "whole_period" else None,
        segments=[p.copy() for p in segments] if verdict == "whole_period" else [],
    )
    if mutate:
        mutate(second)
    provider = Generator((["{"] if repair else []) + [task, second])
    routing, _, _, _, envelope, packet = _case(query=query)
    routing._understanding._understander = LlmSemanticUnderstander(
        provider, contract_version="v2", order_calculation_enabled=True
    )
    routing._order_calculation_enabled = True
    routing._semantic_task_context_enabled = compact
    routing.attachment_shipment_continuation_enabled = compact
    result = routing.route(packet=packet, envelope=envelope)
    assert len(provider.calls) <= 2
    return result, provider.calls


def _dual_parts(head="我想弄清楚", tail="到底有多少"):
    return [("request", head), ("period", "2030年5月"), ("metric", "销售额"), ("request", tail)]


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize(
    "head,tail",
    [
        ("我想弄明白", "到底有多少"),
        ("能帮我捋捋", "是什么水平"),
        ("帮忙盘点下", "能给个总数吗"),
        ("劳驾想知道", "给个数就好"),
    ],
)
def test_dual_agreement_grounds_novel_wording(compact, head, tail):
    parts = _dual_parts(head, tail)
    result, calls = _dual_result(parts, compact=compact)
    assert result.status == "proceed" and len(calls) == 2
    (goal,) = result.goals
    bound = goal.attachment_order_question
    assert bound and bound.scope_partition and bound.month == date(2030, 5, 1)
    assert goal.standalone_query == "".join(v for _, v in parts) + "，全部订单"
    assert GoalSpec.model_validate(goal.model_dump(mode="json")) == goal
    assert "segments" not in bound.calculation_terms().model_dump()
    assert '"roles"' in calls[0] and '"segments"' not in calls[0]
    assert "order_intent" not in calls[1]
    saved = goal.model_dump(mode="json")
    saved["attachment_order_question"]["proposal"]["segments"][0]["role"] = "source"
    with pytest.raises(ValidationError, match="ATTACHMENT_ORDER_INTENT_MISMATCH"):
        GoalSpec.model_validate(saved)


@pytest.mark.parametrize(
    "change,verdict",
    [
        ({"row_scope": "uncertain"}, "whole_period"),
        ({}, "uncertain"),
        ({}, "restricted"),
    ],
)
def test_dual_uncertain_selection_requires_clarification(change, verdict):
    result, calls = _dual_result(_dual_parts(), change=change, verdict=verdict)
    assert result.status == "clarify" and result.missing_requirements == ("attachment_order_scope",)
    assert len(calls) == (1 if change else 2)


def test_dual_confirmation_does_not_relabel_a_condition():
    result, calls = _dual_result(
        _dual_parts(), mutate=lambda x: x["segments"][0].update(role="source")
    )
    assert len(calls) == 2 and result.status == "clarify"
    assert result.missing_requirements == ("attachment_order_scope",)


@pytest.mark.parametrize(
    "limitation",
    [
        "仅限国内",
        "排除未开票",
        "不含税",
        "按门店",
        "前三名",
        "2029年",
        "美元",
        "华东地区",
        "只统计上海",
        "按渠道",
        "给出订单号",
        "平均",
        "按日汇总",
    ],
)
def test_dual_agreement_cannot_override_explicit_scope(limitation):
    result, calls = _dual_result(_dual_parts(head="我想看看" + limitation))
    assert len(calls) == 1
    assert not any(g.attachment_order_question for g in result.goals)


def test_dual_no_remaining_attempt_cannot_authorize_calculation():
    result, calls = _dual_result(_dual_parts(), repair=True)
    assert len(calls) == 2 and result.status == "clarify"
    assert not any(g.attachment_order_question for g in result.goals)


@pytest.mark.parametrize(
    "head", ["陆运", "金色包装的", "经销商乙请核对", "请帮我看深圳", "请给我海外", "请统计退货"]
)
def test_agreed_request_label_is_insufficient_for_unbound_objects(head):
    result, _ = _dual_result(_dual_parts(head))
    assert result.status == "clarify" and not result.goals[0].attachment_order_question


def test_unsegmented_order_intent_preserves_legacy_serialization():
    assert "segments" not in OrderIntentProposal(**_intent()).model_dump(mode="json")


def test_ambiguous_scope_prompts_before_any_attachment_calculation(tmp_path, monkeypatch):
    from app.tests.test_p6_attachment_chat_recovery import _chat_case

    query = "请查2030年5月销售额，口径还没确定"
    task = _candidate(query)
    task["goal_candidates"][0]["order_intent"] = _intent(row_scope="uncertain")
    provider = Generator([task])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._Model", lambda _: model)
    events, _, plans, calls, results, views = _chat_case(
        tmp_path, monkeypatch, question=query, shipment_allowed=True, order_calculation_enabled=True
    )
    assert len(plans) == 1 and plans[0].plan and plans[0].plan.disposition == "clarify"
    assert not calls and not results and not views and len(provider.calls) == 1
    choices = [e.clarification for e in events if getattr(e, "clarification", None)]
    from app.tests.test_p6_attachment_chat_recovery import _answer_text

    assert len(choices) == 1 and "全部订单" in _answer_text(events)
    assert choices[0].resume_token


@pytest.mark.parametrize("month,value", [(5, 6), (7, 14)])
@pytest.mark.parametrize("use_labels", [False, True])
def test_dual_confirmed_question_calculates_only_bound_rows(
    tmp_path, monkeypatch, month, value, use_labels
):
    parts = _dual_parts()
    period = f"2030年{month}月"
    parts[1] = ("period", period)
    parts[0] = ("request", "全部订单，" + parts[0][1])
    query = "".join(v for _, v in parts)
    hint = _intent(period=period)
    segments = [dict(role=k, text=v) for k, v in parts]
    task = _candidate(query)
    labels = _semantic_labels([role for role, _ in parts])
    task["goal_candidates"][0]["order_intent"] = (
        labels if use_labels else dict(hint, segments=segments)
    )
    provider = Generator(
        [
            task,
            labels if use_labels else dict(verdict="whole_period", intent=hint, segments=segments),
        ]
    )
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._Model", lambda _: model)
    path = tmp_path / "scope.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny\nA,2030-05-18,40000\nB,2030-05-02,20000\nC,2030-07-11,140000\n",
        encoding="utf8",
    )
    answer = _run(tmp_path, monkeypatch, query, path)
    assert f"销售额合计 {value} 万元" in answer and "20 万元" not in answer
    assert len(provider.calls) == 2 and all(
        "scope.csv" not in p and "140000" not in p for p in provider.calls
    )


@pytest.mark.parametrize(
    "query,period",
    [
        ("请用附件统计2042年上半年的销售额合计。", "2042年上半年"),
        ("请核算2031年05月销售额合计。", "2031年05月"),
    ],
)
def test_strict_projection_cannot_be_vetoed_by_optional_request_segmentation(query, period):
    hint = _intent(period=period)
    baseline = attachment_order_question(query, proposal=OrderIntentProposal(**hint))
    assert baseline
    segments = [dict(role="period", text=period), dict(role="metric", text="销售额")]
    marked = OrderIntentProposal(**hint, segments=segments)
    bound = attachment_order_question(query, proposal=marked)
    assert bound == baseline and not bound.scope_partition
    for change in [
        {"row_scope": "filtered"},
        {"row_scope": "uncertain"},
        {"constraints": ("部分",)},
        {"operation": "compare", "comparisons": ("环比",)},
    ]:
        assert attachment_order_question(query, proposal=marked.model_copy(update=change)) is None
    assert attachment_order_question(query + "只计算零售", proposal=marked) is None


def _role_route(query, labels, *, compact=True, second=None, repair=False):
    task = (
        proposal(query, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, output="summary")
        if compact
        else _candidate(query)
    )
    task["requirements" if compact else "goal_candidates"][0]["order_intent"] = labels
    provider = Generator(
        (["{"] if repair else []) + [task, second if second is not None else labels]
    )
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    routing, _, _, _, envelope, packet = _case(query=query)
    routing._semantic_task_context_enabled = compact
    routing.attachment_shipment_continuation_enabled = compact
    routing._order_calculation_enabled = True
    routing._understanding._understander = model
    result = routing.route(packet=packet, envelope=envelope)
    assert len(provider.calls) <= 2
    return result, provider.calls


@pytest.mark.parametrize("compact", [True, False])
def test_order_roles_round_trip_with_exact_unicode_and_no_model_copied_text(compact):
    query = "全部订单，我想弄明白，2030年5月的销售额环比到底有多少？"
    labels = _semantic_labels(["request", "period", "request", "metric", "mom", "request"])
    result, calls = _role_route(query, labels, compact=compact)
    assert len(calls) == 2 and result.status == "proceed"
    (goal,) = result.goals
    order = goal.attachment_order_question
    assert order and order.month == date(2030, 5, 1) and order.comparisons == ("环比",)
    assert "".join(s.text for s in order.proposal.segments) == query
    assert GoalSpec.model_validate(goal.model_dump(mode="json")) == goal
    assert all("roles" in p and query in p for p in calls)
    assert '"segments"' not in calls[0] and "order_intent" not in calls[1]
    assert "roles" not in order.calculation_terms().model_dump()


@pytest.mark.parametrize(
    "delta",
    [
        dict(roles=["request", "period", "metric"]),
        dict(roles=["request", "period", "metric", "request", "request"]),
        dict(roles=["request", "period", "request", "request"]),
        dict(roles=["request", "period", "metric", "condition"]),
        dict(row_scope="uncertain"),
        dict(row_scope="filtered"),
    ],
)
def test_order_roles_require_both_complete_classifications(delta):
    q = "全部订单，我想弄明白2031年2月销售额到底有多少"
    labels = _semantic_labels(["request", "period", "metric", "request"])
    result, calls = _role_route(q, labels, second=labels | delta)
    assert len(calls) == 2 and result.status == "clarify"
    assert not result.goals[0].attachment_order_question
    assert result.missing_requirements == ("attachment_order_scope",)


@pytest.mark.parametrize(
    "q",
    [
        "  先看 2036-01，销售额？\n",
        "🤔按附件，2034年3月到5月销售额是多少万元？",
        "与2031年12月相比，2032年1月销售金额变化了多少？",
        "查2031年下半年销售额",
        "算一下2038年4月的销售额，再说说环比和同比。",
        "2036年Q1销售金额总计",
        "收到，{history}，只算A公司？",
        "２０３２年１１月销售额（万元）",
    ],
)
def test_order_fragments_are_lossless(q):
    from app.domain.query_routing.attachment_order_question import order_fragments

    pieces = order_fragments(q)
    assert pieces and all(pieces) and "".join(pieces) == q


def test_order_roles_cannot_enable_calculation_with_malformed_or_budget_exhausted_proposal():
    q = "我想弄明白2031年2月销售额到底有多少"
    for roles, repair in [(["request"], False), (["request", "period", "metric", "request"], True)]:
        result, calls = _role_route(q, dict(row_scope="all", roles=roles), repair=repair)
        assert len(calls) == 1 + int(repair)
        assert result.status == "clarify" and not result.goals[0].attachment_order_question


@pytest.mark.parametrize(
    "clause", ["请帮忙看苏州", "统计直营的", "给我退货的", "附带中部", "蓝色的有多少"]
)
@pytest.mark.parametrize("position", [0, 1, 2])
def test_order_roles_cannot_erase_an_unbound_selector(clause, position):
    parts = ["2036年4月", "销售额"]
    roles = ["period", "metric"]
    parts.insert(position, "，" + clause + "，")
    roles.insert(position, "request")
    result, calls = _role_route("".join(parts), dict(row_scope="all", roles=roles))
    assert not result.goals[0].attachment_order_question
    assert result.status == "clarify" and len(calls) == 1


@pytest.mark.parametrize("tag", ["mom", "yoy"])
def test_order_roles_do_not_change_the_comparison_basis(tag):
    query = "与2038年12月相比，2039年1月销售额变化多少？全部订单"
    labels = _semantic_labels([tag, "request", "period", "metric", "request"])
    result, calls = _role_route(query, labels)
    order = result.goals[0].attachment_order_question
    if tag == "mom":
        assert order and order.comparisons == ("环比",) and order.month == date(2039, 1, 1)
    else:
        assert order is None
    assert len(calls) == (2 if tag == "mom" else 1)


@pytest.mark.parametrize(
    "scope,expected",
    [
        ("uncertain", "clarify"),
        ("filtered", "proceed"),
        ("unsupported", "proceed"),
        ("all", "clarify"),
    ],
)
def test_order_roles_ambiguous_and_filtered_never_compute_the_full_file(scope, expected):
    query = "2034年5月销售额，按部分渠道"
    labels = dict(row_scope=scope, roles=["period", "metric", "condition"])
    result, calls = _role_route(query, labels)
    assert result.status == expected and not result.goals[0].attachment_order_question
    assert len(calls) == 1


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize(
    "roles",
    [
        ["period", "metric", "request"],
        ["period", "condition"],
        [],
    ],
)
def test_filtered_scope_without_complete_filter_evidence_asks_before_execution(compact, roles):
    result, calls = _role_route(
        "2036年8月销售额合计", dict(roles=roles, row_scope="filtered"), compact=compact
    )
    assert result.status == "clarify" and result.missing_requirements == ("attachment_order_scope",)
    assert not result.goals[0].attachment_order_question and len(calls) == 1


def test_order_label_prompt_scope_is_local_to_selected_period_and_source():
    from app.domain.query_routing.attachment_order_question import (
        OrderRoleLabels,
        order_label_prompt,
    )
    from app.domain.query_routing.semantic_task_context import task_prompt, semantic_catalog

    q = "2032年6月销售额合计"
    schema = OrderRoleLabels.prompt_schema(q)
    assert (
        set(schema["properties"]) == set(schema["required"]) == {"roles", "row_scope", "semantics"}
    )
    assert set(schema["properties"]["semantics"]["required"]) == {
        "source",
        "measure",
        "operation",
        "filters",
        "unresolved",
    }
    assert (
        schema["properties"]["roles"]["maxItems"] == schema["properties"]["roles"]["minItems"] == 3
    )
    shared = order_label_prompt(q)
    assert "期间内" in shared and "filtered" in shared and "condition" in shared
    goals = ("business.comparison", TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, "business.order_shipments")
    prompt = task_prompt(q, "", goals, attachment_context=True, order_calculation_enabled=True)
    assert shared in prompt and "仅限另查业务系统" in prompt
    assert "仅限另查业务系统" not in semantic_catalog(goals)
    assert "仅限另查业务系统" not in task_prompt(
        q, "", goals, attachment_context=False, order_calculation_enabled=True
    )


def test_order_prompt_advertises_supported_outputs_without_suggesting_unrestricted_scope():
    from app.domain.query_routing.attachment_order_question import order_label_prompt

    detail = order_label_prompt("2035年3月销售额、实际应付金额和订单编号")
    assert "仅可绑定片段[2]" in detail and "不证明订单范围" in detail
    grouped = order_label_prompt("按客户分解2038年9月销售额同比变化")
    assert "仅可绑定片段[3]" in grouped
    assert "仅限零售渠道" in order_label_prompt("仅限零售渠道，按客户分解2038年9月销售额同比变化")
    assert "没有可绑定的金额指标片段" in order_label_prompt("核对附件2033年5月发货情况")


def test_source_catalog_matches_attachment_execution_boundary():
    from app.domain.context.temporary_attachment_scope import TEMPORARY_ATTACHMENT_TARGETED_GOAL
    from app.domain.query_routing.semantic_task_context import task_prompt

    menu = (
        TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
        TEMPORARY_ATTACHMENT_TARGETED_GOAL,
        "business.order_shipments",
        "business.descriptive_analysis",
        "business.comparison",
        "knowledge.question_answer",
        "conversation.social_reply",
    )
    text = "核对二季度生产线工时变化"
    scoped = task_prompt(text, "", menu, attachment_context=True, order_calculation_enabled=True)
    import json

    example = json.JSONDecoder().raw_decode(scoped[scoped.index('{"schema_version"') :])[0]
    (requirement,) = example["requirements"]
    assert set(requirement["order_intent"]) == {"roles", "row_scope", "semantics"}
    assert not {"roles", "row_scope", "semantics"} & requirement.keys()
    assert set(requirement["order_intent"]["semantics"]) == {
        "measure",
        "source",
        "operation",
        "filters",
        "unresolved",
    }
    assert all(name in scoped for name in menu[:3])
    assert all(name not in scoped for name in menu[3:])
    assert "SEMANTIC_UNCERTAIN" in scoped and "CAPABILITY_NOT_AVAILABLE" in scoped
    assert "business.order_shipments" not in task_prompt(
        text, "", menu[:2], attachment_context=True, order_calculation_enabled=True
    )
    normal = task_prompt(text, "", menu, order_calculation_enabled=True)
    assert "business.comparison" in normal and "business.descriptive_analysis" in normal


@pytest.mark.parametrize("goal", ["business.comparison", "business.descriptive_analysis"])
def test_outside_source_cannot_be_rebound_by_a_second_response(goal):
    q = "另查业务系统中2034年9月销售额，与上年同期比较"
    task = proposal(q, goal, output="summary")
    provider = Generator([task, proposal(q, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, output="summary")])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    routing, _, _, _, envelope, packet = _case(query=q)
    routing._understanding._understander = model
    routing._semantic_task_context_enabled = True
    routing.attachment_shipment_continuation_enabled = True
    routing._order_calculation_enabled = True
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "reject" and len(provider.calls) == 1
    assert not any(g.attachment_order_question for g in result.goals)


@pytest.mark.parametrize("lead", ["请代为汇算一下", "清点一遍", "请教一下"])
@pytest.mark.parametrize("basis", ["", "同比", "环比"])
def test_glosses_do_not_require_a_known_verb_after_dual_review(lead, basis):
    q = "所有订单，" + lead + "2042年8月销售额" + basis + "究竟是多少？"
    roles = (
        ["request", "period", "metric"]
        + ([{"环比": "mom", "同比": "yoy"}[basis]] if basis else [])
        + ["request"]
    )
    result, calls = _role_route(q, _semantic_labels(roles))
    order = result.goals[0].attachment_order_question
    assert len(calls) == 2 and order and order.month == date(2042, 8, 1)
    assert order.comparisons == ((basis,) if basis else ())


@pytest.mark.parametrize("lead", ["劳您代为汇算一下", "烦请帮我清点一遍", "冒昧请教一下"])
@pytest.mark.parametrize("basis", ["", "同比", "环比"])
def test_unresolved_prefix_before_an_address_still_needs_scope(lead, basis):
    # A leading object before the first address can also be a selector.
    # Keep these missed positive paraphrases visible alongside the negative cases.
    q = lead + "2042年8月销售额" + basis + "究竟是多少？"
    roles = (
        ["request", "period", "metric"]
        + ([{"环比": "mom", "同比": "yoy"}[basis]] if basis else [])
        + ["request"]
    )
    result, _ = _role_route(q, dict(row_scope="all", roles=roles))
    assert result.status == "clarify" and not result.goals[0].attachment_order_question


@pytest.mark.parametrize("extra", ["转运中心", "直营", "柠檬色", "蓝色的", "出口"])
def test_mislabelled_modifier_before_request_remains_unbound(extra):
    q = extra + "请帮我汇算一下2042年8月销售额"
    result, _ = _role_route(q, dict(row_scope="all", roles=["request", "period", "metric"]))
    assert not result.goals[0].attachment_order_question


@pytest.mark.parametrize("extra", ["开票金额", "退款金额", "回款金额"])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_unresolved_measure_is_not_an_ordinary_join(extra, position):
    pieces = ["2041年3月", "销售额"]
    roles = ["period", "metric"]
    pieces.insert(position, extra)
    roles.insert(position, "request")
    result, _ = _role_route("".join(pieces), dict(row_scope="all", roles=roles))
    assert not result.goals[0].attachment_order_question


@pytest.mark.parametrize(
    "month,reference,role,expected",
    [
        ("2038年5月", "上个月", "mom", "环比"),
        ("2039年1月", "去年同期", "yoy", "同比"),
    ],
)
def test_comparison_operator_cannot_consume_the_target(month, reference, role, expected):
    from app.domain.query_routing.attachment_order_question import order_fragments

    q = f"比较{month}销售额与{reference}的变化"
    assert order_fragments(q) == ("比较", month, "销售额", "与", reference, "的变化")
    result, _ = _role_route(
        "全部订单，" + q,
        _semantic_labels(["request", "period", "metric", "request", role, "request"]),
    )
    order = result.goals[0].attachment_order_question
    assert order and order.comparisons == (expected,) and order.proposal.period == month
    assert attachment_order_question("请比较" + month + "销售额") is None
    assert attachment_order_question("2038年4月销售额较3月增加多少").comparisons == ("环比",)


@pytest.mark.parametrize("span", ["whole_input", {"start": 0, "end": 49}, {"start": 1, "end": 8}])
def test_attachment_whole_input_marker_preserves_full_request_and_review_budget(span):
    q = "全部订单，请教一下2041年1月销售额到底有多少？"
    labels = _semantic_labels(["request", "period", "metric", "request"])
    task = proposal(q, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, output="summary")
    task["requirements"][0].update(span=span, order_intent=labels)
    provider = Generator([task, labels] if span == "whole_input" else [task, task])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    routing, _, _, _, envelope, packet = _case(query=q)
    routing._understanding._understander = model
    routing._semantic_task_context_enabled = True
    routing.attachment_shipment_continuation_enabled = True
    routing._order_calculation_enabled = True
    result = routing.route(packet=packet, envelope=envelope)
    assert len(provider.calls) == 2
    if span == "whole_input":
        assert result.status == "proceed" and result.goals[0].attachment_order_question
        assert result.goals[0].standalone_query == q
        import json
        from app.domain.query_routing.semantic_task_context import (
            adapt_task_candidate,
            expand_attachment_input,
        )

        candidate = adapt_task_candidate(
            expand_attachment_input(json.dumps(task), q), q, (TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,)
        )
        requirement = candidate.goal_candidates[0].requirement_span
        assert (requirement.start, requirement.end) == (0, len(q))
        assert "独立核验" in provider.calls[-1]
    else:
        assert result.status == "reject" and "独立核验" not in provider.calls[-1]


@pytest.mark.parametrize(
    "case", ["off", "ordinary", "outside", "multiple", "shared", "wrong_marker"]
)
def test_attachment_whole_input_is_never_a_generic_span_repair(case):
    import json
    from app.domain.query_routing.semantic_task_context import adapt_task_candidate

    q = "核查2031年6月销售额总数"
    task = proposal(q, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, output="summary")
    item = task["requirements"][0]
    item["span"] = "whole_input" if case != "wrong_marker" else "whole_file"
    if case == "multiple":
        task["requirements"].append(item.copy())
    if case == "outside":
        item["goal_type"] = "business.descriptive_analysis"
    if case == "shared":
        task["shared_constraints"] = [{"kind": "time", "target_candidate_ids": ["g1"]}]
    provider = Generator([task, task])
    model = LlmSemanticUnderstander(
        provider, contract_version="v2", order_calculation_enabled=case != "off"
    )
    goals = (TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, "business.descriptive_analysis")
    with pytest.raises(ValueError):
        adapt_task_candidate(json.dumps(task), q, goals)
    with pytest.raises(ValueError):
        model.generate(q, [], semantic_goals=goals, attachment_context=case != "ordinary")
    assert len(provider.calls) <= 2


@pytest.mark.parametrize("extra", ["冲销金额", "补差金额", "直营", "西北", "净重"])
@pytest.mark.parametrize("position", [0, 1, 2])
@pytest.mark.parametrize("suffix", ["合计", "总计", "求和"])
def test_request_operation_cannot_hide_an_unresolved_operand(extra, position, suffix):
    pieces = ["2044年11月", "销售额"]
    roles = ["period", "metric"]
    pieces.insert(position, extra + suffix)
    roles.insert(position, "request")
    result, _ = _role_route("".join(pieces), dict(row_scope="all", roles=roles))
    assert not result.goals[0].attachment_order_question


def _semantic_labels(roles, **overrides):
    task = dict(
        measure="sales_amount_cny",
        source="selected_attachment",
        operation="compare" if set(roles) & {"mom", "yoy"} else "sum",
        filters=[],
        unresolved=[],
    )
    return dict(roles=roles, row_scope="all", semantics=task | overrides)


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize(
    "opening,ending",
    [
        ("劳您代为汇算一下", "究竟是多少？"),
        ("烦请帮我清点一遍", "究竟是多少？"),
        ("冒昧请教一下", "究竟是多少？"),
        ("能不能替我捋个数，", "落在哪个量级？"),
        ("不用长篇解释，", "心里想有个底"),
        ("报个数就成啦，", "我听着呢。"),
    ],
)
@pytest.mark.parametrize("basis,role", [("", None), ("环比", "mom"), ("同比", "yoy")])
def test_structured_scope_leaves_the_request_to_two_independent_judgments(
    compact, opening, ending, basis, role, monkeypatch
):
    from app.domain.query_routing import attachment_order_question as module

    def forbidden(*args, **kwargs):
        pytest.fail("structured instructions re-entered the free-text interpreter")

    query = opening + "2042年8月销售额" + basis + ending
    labels = _semantic_labels(
        ["request", "period", "metric"] + ([role] if role else []) + ["request"]
    )
    pending, calls = _role_route(query, labels, compact=compact)
    assert pending.status == "clarify" and len(calls) == 1
    assert pending.missing_requirements == ("attachment_order_scope",)
    assert not pending.goals[0].attachment_order_question
    monkeypatch.setattr(module, "_tokenize", forbidden)
    query = "全部订单，" + query
    result, calls = _role_route(query, labels, compact=compact)
    assert len(calls) == 2 and result.status == "proceed"
    (goal,) = result.goals
    bound = goal.attachment_order_question
    assert bound and bound.month == date(2042, 8, 1)
    assert bound.comparisons == ((basis,) if basis else ())
    assert all("semantics" in prompt and "unresolved" in prompt for prompt in calls)
    assert "semantics" not in bound.calculation_terms().model_dump()
    raw = goal.model_dump(mode="json")
    assert GoalSpec.model_validate(raw) == goal
    raw["attachment_order_question"]["proposal"]["semantics"]["filters"] = [1]
    with pytest.raises(ValidationError, match="ATTACHMENT_ORDER_INTENT_MISMATCH"):
        GoalSpec.model_validate(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"measure": "other"},
        {"operation": "compare"},
        {"source": "other"},
        {"filters": [1]},
        {"unresolved": [1]},
        {"operation": "other"},
    ],
)
@pytest.mark.parametrize("first", [True, False])
def test_structured_scope_cannot_drop_any_condition(change, first):
    q = "全部订单，请统计2040年4月销售额"
    roles = ["request", "period", "metric"]
    labels = _semantic_labels(roles)
    bad = _semantic_labels(roles, **change)
    result, calls = _role_route(q, bad if first else labels, second=bad)
    assert len(calls) == (1 if first else 2)
    assert result.status == "clarify" and not result.goals[0].attachment_order_question


@pytest.mark.parametrize(
    "text",
    [
        "只算仓配业务",
        "排除退款",
        "按客户",
        "只看南区",
        "不含税",
        "不要用美元",
        "大于300",
        "求平均",
        "按日分组",
        "拿订单号",
        "前3个月",
        "订单RD123456789",
        "再给实际应付金额",
    ],
)
def test_identical_structured_answers_cannot_swallow_concrete_parameters(text):
    from app.domain.query_routing.attachment_order_question import (
        OrderRoleLabels,
        OrderReviewWindow,
    )

    query = "2040年8月销售额，全部订单，" + text
    labels = OrderRoleLabels(**_semantic_labels(["period", "metric", "request"]))
    assert not OrderReviewWindow(lambda _: labels).resolve(query, labels, replacement=False)


@pytest.mark.parametrize(
    "first,second,count",
    [
        ({"row_scope": "uncertain"}, {}, 1),
        ({"row_scope": "filtered"}, {}, 1),
        ({}, {"row_scope": "filtered"}, 2),
        ({}, {"semantics": None}, 2),
        ({}, {"roles": ["request", "period", "metric", "condition"]}, 2),
        ({}, {"roles": ["request", "metric", "period", "request"]}, 2),
    ],
)
def test_scope_review_cannot_downgrade_or_change_roles(first, second, count):
    q = "全部订单，想打听打听，2041年6月销售额在什么水平"
    labels = _semantic_labels(["request", "period", "metric", "request"])
    result, calls = _role_route(q, labels | first, second=labels | second)
    assert len(calls) == count and result.status == "clarify"
    assert not result.goals[0].attachment_order_question


def test_filtered_conditions_are_located_and_never_projected_as_all():
    q = "紫色包装的2041年6月销售额"
    for ids, status in [([1], "proceed"), ([2], "clarify"), ([], "clarify")]:
        labels = _semantic_labels(["condition", "period", "metric"], filters=ids)
        result, calls = _role_route(q, dict(labels, row_scope="filtered"))
        assert len(calls) == 1 and result.status == status
        assert not result.goals[0].attachment_order_question
        assert result.goals[0].standalone_query == q


def test_no_scope_review_after_schema_repair():
    q = "全部订单，2038年11月销售额"
    result, calls = _role_route(q, _semantic_labels(["request", "period", "metric"]), repair=True)
    assert len(calls) == 2 and "独立核验" not in calls[1]
    assert result.status == "clarify" and not result.goals[0].attachment_order_question


@pytest.mark.parametrize("amount", [9, 17])
def test_semantic_operation_drives_cited_delivery_with_new_data(tmp_path, monkeypatch, amount):
    q = "全部订单，劳您掌掌眼，2030年5月的销售额，跟上个月相比究竟如何？"
    labels = _semantic_labels(
        ["request", "period", "request", "metric", "request", "mom", "request"]
    )
    task = _candidate(q)
    task["goal_candidates"][0].update(order_intent=labels, objective="initial-only")
    provider = Generator([task, labels])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._Model", lambda _: model)
    path = tmp_path / "independent.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny\n"
        f"A,2030-05-11,{amount * 10000}\nB,2030-04-09,120000\nC,2030-06-07,960000\n",
        encoding="utf8",
    )
    answer = _run(tmp_path, monkeypatch, q, path)
    assert len(provider.calls) == 2 and "initial-only" not in provider.calls[1]
    assert all("independent.csv" not in p and "120000" not in p for p in provider.calls)
    assert f"销售额合计 {amount} 万元" in answer and "96 万元" not in answer
    assert ("环比减少 3 万元" if amount == 9 else "环比增加 5 万元") in answer


@pytest.mark.parametrize(
    "q,roles,first,through,bases",
    [
        (
            "2030年3月到5月现在心里没数，销售额拢到一块在什么水平？",
            ["period", "request", "metric", "request"],
            date(2030, 3, 1),
            date(2030, 5, 1),
            (),
        ),
        (
            "2029年7月与2030年7月的销售额相去几何？",
            ["yoy", "request", "period", "request", "metric", "request"],
            date(2030, 7, 1),
            None,
            ("同比",),
        ),
        (
            "从2035年12月到2036年2月这三个月，销售额拢个数",
            ["request", "period", "request", "metric", "request"],
            date(2035, 12, 1),
            date(2036, 2, 1),
            (),
        ),
    ],
)
def test_semantic_period_and_comparison_need_no_recognized_verb(q, roles, first, through, bases):
    pending, _ = _role_route(q, _semantic_labels(roles))
    assert pending.status == "clarify"
    result, calls = _role_route(q + "，所有订单", _semantic_labels(roles))
    assert len(calls) == 2 and result.status == "proceed"
    (goal,) = result.goals
    question = goal.attachment_order_question
    assert (question.month, question.through, question.comparisons) == (first, through, bases)
    assert GoalSpec.model_validate_json(goal.model_dump_json()) == goal


@pytest.mark.parametrize("count", ["四", "二十十", "5"])
def test_declared_duration_cannot_override_bound_interval(count):
    result, calls = _role_route(
        f"2032年3月到5月这{count}个月，全部订单，销售额",
        _semantic_labels(["period", "request", "metric"]),
    )
    assert result.status == "clarify" and len(calls) == 1
    assert not result.goals[0].attachment_order_question


@pytest.mark.parametrize(
    "q,roles",
    [
        ("2036年6月销售额", ["period", "metric"]),
        ("能帮我捋捋2036年6月销售额是什么水平", ["request", "period", "metric", "request"]),
    ],
)
def test_incomplete_semantics_cannot_fall_back_to_phrase_matching(q, roles):
    result, calls = _role_route(q, dict(roles=roles, row_scope="all"))
    assert result.status == "clarify" and len(calls) == 1
    assert not result.goals[0].attachment_order_question


def test_structured_review_is_single_use_and_can_never_be_submitted_as_a_raw_proof():
    from app.domain.query_routing.attachment_order_question import (
        OrderRoleLabels,
        OrderReviewWindow,
    )

    query = "所有订单，2041年2月销售额"
    labels = OrderRoleLabels(**_semantic_labels(["request", "period", "metric"]))
    window = OrderReviewWindow(lambda _: labels)
    verified = window.resolve(query, labels, replacement=False)
    assert verified and not window.resolve(query, labels, replacement=False)
    assert not OrderReviewWindow(lambda _: labels).resolve(
        query, verified.proposal, replacement=False
    )
    assert not attachment_order_question(query, proposal=verified.proposal)
    assert not attachment_order_question(
        query,
        proposal=verified.proposal,
        framing_review_sha256=verified.framing_review_sha256,
        scope_partition=verified.scope_partition[:-1],
    )


@pytest.mark.parametrize(
    "scope", ["非全部订单", "排除全部订单", "不是所有订单", "我没说全部订单", "全部订单之外"]
)
def test_mention_of_scope_is_not_confirmation(scope):
    query = f"{scope}，2040年6月销售额"
    labels = _semantic_labels(["request", "period", "metric"])
    result, calls = _role_route(query, labels)
    assert len(calls) == 1 and result.status == "clarify"
    assert result.missing_requirements == ("attachment_order_scope",)


@pytest.mark.parametrize("extra", ["品类甲", "公铁联运", "审批过的", "分公司乙", "去年新签的"])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_both_models_can_miss_a_filter_without_authorizing_all_rows(extra, position):
    text = ["2036年3月", "销售额"]
    roles = ["period", "metric"]
    text.insert(position, extra + "合计")
    roles.insert(position, "request")
    result, calls = _role_route("".join(text), _semantic_labels(roles))
    assert len(calls) == 1 and result.status == "clarify"
    assert not result.goals[0].attachment_order_question


def test_structured_missing_scope_is_a_real_pre_execution_question(tmp_path, monkeypatch):
    from app.tests.test_p6_attachment_chat_recovery import _chat_case, _answer_text

    q = "劳您掌掌眼，2030年5月的销售额，跟上个月相比究竟如何？"
    task = _candidate(q)
    task["goal_candidates"][0]["order_intent"] = _semantic_labels(
        ["request", "period", "request", "metric", "request", "mom", "request"]
    )
    provider = Generator([task])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._Model", lambda _: model)
    events, _, plans, calls, results, views = _chat_case(
        tmp_path, monkeypatch, question=q, shipment_allowed=True, order_calculation_enabled=True
    )
    assert len(plans) == 1 and plans[0].plan.disposition == "clarify"
    assert not calls and not results and not views and len(provider.calls) == 1
    assert "全部订单" in _answer_text(events) and "完整问题" in _answer_text(events)


@pytest.mark.parametrize(
    "legacy",
    [
        _intent(phrasing=["劳驾"]),
        _intent(phrasing=["能请您搭把手吗"]),
        _intent(segments=[{"text": "劳驾", "role": "request"}]),
    ],
)
def test_older_framing_cannot_satisfy_missing_scope(legacy):
    from app.domain.query_routing.attachment_order_question import OrderReviewWindow

    phrase = legacy["phrasing"][0] if legacy["phrasing"] else "劳驾"
    w = OrderReviewWindow(lambda q: pytest.fail("review cannot replace confirmation"))
    assert not w.resolve(
        phrase + "，2030年5月销售额合计", OrderIntentProposal(**legacy), replacement=False
    )
    assert w.unclear_scope


@pytest.mark.parametrize(
    "q,roles",
    [
        ("2041年2月销售额", ["period", "metric"]),
        ("查2041年2月销售额合计", ["request", "period", "metric", "request"]),
        ("2041年2月销售额同比", ["period", "metric", "yoy"]),
    ],
)
def test_matching_independent_operands_do_not_need_a_second_model_or_explicit_scope(q, roles):
    result, calls = _role_route(q, _semantic_labels(roles))
    expected = attachment_order_question(q)
    assert expected and len(calls) == 1 and result.status == "proceed"
    assert result.goals[0].attachment_order_question == expected


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize(
    "query,first,complete",
    [
        (
            ORDERS,
            _semantic_labels(
                ["source", "period", "request", "metric", "request", "unit", "request"],
                operation="other",
            ),
            ["source", "period", "request", "metric", "request", "unit", "request"],
        ),
        (
            "只用这份附件，2026年7月销售额是多少万元？",
            _semantic_labels(["source", "period", "metric", "request", "unit"]),
            ["source", "request", "period", "metric", "request", "unit", "request"],
        ),
        (
            "这份文件，2036年1月销售额是多少万元？",
            _semantic_labels(["source", "period", "metric", "request", "unit"]),
            ["source", "request", "period", "metric", "request", "unit", "request"],
        ),
        (
            "2037年11月，销售额环比？",
            _semantic_labels(["period", "request", "metric", "mom"]),
            ["period", "request", "metric", "mom", "request"],
        ),
        (
            "2038年3月销售金额和实际应付金额",
            _semantic_labels(["period", "metric", "request"], operation="other"),
            ["period", "metric", "request"],
        ),
        (
            "统计2032年2月销售额及订单编号",
            _semantic_labels(["request", "period", "metric", "request"], operation="other"),
            ["request", "period", "metric", "request"],
        ),
    ],
)
def test_independent_order_review_recovers_only_complete_matching_terms(
    query, first, complete, compact
):
    expected = attachment_order_question(query)
    assert expected
    result, calls = _role_route(query, first, compact=compact, second=_semantic_labels(complete))
    assert len(calls) == 2 and "独立核验" in calls[1] and query in calls[1]
    assert "order_intent" not in calls[1] and "whole_input" not in calls[1]
    assert result.status == "proceed"
    (goal,) = result.goals
    assert goal.standalone_query == query and goal.attachment_order_question == expected
    assert GoalSpec.model_validate_json(goal.model_dump_json()) == goal


@pytest.mark.parametrize(
    "query,roles,operation",
    [
        ("2034年5月销售额", ["period", "metric"], "other"),
        ("2034年5月销售额及订单号", ["period", "metric", "request"], "compare"),
        ("2034年5月销售额及订单号", ["metric", "period", "request"], "other"),
        ("2034年5月销售额及订单号", ["period", "metric"], "sum"),
        ("2034年5月，销售额及订单号", ["period", "metric", "request"], "other"),
        ("2034年5月 销售额", ["period", "metric"], "sum"),
        ("2034年5月的销售额？", ["period", "metric", "request"], "sum"),
        ("2034年5月销售额？", ["period", "condition"], "sum"),
        ("2034年5月销售额？", ["period", "metric", "request", "request"], "sum"),
        ("2034年5月销售额？", ["period", "metric"], "compare"),
        ("附件，" * 17 + "2034年5月销售额及订单号", [], "other"),
        ("只看北区2034年5月销售额？", ["request", "period", "metric"], "sum"),
        ("全部订单，2034年5月销售额？", ["request", "period", "metric"], "sum"),
    ],
)
def test_independent_order_review_never_repairs_missing_business_conditions(
    query, roles, operation
):
    result, calls = _role_route(query, _semantic_labels(roles, operation=operation))
    assert result.status == "clarify" and not result.goals[0].attachment_order_question
    assert len(calls) == 1


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize(
    "change",
    [
        {"source": "other"},
        {"measure": "other"},
        {"unresolved": [1]},
        {"filters": [2]},
    ],
)
def test_independent_order_review_cannot_erase_either_opinion(first, change):
    initial = _semantic_labels(["period", "metric"], **(change if first else {}))
    final = _semantic_labels(["period", "metric", "request"], **({} if first else change))
    result, calls = _role_route("2050-03销售额？", initial, second=final)
    assert len(calls) == (1 if first else 2)
    assert result.status == "clarify" and not result.goals[0].attachment_order_question


@pytest.mark.parametrize(
    "second",
    [
        "{",
        _semantic_labels(["period", "metric"]),
        _semantic_labels(["period", "metric", "request"], operation="other"),
        _semantic_labels(["period", "metric", "request"]) | {"row_scope": "filtered"},
        _semantic_labels(["metric", "period", "request"]),
        _semantic_labels(["period", "metric", "condition"]),
    ],
)
def test_independent_order_review_fails_closed_and_shares_repair_budget(second):
    first = _semantic_labels(["period", "metric"])
    result, calls = _role_route("2050-03销售额？", first, second=second)
    assert len(calls) == 2 and result.status == "clarify"
    assert not result.goals[0].attachment_order_question
    exhausted, calls = _role_route("2050-03销售额？", first, repair=True)
    assert len(calls) == 2 and "独立核验" not in calls[1]
    assert exhausted.status == "clarify" and not exhausted.goals[0].attachment_order_question


def test_independent_order_review_preserves_source_rows_and_supplemental_payable(
    tmp_path, monkeypatch
):
    query = "2038年9月销售额、实际应付金额和订单编号"
    roles = ["period", "metric", "request"]
    task = _candidate(query)
    task["goal_candidates"][0].update(order_intent=_semantic_labels(roles, operation="other"))
    provider = Generator([task, _semantic_labels(roles)])
    model = LlmSemanticUnderstander(provider, contract_version="v2", order_calculation_enabled=True)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._Model", lambda _: model)
    path = tmp_path / "independent.csv"
    path.write_text(
        "order_id,sale_date,sales_amount_cny,actual_payable_cny\n"
        "W01,2038-09-08,80000,70000\nW02,2038-09-11,20000,20000\nW03,2038-10-01,510000,490000\n",
        encoding="utf8",
    )
    answer = _run(tmp_path, monkeypatch, query, path)
    assert len(provider.calls) == 2 and "独立核验" in provider.calls[1]
    assert all("independent.csv" not in prompt and "W01" not in prompt for prompt in provider.calls)
    assert "销售额合计 10 万元" in answer and "实际应付合计 9 万元" in answer
    assert "第2行，订单 W01" in answer and "第3行，订单 W02" in answer and "W03" not in answer


def test_even_independent_math_cannot_override_the_model_filter():
    q = "查2041年2月销售额合计"
    assert attachment_order_question(q)
    labels = _semantic_labels(["condition", "period", "metric", "request"], filters=[1])
    result, calls = _role_route(q, dict(labels, row_scope="filtered"))
    assert (
        result.status == "proceed"
        and not result.goals[0].attachment_order_question
        and len(calls) == 1
    )


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize(
    "query,roles",
    [
        ("按客户分解2038年9月销售额同比变化", ["request", "period", "metric", "yoy", "request"]),
        ("2035年3月销售额、实际应付金额和订单编号", ["period", "metric", "request"]),
        ("调查2032年11月销售额环比增长原因", ["request", "period", "metric", "mom", "request"]),
        ("2034年1月至4月共四个月销售额合计", ["period", "request", "metric", "request"]),
        (
            "按客户所属销售区域拆分2029年1月销售额环比变化",
            ["request", "period", "metric", "mom", "request"],
        ),
    ],
)
def test_verified_extra_outputs_survive_semantic_routing(query, roles, compact):
    expected = attachment_order_question(query)
    assert expected
    result, calls = _role_route(query, _semantic_labels(roles), compact=compact)
    assert result.status == "proceed" and len(calls) == 1
    goal = result.goals[0]
    assert goal.attachment_order_question == expected
    assert GoalSpec.model_validate_json(goal.model_dump_json()) == goal
    for change in (dict(filters=[1]), dict(unresolved=[1]), dict(measure="other")):
        blocked, _ = _role_route(query, _semantic_labels(roles, **change), compact=compact)
        assert not blocked.goals[0].attachment_order_question


@pytest.mark.parametrize("extra", ["排除样品", "零售渠道", "折后净额", "超过3000元", "仅华南"])
def test_verified_extra_outputs_never_hide_selectors(extra):
    query = f"2039年12月销售额同比，按客户拆分，{extra}"
    result, _ = _role_route(query, _semantic_labels(["period", "metric", "yoy", "request"]))
    assert result.status == "clarify" and not result.goals[0].attachment_order_question


@pytest.mark.parametrize(
    "query, roles",
    [
        ("比较2043年7月销售额", ["request", "period", "metric"]),
        ("2043年7月销售额变化率", ["request", "period", "metric", "request"]),
        ("2043年7月销售额不算已退款", ["request", "period", "metric", "request"]),
        ("2043年7月销售额，仅看部分订单", ["request", "period", "metric", "request"]),
    ],
)
def test_explicit_row_confirmation_cannot_override_conflicting_operands(query, roles):
    result, calls = _role_route("全部订单\n" + query, _semantic_labels(roles))
    assert result.status == "clarify" and not result.goals[0].attachment_order_question
    assert len(calls) == 1


@pytest.mark.parametrize("scope", ["全部订单", "所有订单"])
def test_standalone_scope_line_in_full_resubmission(scope):
    query = scope + "\n能替我做个小结吗，2037年4月销售金额拢一块儿？"
    result, calls = _role_route(query, _semantic_labels(["request", "period", "metric", "request"]))
    assert result.status == "proceed" and len(calls) == 2
    assert result.goals[0].standalone_query == query
    assert result.goals[0].attachment_order_question.month == date(2037, 4, 1)
