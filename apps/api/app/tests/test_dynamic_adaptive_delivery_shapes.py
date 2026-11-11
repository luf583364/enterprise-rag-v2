"""Synthetic V3 shape checks; no real model, business database or API acceptance."""

import asyncio
import json
from decimal import Decimal

import pytest

from app.application.analysis.analytics_explanation import AnalyticsExplanationService
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.application.model_access.model_evidence_scope import current_model_evidence
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.lf_metric_intent import lf_chat_output_shapes
from app.tests import test_governed_query_candidate_v1 as candidate_fixtures
from app.tests.test_execution_loop_delivery_compat_v3 import _closed
from app.tests.test_governed_sales_delivery import _request


def _question(monkeypatch, question, *, halves=False, **updates):
    original = candidate_fixtures._fixture

    def with_question(*args, **kwargs):
        values = list(original(*args, **kwargs))
        values[3] = AnalysisDirectiveV2.model_validate(
            values[3].model_dump()
            | {
                "resolved_query": question,
                "time_scope": "2024-01-01/2024-12-31",
                "period_comparison": "calendar_halves" if halves else None,
            }
        )
        return tuple(values)

    # Change the requested semantics before compilation; all child refs are rebuilt.
    monkeypatch.setattr(candidate_fixtures, "_fixture", with_question)
    return _closed(monkeypatch, output_shapes=lf_chat_output_shapes(question), **updates)


@pytest.mark.parametrize(
    ("question", "primary_count", "has_details"),
    [
        ("2024年销售订单总数是多少？", 1, False),
        ("分析2024年全年销售订单数情况", 4, True),
    ],
)
def test_v3_direct_and_overview_select_existing_verified_values(
    monkeypatch, question, primary_count, has_details
):
    output, catalog, plan, answer = _question(monkeypatch, question)
    assert output.verified_snapshot.analysis_input.schema_version == "analysis-input.v3"
    assert len(output.verified_snapshot.analysis_input.evidence.execution_batches) == 2
    assert answer.citations == catalog.citations
    grids = [block for block in answer.blocks if block.kind == "metric_grid"]
    assert len(grids[0].items) == primary_count
    assert next(
        item for item in grids[0].items if item.metric_id == "sales_order_count"
    ).value == Decimal(78)
    assert any(block.kind == "chart" for block in answer.blocks) is has_details
    assert any(block.kind == "data_table" for block in answer.blocks) is has_details
    assert any(block.kind == "key_findings" for block in answer.blocks) is has_details
    summaries = [block for block in answer.blocks if block.kind == "summary"]
    assert summaries[0].headline == "一句话结论"
    assert all(block.binding.calculation_ids and block.binding.evidence_ids for block in summaries)
    if has_details:
        assert all(
            block.visibility == "details" for block in answer.blocks if block.kind == "data_table"
        )
        assert all(block.visibility == "details" for block in grids[1:])
        assert len({item.calculation_id for block in grids for item in block.items}) == len(
            output.verified_snapshot.calculations
        )
    else:
        assert len(summaries) == 1
        assert "月均" not in summaries[0].body
    assert plan.analysis_output_ref == output.to_ref()
    assert AnswerViewModelV2.model_validate_json(answer.model_dump_json()) == answer


def test_v3_calendar_halves_compare_selected_original_months_once(monkeypatch):
    output, catalog, plan, answer = _question(
        monkeypatch, "比较2024年上半年和下半年的销售订单数", halves=True
    )
    snapshot = output.verified_snapshot
    assert snapshot.analysis_input.directive.period_comparison == "calendar_halves"
    primary = next(block for block in answer.blocks if block.label == "delivery.metrics.primary")
    assert {item.metric_id: item.value for item in primary.items} == {
        "calendar_half.baseline": Decimal(21),
        "calendar_half.current": Decimal(57),
        "calendar_half.difference": Decimal(36),
        "calendar_half.rate": Decimal("171.4286"),
    }
    findings = next(block for block in answer.blocks if block.kind == "key_findings")
    assert tuple(item.claim_id for item in findings.items) == tuple(
        item.claim_id for item in output.findings
    )
    assert all("不代表同比" in item.text for item in findings.items)
    original_ids = {item.evidence_id for item in snapshot.analysis_input.evidence.items}
    assert len(original_ids) == 12
    assert all(set(item.input_evidence_ids) <= original_ids for item in snapshot.calculations)
    assert set(plan.content_inventory.evidence_ids) == original_ids
    assert answer.citations == catalog.citations


@pytest.mark.parametrize(
    "question",
    [
        "分析2024年全年销售订单数情况",
        "分析2024年全年销售订单数情况，但不要图表",
    ],
)
def test_verified_monthly_and_quarter_text_accompanies_its_data(monkeypatch, question):
    output, _, plan, answer = _question(monkeypatch, question)
    blocks = answer.blocks
    supplementary_index = next(
        i for i, block in enumerate(blocks) if block.label == "delivery.metrics.supplementary"
    )
    assert blocks[supplementary_index + 1].label == "补充指标说明"
    assert "末月相对上月的变化率为 9.09%" in blocks[supplementary_index + 1].body
    quarter_index = next(
        i for i, block in enumerate(blocks) if block.label == "delivery.metrics.quarters"
    )
    quarter_text = blocks[quarter_index + 1]
    assert quarter_text.label == "季度对照说明"
    assert "2024-Q1 合计 6 单" in quarter_text.body
    assert "2024-Q2 合计 15 单，较 2024-Q1 增加 150.00%" in quarter_text.body
    assert "不代表同比" in quarter_text.body
    visual_kind = "chart" if any(block.kind == "chart" for block in blocks) else "data_table"
    visual_index = next(i for i, block in enumerate(blocks) if block.kind == visual_kind)
    monthly_text = blocks[visual_index + 1]
    assert monthly_text.label == "月度走势说明"
    assert "2024年12月最高" in monthly_text.body
    assert "后 6 个月合计较前 6 个月增加" in monthly_text.body
    assert all(
        block.kind == "summary"
        and block.visibility == "primary"
        and block.binding.calculation_ids
        and block.binding.evidence_ids
        and block.citation_ids
        for block in (quarter_text, monthly_text)
    )
    assert [block.order for block in blocks] == list(range(len(blocks)))
    assert [section.order for section in plan.sections] == list(range(len(blocks)))
    assert output.verified_snapshot is not None


def test_v3_diagnostic_question_delivers_change_facts_and_explicit_limit(monkeypatch):
    output, _, _, answer = _question(
        monkeypatch,
        "为什么2024年10月销售订单数下降？",
        value_updates={(2, 10): Decimal(5)},
    )
    calculations = {item.formula_id: item for item in output.verified_snapshot.calculations}
    decline = calculations["monthly_summary.largest_decline.2024-10"]
    assert decline.result_decimal < 0
    findings = next(block for block in answer.blocks if block.kind == "key_findings")
    assert any("2024-10" in item.text for item in findings.items)
    summaries = "\n".join(block.body for block in answer.blocks if block.kind == "summary")
    assert "不能判断变化的业务原因" in summaries
    assert all(item.statement_kind == "calculation" for item in output.findings)
    assert not any("需求下降导致" in item.text for item in findings.items)


def test_v3_rejected_model_cause_never_enters_delivery(monkeypatch):
    output, catalog, _, _ = _question(
        monkeypatch,
        "为什么2024年10月销售订单数下降？",
        value_updates={(2, 10): Decimal(5)},
    )
    before = output.model_dump_json()

    class RejectedCause:
        """Scripted verification mechanism only, never a real model assessment."""

        def __init__(self):
            self.calls = []

        def complete(self, request):
            assert current_model_evidence() == output.verified_snapshot.analysis_input.evidence
            self.calls.append(request)
            payload = json.loads(request.prompt.split("\n", 1)[1])
            if request.operation.endswith("propose"):
                return json.dumps(
                    {
                        "paragraphs": [
                            {
                                "kind": "interpretation",
                                "text": "销售下降由客户需求下降导致。",
                                "fact_ids": ["f0"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                )
            return json.dumps(
                {
                    "candidate_hash": payload["candidate_hash"],
                    "supported": [False],
                    "reason_codes": ["UNGROUNDED_CAUSE"],
                }
            )

    port = RejectedCause()
    enriched = asyncio.run(AnalyticsExplanationService(port).enrich(output))
    assert len(port.calls) == 2
    assert enriched.explanation.reason_code == "EXPLANATION_UNVERIFIED"
    assert enriched.verified_snapshot == output.verified_snapshot
    assert enriched.verified_data_views == output.verified_data_views
    assert output.model_dump_json() == before
    result, answer, _ = GovernedSalesDeliveryCoordinator(compose_chat=True).deliver(
        enriched,
        delivery_request=_request(enriched).model_copy(update={"surface": "chat"}),
        citation_catalog=catalog,
        analysis_directive=enriched.verified_snapshot.analysis_input.directive,
        frozen_at=enriched.produced_at,
    )
    assert result.plan is not None and answer is not None
    text = "\n".join(
        getattr(block, "body", "")
        + "\n".join(getattr(item, "text", "") for item in getattr(block, "items", ()))
        for block in answer.blocks
    )
    assert "需求下降导致" not in text
    assert "不能判断变化的业务原因" in text
    assert current_model_evidence() is None
