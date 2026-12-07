from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.governed_sales_analysis import GovernedSalesAnalysisCoordinator
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV3
from app.domain.agent_run.governed_analytics_policy import P0_SALES_METRIC_IDS
from app.tests.test_governed_analysis_v2 import _analysis_input
from app.tests.test_governed_monthly_sales_execution import _compiled, _row
from app.tests.test_governed_sales_evidence_pipeline import (
    _batch,
    _payload,
    _provenance,
    _run,
    _standard_result,
)
from app.tests.test_governed_analytics_execution_v2 import _standard_report_compilation

_AMOUNT_METRICS = {
    "sales_amount_total",
    "sales_actual_payable_total",
    "locked_sales_amount_total",
    "locked_sales_actual_payable_total",
}


class _RecordingStrategy:
    def __init__(self, events: list[str]) -> None:
        self._events = events
        self._inner = StructuralAnalysisStrategy()

    def propose_v2(self, analysis_input):
        self._events.append("strategy")
        return self._inner.propose_v2(analysis_input)


class _RecordingVerifier:
    def __init__(self, events: list[str]) -> None:
        self._events = events
        self._inner = ClaimVerifierV2()
        self.call_count = 0

    def verify_v2(self, analysis_input, candidates):
        self._events.append("verifier")
        self.call_count += 1
        return self._inner.verify_v2(analysis_input, candidates)


class _RecordingBuilder:
    def __init__(self, events: list[str]) -> None:
        self._events = events
        self._inner = VerifiedSnapshotBuilderV2()

    def build_v3(self, analysis_input, candidates, verification):
        self._events.append("builder")
        return self._inner.build_v3(analysis_input, candidates, verification)


def _coordinator(events: list[str] | None = None):
    events = events if events is not None else []
    verifier = _RecordingVerifier(events)
    return (
        GovernedSalesAnalysisCoordinator(
            strategy=_RecordingStrategy(events),
            verifier=verifier,
            snapshot_builder=_RecordingBuilder(events),
        ),
        verifier,
    )


def _partial_period_input():
    compiled = _compiled(
        data_as_of=datetime(2022, 6, 6, 3, 45, tzinfo=UTC),
        period_start=date(2022, 6, 1),
        period_end_exclusive=date(2022, 7, 1),
    )
    provenance = _provenance(compiled)
    payload = _payload(compiled, provenance, rows=(_row(period_month=date(2022, 6, 1)),))
    compiled, plan, batch = _batch(compiled=compiled, payload=payload)
    return _run(compiled, plan, batch).analysis_input


def test_coordinator_runs_one_verifier_and_builds_exact_p0_time_series() -> None:
    analysis_input = _analysis_input()
    events: list[str] = []
    coordinator, verifier = _coordinator(events)

    output = coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)

    assert events == ["strategy", "verifier", "builder"]
    assert verifier.call_count == 1
    assert output.outcome == "deliverable_with_limitations"
    assert output.verified_snapshot is not None
    assert output.verified_snapshot.calculations == ()
    assert output.verified_snapshot.comparison_matrices == ()
    view = output.verified_data_views[0]
    assert view.kind == "time_series"
    assert tuple(column.column_id for column in view.columns) == (
        "sales_month",
        *P0_SALES_METRIC_IDS,
    )
    assert len(view.rows) == 1
    row = view.rows[0]
    month = row.cells[0]
    assert month.value == "2022-06"
    assert month.dimension_id == "sales_month"
    assert len(month.evidence_ids) == 6
    metric_cells = {cell.column_id: cell for cell in row.cells[1:]}
    assert all(type(cell.value) is Decimal for cell in metric_cells.values())
    assert all(cell.value_type == "decimal" for cell in metric_cells.values())
    assert all(metric_cells[metric_id].value_type != "currency" for metric_id in _AMOUNT_METRICS)
    assert (
        metric_cells["sales_order_count"].evidence_ids
        != metric_cells["locked_sales_order_count"].evidence_ids
    )


@pytest.mark.parametrize("granularity", ["day", "week", "month"])
def test_standard_report_analysis_sums_only_primary_and_previous_roles(
    monkeypatch: pytest.MonkeyPatch,
    granularity: str,
) -> None:
    compilation, *_ = _standard_report_compilation(monkeypatch, granularity)
    evidence = _standard_result(compilation)
    coordinator, _ = _coordinator()

    for metric_result in evidence.metric_results:
        analysis_input = metric_result.analysis_input
        output = coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)
        snapshot = output.verified_snapshot
        assert snapshot is not None
        assert len(snapshot.calculations) == 2
        calculation_roles = {
            next(
                item.candidate.content.observation.report_window.window_role
                for item in analysis_input.evidence.items
                if item.evidence_id == calculation.input_evidence_ids[0]
            )
            for calculation in snapshot.calculations
        }
        assert calculation_roles == {"primary", "previous_period"}
        assert {view.title_key for view in output.verified_data_views} >= {
            "analysis.report.primary",
            "analysis.report.previous_period",
        }
        trend_ids = {
            item.evidence_id
            for item in analysis_input.evidence.items
            if item.candidate.content.observation.report_window.window_role == "trend"
        }
        assert all(
            not trend_ids.intersection(calculation.input_evidence_ids)
            for calculation in snapshot.calculations
        )
        assert all(
            item.verification_mode == "exact_analytics_observation"
            for item in snapshot.candidate_set.facts
        )
        assert snapshot.comparison_matrices == ()


def test_standard_analysis_preserves_exact_omitted_sections_as_limitations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, *_ = _standard_report_compilation(
        monkeypatch,
        "month",
        sales_profile_updates={
            "date_ranges": (
                {
                    "time_role_id": "sales_order_period",
                    "range_start": datetime(2025, 1, 1, tzinfo=UTC),
                    "range_end": datetime(2025, 12, 31, 16, 42, 29, tzinfo=UTC),
                    "non_null_row_count": 10,
                },
            )
        },
    )
    metric_result = _standard_result(compilation).metric_results[0]
    coordinator, _ = _coordinator()

    output = coordinator.analyze(
        metric_result.analysis_input,
        produced_at=metric_result.analysis_input.handoff_at,
    )

    assert output.outcome == "deliverable_with_limitations"
    assert {item.code for item in output.limitations} >= {
        "REPORT_SECTION_TREND_OMITTED_MISSING_EVIDENCE",
        "REPORT_SECTION_YEAR_OVER_YEAR_OMITTED_MISSING_EVIDENCE",
    }
    assert {view.title_key for view in output.verified_data_views} == {
        "analysis.report.primary",
        "analysis.report.previous_period",
    }


def test_analysis_module_has_no_oracle_or_execution_tool_dependency() -> None:
    source = Path(GovernedSalesAnalysisCoordinator.__module__.replace(".", "/") + ".py")
    module_source = (Path(__file__).parents[1] / source.relative_to("app")).read_text(
        encoding="utf-8"
    )

    assert "oracle" not in module_source.lower()
    assert "governed_analytics_tool" not in module_source


def test_coordinator_sorts_months_without_copying_metric_evidence() -> None:
    analysis_input = _analysis_input(months=2)
    coordinator, _ = _coordinator()

    output = coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)

    rows = output.verified_data_views[0].rows
    assert [row.cells[0].value for row in rows] == ["2022-06", "2022-07"]
    first = {cell.column_id: cell for cell in rows[0].cells[1:]}
    second = {cell.column_id: cell for cell in rows[1].cells[1:]}
    for metric_id in P0_SALES_METRIC_IDS:
        assert first[metric_id].evidence_ids != second[metric_id].evidence_ids
        assert first[metric_id].period_start != second[metric_id].period_start


def test_coordinator_preserves_currency_and_partial_period_limitations() -> None:
    analysis_input = _partial_period_input()
    coordinator, _ = _coordinator()

    output = coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)

    limitations = {item.code: item for item in output.limitations}
    assert set(limitations) == {
        "SOURCE_CURRENCY_UNCONFIRMED",
        "PARTIAL_PERIOD_DATA_AS_OF",
        "ANALYSIS_OBSERVATION_VALUE_MISSING",
    }
    assert set(limitations) == set(output.verified_snapshot.limitations)
    assert len(limitations["SOURCE_CURRENCY_UNCONFIRMED"].related_claim_ids) == 3
    assert len(limitations["SOURCE_CURRENCY_UNCONFIRMED"].evidence_ids) == 4
    assert len(limitations["PARTIAL_PERIOD_DATA_AS_OF"].related_claim_ids) == 5
    assert len(limitations["PARTIAL_PERIOD_DATA_AS_OF"].evidence_ids) == 6
    assert limitations["ANALYSIS_OBSERVATION_VALUE_MISSING"].related_claim_ids == ()
    assert len(limitations["ANALYSIS_OBSERVATION_VALUE_MISSING"].evidence_ids) == 1
    assert all(item.related_data_view_ids for item in limitations.values())
    amount_columns = {
        column.column_id: column
        for column in output.verified_data_views[0].columns
        if column.column_id in _AMOUNT_METRICS
    }
    assert all(column.value_type == "decimal" for column in amount_columns.values())
    assert all(column.unit == "UNCONFIRMED" for column in amount_columns.values())
    cells = {cell.column_id: cell for cell in output.verified_data_views[0].rows[0].cells}
    assert cells["sales_actual_payable_total"].status == "missing"
    assert cells["sales_actual_payable_total"].value is None
    assert cells["sales_actual_payable_total"].evidence_ids == ()
    assert cells["sales_actual_payable_total"].reason_code == ("ANALYSIS_OBSERVATION_VALUE_MISSING")


def test_budget_terminal_output_is_not_ready_and_never_carries_delivery_data() -> None:
    analysis_input = _analysis_input(
        budget=AnalysisBudget(
            max_claims=5,
            max_comparison_cells=1,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        )
    )
    events: list[str] = []
    coordinator, verifier = _coordinator(events)

    output = coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)

    assert events == ["strategy", "verifier", "builder"]
    assert verifier.call_count == 1
    assert output.outcome == "not_ready"
    assert output.verified_snapshot is None
    assert output.verified_data_views == ()
    assert output.analysis_input_ref is None


def test_refused_builder_closes_without_fallback() -> None:
    analysis_input = _analysis_input()
    events: list[str] = []
    verifier = _RecordingVerifier(events)

    class RefusingBuilder:
        def build_v3(self, analysis_input, candidates, verification):
            events.append("builder")
            return AnalysisSnapshotBuildResultV3(
                build_result_id="analysis-snapshot-build-refused",
                verification_result_ref=verification.to_ref(),
                outcome="refused",
                reason_codes=("ANALYSIS_TEST_REFUSED",),
            )

    coordinator = GovernedSalesAnalysisCoordinator(
        strategy=_RecordingStrategy(events),
        verifier=verifier,
        snapshot_builder=RefusingBuilder(),
    )

    output = coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)

    assert events == ["strategy", "verifier", "builder"]
    assert output.outcome == "refused"
    assert output.verified_snapshot is None
    assert output.verified_data_views == ()
    assert output.reason_codes == ("ANALYSIS_TEST_REFUSED",)


def test_coordinator_rejects_a_builder_that_swaps_the_verified_snapshot() -> None:
    analysis_input = _analysis_input()
    other_input = _analysis_input(months=2)
    other_candidates = StructuralAnalysisStrategy().propose_v2(other_input)
    other_verification = ClaimVerifierV2().verify_v2(other_input, other_candidates)
    other_snapshot = (
        VerifiedSnapshotBuilderV2()
        .build_v3(
            other_input,
            other_candidates,
            other_verification,
        )
        .snapshot
    )
    assert other_snapshot is not None

    class SwappingBuilder:
        def build_v3(self, analysis_input, candidates, verification):
            return AnalysisSnapshotBuildResultV3(
                build_result_id="analysis-snapshot-build-swapped",
                verification_result_ref=verification.to_ref(),
                outcome="built",
                snapshot=other_snapshot,
                reason_codes=("ANALYSIS_TEST_SWAPPED",),
            )

    coordinator = GovernedSalesAnalysisCoordinator(
        strategy=StructuralAnalysisStrategy(),
        verifier=ClaimVerifierV2(),
        snapshot_builder=SwappingBuilder(),
    )

    with pytest.raises(ValueError, match="input ref"):
        coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)


def test_output_is_deterministic_and_rejects_invalid_production_time() -> None:
    analysis_input = _analysis_input()
    coordinator, _ = _coordinator()
    produced_at = analysis_input.handoff_at

    first = coordinator.analyze(analysis_input, produced_at=produced_at)
    second = coordinator.analyze(analysis_input, produced_at=produced_at)

    assert first.to_ref() == second.to_ref()
    with pytest.raises(ValueError, match="timezone-aware"):
        coordinator.analyze(analysis_input, produced_at=produced_at.replace(tzinfo=None))
    with pytest.raises(ValueError, match="predate"):
        coordinator.analyze(analysis_input, produced_at=produced_at - timedelta(microseconds=1))
    with pytest.raises(ValueError, match="active ScopeGrant"):
        coordinator.analyze(
            analysis_input,
            produced_at=analysis_input.scope_grant_ref.expires_at,
        )


def test_120_month_output_remains_fact_only_and_rectangular() -> None:
    analysis_input = _analysis_input(
        months=120,
        budget=AnalysisBudget(
            max_claims=720,
            max_comparison_cells=1,
            max_output_tokens=65_536,
            max_duration_ms=3_600_000,
        ),
    )
    coordinator, verifier = _coordinator()

    output = coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)

    assert verifier.call_count == 1
    view = output.verified_data_views[0]
    assert len(view.rows) == 120
    assert all(len(row.cells) == 7 for row in view.rows)
    assert output.verified_snapshot is not None
    assert len(output.verified_snapshot.verified_claims) == 720
    assert output.verified_snapshot.calculations == ()
    assert output.verified_snapshot.comparison_matrices == ()
