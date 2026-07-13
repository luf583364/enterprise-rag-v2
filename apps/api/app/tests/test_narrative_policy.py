from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.domain.analytics.narrative import (
    BANNED_TERMS,
    SECTION_LABELS,
    NarrativeGenerator,
    NarrativePolicyError,
    render_template,
    validate_narrative,
)
from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.statistical import StructuredAnalysisResult
from app.domain.analytics.time_model import TimeRange


def _plan() -> AnalyticsQueryPlan:
    return AnalyticsQueryPlan(
        plan_id="narrative-test",
        analysis_type="total",
        metric_ids=["sales_amount_total"],
        time_range=TimeRange(period_type="month", start=date(2025, 12, 1), end=date(2025, 12, 31)),
        comparison="mom",
        requested_by_role="admin",
    )


def _result() -> StructuredAnalysisResult:
    timestamp = datetime(2025, 12, 31, 12, 0, tzinfo=timezone.utc)
    kpis = [
        {
            "metric_id": "sales_amount_total",
            "value": Decimal("33775.89"),
            "previous_value": Decimal("26844.39"),
            "delta": Decimal("6931.50"),
            "delta_pct": Decimal("25.82"),
        }
    ]
    tables = [
        {
            "columns": ["sales_amount_total"],
            "rows": [[Decimal("33775.89")]],
            "title": "核心指标",
        }
    ]
    return StructuredAnalysisResult(
        plan_id="narrative-test",
        generated_at=timestamp,
        data_as_of=timestamp,
        kpis=kpis,
        charts=[],
        tables=tables,
        row_count=7,
        source_query_ids=["narrative-test"],
        narrative_facts={
            "data_range": {
                "start": "2025-12-01",
                "end": "2025-12-31",
                "timezone": "Asia/Shanghai",
            },
            "kpis": kpis,
            "tables": tables,
            "data_as_of": timestamp.isoformat(),
            "source_query_ids": ["narrative-test"],
            "unknown_customer_rows": 0,
            "unknown_product_rows": 0,
            "unknown_region_rows": 0,
            "quantity_missing_unit_rows": 0,
        },
    )


def test_template_has_all_fixed_sections_in_order_and_passes_policy():
    text = render_template(_result(), _plan())

    validate_narrative(text, reference_template=text)
    positions = [text.index(f"【{label}】") for label in SECTION_LABELS]
    assert positions == sorted(positions)
    assert not any(term in text for term in BANNED_TERMS)


def test_banned_terms_fail_without_explicit_evidence_annotation():
    template = render_template(_result(), _plan())

    with pytest.raises(NarrativePolicyError, match="unsupported"):
        validate_narrative(template + "\n原因是市场变化。", reference_template=template)

    validate_narrative(
        template + "\n原因是已记录事件。证据来源：审批通过的业务事件 EA。",
        reference_template=template,
    )


def test_llm_numeric_mutation_is_detected_and_falls_back_to_template():
    result = _result()
    plan = _plan()
    template = render_template(result, plan)
    generator = NarrativeGenerator(lambda _prompt: template.replace("33775.89", "999.99"))

    outcome = generator.generate(result, plan, mode="template_llm")

    assert outcome.fallback_used
    assert outcome.text == template
    assert "999.99" not in outcome.text


def test_three_narrative_modes_keep_identical_numbers_when_valid():
    result = _result()
    plan = _plan()
    template = render_template(result, plan)
    template_llm = NarrativeGenerator(lambda prompt: prompt.split("\n", 1)[1]).generate(
        result, plan, mode="template_llm"
    )
    pure_llm = NarrativeGenerator(lambda _prompt: template).generate(result, plan, mode="pure_llm")
    deterministic = NarrativeGenerator().generate(result, plan, mode="template")

    assert not deterministic.fallback_used
    assert not template_llm.fallback_used
    assert not pure_llm.fallback_used
    for outcome in (deterministic, template_llm, pure_llm):
        validate_narrative(outcome.text, reference_template=template)
    assert template_llm.prompt_tokens > 0
    assert pure_llm.prompt_tokens > template_llm.prompt_tokens
