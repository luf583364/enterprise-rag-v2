"""Ordinary attachment QA with real CSV parsing, scope, verification and Delivery."""

from pathlib import Path

import pytest
import yaml

from app.application.analysis.attachment_order_calculation import AttachmentOrderCalculationStrategy
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.core.config import FeatureFlags
from app.domain.query_routing.attachment_order_question import attachment_order_question
from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.tests.test_attachment_sales_report import FIXTURE, _sales_store
from app.tests.test_p6_attachment_chat_recovery import _chat_case
from app.tests.test_route_plan_cutover import _answer_text


def test_order_calculation_switch(monkeypatch):
    key = "attachment_order_calculation_v1"
    flag = "FF_V2_" + key.upper()
    monkeypatch.delenv(flag, raising=False)
    assert not FeatureFlags(_env_file=None).attachment_order_calculation_v1
    root = Path(__file__).resolve().parents[4]
    for profile, env, enabled in (("example", ".env.example", False), ("local", ".env", True)):
        assert f"{flag}={str(enabled).lower()}" in configuration_surface_path(root, env).read_text(
            "utf8"
        )
        path = configuration_surface_path(root, f"apps/api/config/application.{profile}.yaml")
        assert yaml.safe_load(path.read_text("utf8"))["feature_flags"][key] is enabled


def _run(tmp_path, monkeypatch, query, path=FIXTURE, *, enabled=True):
    store, _ = _sales_store(tmp_path, path)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._store", lambda _: store)
    events, _, plans, calls, results, views = _chat_case(
        tmp_path, monkeypatch, question=query, order_calculation_enabled=enabled
    )
    assert len(plans) == len(calls) == len(results) == len(views) == 1, _answer_text(events)
    assert plans[0].plan.goals[0].attachment_sales_question is None
    result = results[0]
    assert result.citations and all(
        c.source_type == "temporary_attachment" for c in result.citations
    )
    if enabled and "销售额合计" in result.compatibility_text:
        citations = tuple(c.citation_id for c in result.citations)
        for index, citation in enumerate(result.citations, 1):
            assert f"rows:{index}-{index} " in citation.source_span
        for block in result.view_model.blocks:
            if block.citation_ids:
                assert block.citation_ids == citations
            for item in getattr(block, "items", ()):
                if getattr(item, "citation_ids", ()):
                    assert item.citation_ids == citations
    assert result.compatibility_text in _answer_text(events)
    return result.compatibility_text


ORDERS = "附件中2026年7月有哪些订单？销售额和实际应付各是多少万元？请给出来源行。"
COMPARE = "请用附件核对2026年7月销售额，同时给出同比、环比的增减额和变化率，金额按万元展示。"
CUSTOMERS = "附件中2026年7月相比6月，按客户拆分销售额变化。能据此判断哪些客户流失了吗？"
REGIONS = "仅按客户所属销售区域，分解附件里2026年7月销售额相对6月的变化，说明哪些区域抵消了下降。"
PREMISE = "请根据附件调查2026年7月销售额同比为什么下滑。"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (
            ORDERS,
            (
                "销售额合计 210 万元",
                "实际应付合计 205 万元",
                "第8行，订单 S07",
                "第9行，订单 S08",
                "第10行，订单 S09",
                "实际应付 108 万元",
            ),
        ),
        (PREMISE, ("210 万元", "170 万元", "同比增加 40 万元", "+23.53%", "未出现同比下滑")),
        (
            COMPARE,
            (
                "210 万元",
                "170 万元",
                "同比增加 40 万元",
                "+23.53%",
                "240 万元",
                "环比减少 30 万元",
                "-12.50%",
            ),
        ),
        (
            CUSTOMERS,
            (
                "E1 从 85 万元变为 50 万元，减少 35 万元",
                "E2 从 55 万元变为 50 万元，减少 5 万元",
                "S1 从 100 万元变为 110 万元，增加 10 万元",
                "净变化为减少 30 万元",
                "无法判断客户流失",
            ),
        ),
        (
            REGIONS,
            (
                "华东 从 140 万元变为 100 万元",
                "华南 从 100 万元变为 110 万元",
                "抵消",
                "净变化为减少 30 万元",
            ),
        ),
    ],
)
def test_monthly_answer(tmp_path, monkeypatch, query, expected):
    assert attachment_order_question(query)
    answer = _run(tmp_path, monkeypatch, query)
    for fragment in expected:
        assert fragment in answer, answer


@pytest.mark.parametrize(
    "query",
    [
        "2026年7月销售额只看华东",
        "2026年7月销售额排除客户A",
        "2026年7月销售额按发货区域拆分",
        "2026年7月销售额按元展示",
        "2026年7月销售额和利润",
        "2026年6月到8月华东销售额合计",
        "2026年6月到8月销售额合计及环比",
        "2026年6月到8月两个月销售额合计",
        "2026年6月到8月销售额合计，2025年7月销售额",
        "2026年12月到1月销售额合计",
        "2026年6月和8月销售额合计",
        "2026年6月到8月15日销售额合计",
        "2026年7月销售额同比环比为什么下滑",
        "2026年7月销售额相比5月",
        "2026年7月15日销售额",
        "2026年7月销售额同比不含退款",
        "2026年7月销售额同比，列出影响最大的客户",
    ],
)
def test_unresolved_requirements_stay_on_existing_path(query):
    assert attachment_order_question(query) is None


def test_disabled_keeps_original_strategy(tmp_path, monkeypatch):
    assert "实际应付合计" not in _run(tmp_path, monkeypatch, ORDERS, enabled=False)


@pytest.mark.parametrize(
    "query",
    [
        "给我附件里2026年6月到8月三个月完整销售额合计。",
        "2026年6月至8月销售额合计",
        "请用附件核算2026年6月—2026年8月销售额总计",
    ],
)
def test_missing_month_never_zero_or_full_total(tmp_path, monkeypatch, query):
    answer = _run(tmp_path, monkeypatch, query)
    assert "缺少2026年8月" in answer and "无法核定" in answer
    assert "小计" in answer and "450 万元" in answer
    assert "240 万元" in answer and "210 万元" in answer
    assert "合计为" not in answer and "销售额 0 万元" not in answer


def test_cross_year_missing_middle_and_explicit_zero(tmp_path, monkeypatch):
    query = "2027年12月到2028年2月销售额和实际应付合计"
    csv = tmp_path / "period.csv"
    data = (
        "order_id,sale_date,sales_amount_cny,actual_payable_cny\n"
        "A,2028-02-09,50000,30000\nB,2027-12-30,30000,20000\n"
        "C,2027-11-30,990000,980000\nD,2027-12-11,10000,10000\n"
    )
    csv.write_text(data, encoding="utf8")
    missing = _run(tmp_path, monkeypatch, query, csv)
    assert "缺少2028年1月" in missing and "小计" in missing
    assert "销售额 9 万元，实际应付 6 万元" in missing
    csv.write_text(data + "E,2028-01-18,0,0\n", encoding="utf8")
    complete = _run(tmp_path / "again", monkeypatch, query, csv)
    assert "合计" in complete and "小计" not in complete
    assert "2028年1月 销售额 0 万元" in complete
    assert "销售额 9 万元，实际应付 6 万元" in complete
    assert complete.index("2027年12月") < complete.index("2028年1月") < complete.index("2028年2月")


@pytest.mark.parametrize(
    "query",
    [
        "2026年7月的销售额是多少万元？",
        "只按本次新上传的附件，重新计算2026年7月的销售额是多少元？",
        "只按本次新上传的附件，重新计算2026年7月的实际应付是多少万元？",
        "只按本次新上传的附件，重新计算2026年7月的销售额是多少万元？只看华南。",
        "只按本次新上传的附件，重新计算2026年6月到7月的销售额合计是多少万元？",
    ],
)
def test_replacement_not_authorized_for_other_queries(query):
    assert attachment_order_question(query, replacement=True) is None


def test_verified_replacement_month_uses_only_new_csv(tmp_path, monkeypatch):
    from functools import partial

    from app.domain.context.query_plan import ATTACHMENT_MONTH_RECALCULATION, QueryPlan
    from app.tests import test_p6_attachment_chat_recovery as chat

    query = "请只按这次新上传的版本重新算同一个月。"
    plan = QueryPlan(
        raw_query=query,
        action="rewrite",
        relation_type="recent_context_followup",
        effective_query="只按本次新上传的附件，重新计算2026年7月的销售额是多少万元？",
        history_scope="none",
        rule_hit=ATTACHMENT_MONTH_RECALCULATION,
    )
    monkeypatch.setattr(chat, "_collect", partial(chat._collect, query_plan_override=plan))
    answer = _run(tmp_path, monkeypatch, query, FIXTURE.parent / "revised" / FIXTURE.name)
    assert "销售额合计 220 万元" in answer and "210 万元" not in answer
    plan.history_scope = "recent"
    untrusted = _run(tmp_path / "history", monkeypatch, query, FIXTURE)
    assert "销售额合计" not in untrusted


def test_revision_and_order_of_columns(tmp_path, monkeypatch):
    answer = _run(tmp_path, monkeypatch, ORDERS, FIXTURE.parent / "revised" / FIXTURE.name)
    assert "销售额合计 220 万元" in answer and "210 万元" not in answer
    path = tmp_path / "alternate.csv"
    path.write_text(
        "人民币实际应付（元）,订单号,人民币销售额（元）,销售日期\n"
        "20000,A-1,12345.67,2028-01-25\n100,D,999999,2027-12-01\n"
        "3500,B,12000,2028-01-01\n",
        encoding="utf8",
    )
    answer = _run(
        tmp_path / "second",
        monkeypatch,
        "2028年1月销售额与实际应付金额合计，列出订单号和来源行",
        path,
    )
    assert "销售额合计 2.434567 万元" in answer and "实际应付合计 2.35 万元" in answer
    assert "第2行，订单 A-1" in answer and "第4行，订单 B" in answer and "订单 D" not in answer


@pytest.mark.parametrize(
    ("query", "data", "expected", "absent"),
    [
        (
            "2028年1月销售额环比为什么增长",
            "A,2027-12-31,50000\nB,2028-01-23,15000",
            ("环比减少 3.5 万元", "-70.00%", "未出现环比增长"),
            "同比",
        ),
        (
            "2028年1月销售额环比",
            "A,2027-12-31,0\nB,2028-01-23,15000",
            ("环比增加 1.5 万元", "基期金额非正"),
            "%",
        ),
        (
            "2028年1月销售额同比和环比",
            "A,2027-12-31,10000\nB,2028-01-23,15000",
            ("环比增加 0.5 万元", "同比无法核定", "缺少 2027-01"),
            "同比增加",
        ),
        ("2028年1月销售额合计", "A,2028-01-01,20000\nA,2028-01-23,15000", ("重复",), "合计 3.5"),
        ("2028年1月销售额合计", "A,2028-01-01,20000\n合计,2028-01-23,20000", ("合计行",), "合计 4"),
        ("2028年1月销售额合计", "A,2028-01-01,不可用", ("格式有误",), "合计 0"),
        ("2028年1月销售额和实际应付各是多少", "A,2028-01-01,20000", ("缺少", "实际应付"), "合计 2"),
    ],
)
def test_alternate_months_and_gaps(tmp_path, monkeypatch, query, data, expected, absent):
    path = tmp_path / "export.csv"
    path.write_text("order_id,sale_date,sales_amount_cny\n" + data + "\n", encoding="utf8")
    answer = _run(tmp_path, monkeypatch, query, path)
    assert all(part in answer for part in expected) and absent not in answer, answer


@pytest.mark.parametrize(
    ("query", "before", "after", "reason"),
    [
        (CUSTOMERS, "S07,2026-07-10,E1", "S07,2026-07-10,E9", "不能把缺行当作零"),
        (ORDERS, "actual_payable_cny", "sales_amount_cny", "列名重复"),
        (ORDERS, "shipping_region", "currency", "币种"),
        (ORDERS, "500000,490000", "500000,未知", "实际应付缺失"),
    ],
)
def test_ambiguous_input(tmp_path, monkeypatch, query, before, after, reason):
    path = tmp_path / "edited.csv"
    path.write_text(FIXTURE.read_text("utf8").replace(before, after), encoding="utf8")
    answer = _run(tmp_path, monkeypatch, query, path)
    assert reason in answer and "实际应付合计" not in answer and "E9 从" not in answer, answer


def test_calculation_proof_rejects_missing_fields_and_wrong_evidence(tmp_path, monkeypatch):
    captured = []
    propose = AttachmentOrderCalculationStrategy.propose

    def observe(strategy, request):
        candidates = propose(strategy, request)
        captured.append((strategy, request, candidates))
        return candidates

    monkeypatch.setattr(AttachmentOrderCalculationStrategy, "propose", observe)
    _run(tmp_path, monkeypatch, ORDERS)
    ((strategy, request, candidates),) = captured
    (claim,) = candidates.claims
    (calc,) = candidates.calculations
    assert len(calc.input_evidence_ids) == len(request.evidence.items) == 10
    # Reordering the bundle changes its fingerprint, never the underlying arithmetic.
    reverse = request.evidence.model_copy(update={"items": request.evidence.items[::-1]})
    assert reverse.bundle_hash != request.evidence.bundle_hash
    assert strategy.verify(calc, reverse).outcome == "unsupported"
    recalculated, limited = strategy._calculate(reverse)
    assert not limited and recalculated.result == calc.result
    assert recalculated.input_evidence_ids == calc.input_evidence_ids
    assert recalculated.calculation_id != calc.calculation_id
    assert strategy.verify(recalculated, reverse).outcome == "supported"
    assert strategy.strategy_id == "attachment-order-calculation"
    assert calc.formula_id == "sales.order_monthly.v1"
    verifier = ClaimVerifierV2(calculation_verifier=strategy)
    missing = claim.text.split("\n\n", 1)[1]
    assert "合计" not in missing and "S09" in missing
    for update in (
        {"text": missing},
        {"evidence_ids": claim.evidence_ids[:-1]},
        {"scope": claim.scope.model_copy(update={"subject_refs": ("different",)})},
    ):
        bad = candidates.model_copy(update={"claims": (claim.model_copy(update=update),)})
        assert verifier.verify(request, bad).outcome == "refused"
    assert verifier.verify(request, candidates, deadline_ns=0).outcome == "refused"
    for update in (
        {"result": missing},
        {"input_evidence_ids": calc.input_evidence_ids[:-1]},
        {"formula_id": "sales.investigation.v1"},
    ):
        assert (
            strategy.verify(calc.model_copy(update=update), request.evidence).outcome
            == "unsupported"
        )
    altered = request.evidence.model_copy(update={"revision": request.evidence.revision + 1})
    assert strategy.verify(calc, altered).outcome == "unsupported"
    subset = request.evidence.model_copy(update={"items": request.evidence.items[:-1]})
    assert strategy.verify(calc, subset).outcome == "unsupported"
    clipped = request.model_copy(update={"evidence": subset})
    limited = propose(strategy, clipped)
    assert limited.outcome == "ready_with_limitations"
    assert "合计 210" not in limited.claims[0].text


def test_non_order_csv_stays_on_ordinary_path(tmp_path, monkeypatch):
    path = tmp_path / "summary.csv"
    path.write_text("sales_month,sales_amount_cny\n2026-07,35000\n", encoding="utf8")
    answer = _run(tmp_path, monkeypatch, "2026年7月销售额合计", path)
    assert "sales_month" in answer and "逐单口径" not in answer


def test_no_calculation_for_unauthorized_attachment(tmp_path, monkeypatch):
    store, _ = _sales_store(tmp_path, FIXTURE)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._store", lambda _: store)
    _, _, _, calls, results, views = _chat_case(
        tmp_path, monkeypatch, question=ORDERS, owner_denied=True, order_calculation_enabled=True
    )
    assert not calls and not results and not views
