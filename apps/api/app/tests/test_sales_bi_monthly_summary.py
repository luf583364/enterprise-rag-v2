import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.application.governed_sales_analysis import with_monthly_summary
from app.domain.analytics.monthly_summary import monthly_statistics
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.application.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.tests.test_governed_period_sum_downstream import _case


VALUES = (
    "1418332346",
    "914421936",
    "994068490",
    "967212548.25",
    "1239708177",
    "1133068677.5",
    "1585355492.25",
    "1330971801.5",
    "1431684817",
    "921304711",
    "1110489140",
    "1158161307.25",
)


def test_approved_twelve_month_example_uses_exact_decimals_and_comparable_windows():
    points = tuple((date(2025, index + 1, 1), Decimal(value)) for index, value in enumerate(VALUES))
    stats = {
        item.formula_id.removeprefix("monthly_summary."): item
        for item in monthly_statistics(points, unit=None)
    }
    assert stats["mean"].value == Decimal("1183731620.3125")
    assert stats["peak"].value == Decimal(VALUES[6]) and stats["peak"].period == "2025-07"
    assert stats["low"].value == Decimal(VALUES[1])
    assert stats["half_change"].value == Decimal("13.0670")
    assert stats["quarter.2025-Q4"].value == Decimal("3189955158.25")
    assert stats["quarter_change.2025-Q4"].value == Decimal("-26.6342")
    assert stats["largest_decline.2025-10"].period == "2025-10 较 2025-09"
    assert all(item.unit in {None, "percent"} for item in stats.values())


def test_single_month_zero_baseline_ties_and_incomplete_quarters_are_explicit():
    one = monthly_statistics(((date(2025, 2, 1), Decimal("9007199254740993.0100")),), unit=None)
    assert one[1].value == Decimal("9007199254740993.0100")
    assert not any("change" in item.formula_id or "quarter." in item.formula_id for item in one)
    zero = monthly_statistics(
        ((date(2025, 1, 1), Decimal(0)), (date(2025, 2, 1), Decimal(0))), unit="count"
    )
    assert not any(item.unit == "percent" for item in zero)
    assert next(item for item in zero if item.formula_id.endswith("peak")).period == "2025-01"
    odd = monthly_statistics(
        tuple((date(2025, month, 1), Decimal(month)) for month in (2, 3, 4)), unit=None
    )
    assert next(item for item in odd if item.formula_id.endswith("half_change")).period.endswith(
        "（所选月份数为奇数）"
    )
    assert not any("quarter." in item.formula_id for item in odd)


@pytest.mark.parametrize(
    "points",
    [
        (),
        ((date(2025, 1, 1), Decimal(1)), (date(2025, 3, 1), Decimal(2))),
        ((date(2025, 1, 1), 1.1),),
    ],
)
def test_missing_months_and_non_decimal_sources_cannot_generate_summary(points):
    with pytest.raises(ValueError):
        monthly_statistics(points, unit=None)


def test_summary_round_trips_through_snapshot_delivery_and_answer_contracts():
    source, output, catalog, request = _case()
    snapshot = with_monthly_summary(source)
    assert with_monthly_summary(source).content_hash == snapshot.content_hash
    assert VerifiedAnalysisSnapshotV3.model_validate(snapshot.model_dump(mode="json")) == snapshot
    output = AnalysisOutputEnvelopeV2.create_from_verified_snapshot(
        verified_snapshot=snapshot,
        analysis_output_id="bi-summary-output",
        outcome=output.outcome,
        limitations=output.limitations,
        reason_codes=output.reason_codes,
        produced_at=output.produced_at,
    )
    _, answer, report = GovernedSalesDeliveryCoordinator().deliver(
        output,
        delivery_request=request,
        citation_catalog=catalog,
        analysis_directive=snapshot.analysis_input.directive,
        frozen_at=output.produced_at,
    )
    assert report.answer_view == answer
    items = next(block for block in answer.blocks if block.kind == "metric_grid").items
    assert (
        next(item for item in items if item.metric_id == "monthly_summary.mean").formatted_value
        == "2.0000 count"
    )


def test_twelve_month_evidence_runs_through_actual_analysis_and_delivery_with_rollback(monkeypatch):
    from app.tests.test_governed_evidence_pipeline_input_v2 import _compiled, _batch, _run
    from app.tests.test_governed_sales_analysis import _coordinator
    from app.domain.agent_run.delivery_v1 import DeliveryRequestV1

    typed, plan = _compiled(monkeypatch)
    evidence = _run(typed, plan, _batch(typed, plan, month_count=12))
    coordinator, _ = _coordinator()
    original = coordinator.analyze(
        evidence.analysis_input, produced_at=evidence.analysis_input.handoff_at
    )
    output = coordinator.analyze(
        evidence.analysis_input,
        produced_at=evidence.analysis_input.handoff_at,
        monthly_summary=True,
    )
    assert len(original.verified_snapshot.calculations) == 1
    assert len(original.verified_data_views[0].rows) == 12
    assert output.verified_data_views[0].rows == original.verified_data_views[0].rows
    assert output.verified_data_views[0].columns == original.verified_data_views[0].columns
    values = {
        item.formula_id: item.result_decimal for item in output.verified_snapshot.calculations
    }
    assert values["sales_order_count"] == Decimal(78)
    assert values["monthly_summary.mean"] == Decimal("6.5000")
    assert values["monthly_summary.half_change"] == Decimal("171.4286")
    request = DeliveryRequestV1(
        delivery_request_id="bi-real-chain",
        request_ref=output.request_ref,
        surface="chat",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        requested_at=output.produced_at,
    )
    _, answer, _ = GovernedSalesDeliveryCoordinator().deliver(
        output,
        delivery_request=request,
        citation_catalog=evidence.citation_catalog,
        analysis_directive=evidence.analysis_input.directive,
        frozen_at=output.produced_at,
    )
    assert len(next(block for block in answer.blocks if block.kind == "chart").categories) == 12
    assert len(next(block for block in answer.blocks if block.kind == "data_table").rows) == 12


@pytest.mark.parametrize(
    "change",
    [
        {"result_decimal": Decimal("123")},
        {"unit": "USD"},
        {"formula_id": "monthly_summary.unknown"},
        {"input_evidence_ids": ("other-source",)},
    ],
)
def test_summary_fails_closed_on_tampered_result_unit_formula_or_evidence(change):
    source, *_ = _case()
    snapshot = with_monthly_summary(source)
    payload = snapshot.model_dump(mode="python", exclude={"schema_version", "content_hash"})
    payload["calculations"] = (
        *snapshot.calculations[:-1],
        snapshot.calculations[-1].model_copy(update=change),
    )
    with pytest.raises(ValueError):
        VerifiedAnalysisSnapshotV3.create(**payload)


@pytest.mark.parametrize(
    "enabled,schema,expected",
    [
        (False, "structured-data-query-envelope.v1", False),
        (True, "structured-data-query-envelope.v1", True),
        (True, "query-envelope.v1", False),
    ],
)
def test_runtime_flag_only_extends_structured_bi_queries(monkeypatch, enabled, schema, expected):
    from app.application import governed_analytics_five_layer_nodes_v4 as nodes

    source, *_ = _case()
    observed = []

    class Reached(Exception):
        pass

    class Coordinator:
        def analyze(self, value, **kwargs):
            observed.append(kwargs)
            raise Reached

    monkeypatch.setattr(nodes, "_resolve", lambda *args: source.analysis_input)
    state = SimpleNamespace(
        lifecycle="analyzing",
        analysis_input_ref=None,
        updated_at=source.analysis_input.handoff_at,
        query_envelope_ref=SimpleNamespace(artifact_schema_version=schema),
    )
    with pytest.raises(Reached):
        asyncio.run(
            nodes.GovernedAnalyticsAnalysisNodeV4(
                coordinator=Coordinator(), monthly_summary_enabled=enabled
            ).run(state, None, cancellation=None)
        )
    assert observed[0].get("monthly_summary", False) is expected
