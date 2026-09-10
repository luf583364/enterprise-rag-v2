from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.domain.agent_run.analysis_output import AnalysisLimitationV1
from app.domain.agent_run.execution_result import RequestRef, ScopeGrantRef
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import DimensionRefV2, MetricRefV2
from app.domain.reporting.report_period_policy import resolve_report_period
from app.domain.reporting.snapshot import ReportNarrativeSnapshotV1
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot_v4 import (
    REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
    EffectiveReportSettingsV4,
    ReportPresentationKpiV4,
    ReportPresentationSnapshotV4,
    ReportSnapshotV4,
    ReportingComparisonWindowV4,
    ReportingPeriodV4,
    ReportingWindowV4,
)

TZ = ZoneInfo("Asia/Shanghai")


def _ref(artifact_id: str, schema: str, digit: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=digit * 64,
    )


def _values(*, granularity: str = "month", period_mode: str = "current_to_date") -> dict:
    start = datetime(2026, 9, 1, tzinfo=TZ)
    end = datetime(2026, 9, 8, 12, tzinfo=TZ)
    profile = _ref("profile-sales-standard", "report-profile.v1", "1")
    data_profile = _ref("data-profile", "single-source-data-profile.v1", "2")
    runtime = RuntimeLineageRefV1.build(
        release_id="release-2026-09-08",
        runtime_data_profile_refs=(data_profile,),
        capability_registry_version="capabilities.v1",
        source_binding_versions=("sales-binding.v1",),
        policy_snapshot_version="policy.v1",
    )
    grant = ScopeGrantRef(
        grant_id="grant-1",
        grant_version="grant.v1",
        grant_hash="3" * 64,
        scope_outcome="full",
        issued_at=datetime(2026, 9, 8, 9, tzinfo=TZ),
        expires_at=datetime(2026, 9, 8, 18, tzinfo=TZ),
    )
    creator = CreatorProvenanceV3(
        actor_ref="actor-1",
        role_id="analyst",
        role_version="role.v1",
        authorization_ref=grant,
        created_at=datetime(2026, 9, 8, 13, tzinfo=TZ),
    )
    comparisons = ()
    if period_mode == "current_to_date":
        policy = resolve_report_period(
            granularity=granularity,
            period_mode="current_to_date",
            as_of=end,
            timezone="Asia/Shanghai",
        )
        start = policy.primary_window.start_at
        comparisons = (
            ReportingComparisonWindowV4(
                comparison_id="previous-period",
                comparison_kind="previous_period",
                window=ReportingWindowV4(**policy.comparison_window.model_dump()),
            ),
        )
    return {
        "report_snapshot_id": "report-sales-2026-09",
        "report_family": "sales_standard_v1",
        "report_profile_ref": profile,
        "reporting_period": ReportingPeriodV4(
            granularity=granularity,
            period_mode=period_mode,
            period_label="2026-09-01 to 2026-09-08 12:00",
            timezone="Asia/Shanghai",
            primary_window=ReportingWindowV4(start_at=start, end_at_exclusive=end),
            comparison_windows=comparisons,
        ),
        "effective_settings": EffectiveReportSettingsV4(
            locale="zh-CN",
            timezone="Asia/Shanghai",
            currency="CNY",
        ),
        "quality": "complete",
        "presentation_snapshot": ReportPresentationSnapshotV4(
            narratives=(
                ReportNarrativeSnapshotV1(
                    narrative_id="narrative-1",
                    placement="executive",
                    title="Verified conclusion",
                    body="Sales amount is verified from governed evidence.",
                    claim_text_hash="9" * 64,
                    claim_ids=("claim-1",),
                    citation_ids=("citation-1",),
                    evidence_ids=("evidence-1",),
                ),
            ),
            kpis=(
                ReportPresentationKpiV4(
                    metric_id="sales_amount_total",
                    label="Sales amount",
                    raw_decimal_string="120.50",
                    display_value="120.50",
                    unit="CNY",
                ),
            ),
            citation_ids=("citation-1",),
        ),
        "creator_provenance": creator,
        "request_ref": RequestRef(
            request_id="request-1",
            trace_id="request-1",
            agent_run_id="run-1",
            actor_id="actor-1",
            workspace="business",
            query_envelope_hash="4" * 64,
            context_packet_id="context-1",
            context_packet_revision=1,
        ),
        "runtime_ref": runtime,
        "analysis_output_refs": (_ref("analysis-1", "analysis-output-envelope.v2", "5"),),
        "verified_analysis_snapshot_refs": (
            _ref("verified-1", "verified-analysis-snapshot.v3", "6"),
        ),
        "citation_catalog_refs": (_ref("citations-1", "evidence-citation-catalog.v2", "7"),),
        "delivery_plan_refs": (_ref("delivery-1", "delivery-plan.v2", "8"),),
        "metric_definition_versions": (
            MetricRefV2(metric_id="sales_amount_total", definition_version="v1"),
        ),
        "dimension_definition_versions": (
            DimensionRefV2(dimension_id="sales_day", definition_version="v1"),
        ),
        "data_profile_refs": (data_profile,),
        "source_binding_versions": runtime.source_binding_versions,
        "data_as_of": end,
        "frozen_at": creator.created_at,
    }


@pytest.mark.parametrize("granularity", ["day", "week", "month"])
@pytest.mark.parametrize("period_mode", ["completed", "current_to_date", "exact"])
def test_v4_supports_governed_period_variants(granularity: str, period_mode: str) -> None:
    report = ReportSnapshotV4.freeze(**_values(granularity=granularity, period_mode=period_mode))
    restored = ReportSnapshotV4.model_validate_json(report.model_dump_json())

    assert restored == report
    assert report.schema_version == REPORT_SNAPSHOT_V4_SCHEMA_VERSION
    assert report.to_ref().artifact_hash == report.content_hash
    assert report.report_profile_ref.artifact_hash == "1" * 64


def test_v4_presentation_rejects_lossy_float_cells() -> None:
    values = _values()
    presentation = values["presentation_snapshot"]
    values["presentation_snapshot"] = {
        **presentation.model_dump(),
        "tables": (
            {
                "table_id": "table-1",
                "title": "Verified table",
                "columns": ("amount",),
                "rows": ((120.50,),),
                "total_rows": 1,
            },
        ),
    }

    with pytest.raises(ValidationError):
        ReportSnapshotV4.freeze(**values)


def test_v4_rejects_overlapping_or_unequal_current_to_date_comparisons() -> None:
    values = _values()
    period = values["reporting_period"]
    overlap = period.model_copy(
        update={
            "comparison_windows": (
                ReportingComparisonWindowV4(
                    comparison_id="overlap",
                    comparison_kind="previous_period",
                    window=ReportingWindowV4(
                        start_at=datetime(2026, 9, 7, tzinfo=TZ),
                        end_at_exclusive=datetime(2026, 9, 8, 13, tzinfo=TZ),
                    ),
                ),
            )
        }
    )
    with pytest.raises(ValidationError, match="cannot overlap primary"):
        ReportingPeriodV4.model_validate(overlap.model_dump())

    unequal = period.model_copy(
        update={
            "comparison_windows": (
                ReportingComparisonWindowV4(
                    comparison_id="short",
                    comparison_kind="previous_period",
                    window=ReportingWindowV4(
                        start_at=datetime(2026, 8, 1, tzinfo=TZ),
                        end_at_exclusive=datetime(2026, 8, 2, tzinfo=TZ),
                    ),
                ),
            )
        }
    )
    with pytest.raises(ValidationError, match="equal elapsed windows"):
        ReportingPeriodV4.model_validate(unequal.model_dump())

    adjacent = period.model_copy(
        update={
            "comparison_windows": (
                ReportingComparisonWindowV4(
                    comparison_id="adjacent",
                    comparison_kind="previous_period",
                    window=ReportingWindowV4(
                        start_at=datetime(2026, 8, 24, 12, tzinfo=TZ),
                        end_at_exclusive=datetime(2026, 9, 1, tzinfo=TZ),
                    ),
                ),
            )
        }
    )
    with pytest.raises(ValidationError, match="prior natural period"):
        ReportingPeriodV4.model_validate(adjacent.model_dump())


def test_v4_quality_supersession_hash_and_public_projection_fail_closed() -> None:
    values = _values()
    values["quality"] = "limited"
    with pytest.raises(ValidationError, match="limited quality requires limitations"):
        ReportSnapshotV4.freeze(**values)

    values["limitations"] = (
        AnalysisLimitationV1(
            limitation_id="limitation-1",
            code="SOURCE_PARTIAL",
            message="One optional comparison source was unavailable.",
            severity="warning",
        ),
    )
    first = ReportSnapshotV4.freeze(**values)
    second = ReportSnapshotV4.freeze(**{**values, "revision": 2, "supersedes": first.to_ref()})
    assert second.supersedes == first.to_ref()

    tampered = second.model_dump(mode="json")
    tampered["report_family"] = "logistics_standard_v1"
    with pytest.raises(ValidationError, match="content hash mismatch"):
        ReportSnapshotV4.model_validate(tampered)

    summary = second.to_summary().model_dump(mode="json")
    assert summary["schema_version"] == "report-snapshot-summary.v4"
    assert summary["limitation_codes"] == ["SOURCE_PARTIAL"]
    assert "request_ref" not in summary
    assert "content_hash" not in summary
    assert "creator_provenance" not in summary


def test_v4_rejects_overlapping_comparison_windows_and_keeps_complete_info() -> None:
    values = _values(period_mode="exact")
    first = ReportingComparisonWindowV4(
        comparison_id="previous",
        comparison_kind="previous_period",
        window=ReportingWindowV4(
            start_at=datetime(2026, 8, 1, tzinfo=TZ),
            end_at_exclusive=datetime(2026, 8, 8, tzinfo=TZ),
        ),
    )
    second = ReportingComparisonWindowV4(
        comparison_id="year-over-year",
        comparison_kind="year_over_year",
        window=ReportingWindowV4(
            start_at=datetime(2026, 8, 7, tzinfo=TZ),
            end_at_exclusive=datetime(2026, 8, 14, tzinfo=TZ),
        ),
    )
    period = values["reporting_period"].model_copy(update={"comparison_windows": (first, second)})
    with pytest.raises(ValidationError, match="comparison windows cannot overlap"):
        ReportingPeriodV4.model_validate(period.model_dump())

    values["limitations"] = (
        AnalysisLimitationV1(
            limitation_id="info-1",
            code="ROUNDING_APPLIED",
            message="Displayed totals use the effective currency precision.",
            severity="info",
        ),
    )
    assert ReportSnapshotV4.freeze(**values).quality == "complete"


def test_v4_rejects_wrong_layer_artifact_schema() -> None:
    values = _values()
    values["citation_catalog_refs"] = (_ref("citations-1", "verified-analysis-snapshot.v3", "7"),)
    with pytest.raises(ValidationError, match="Citation refs require evidence-citation-catalog.v2"):
        ReportSnapshotV4.freeze(**values)

    values = _values()
    values["report_profile_ref"] = _ref("profile-sales-standard", "document.v1", "1")
    with pytest.raises(ValidationError, match="profile ref requires report-profile.v1"):
        ReportSnapshotV4.freeze(**values)


def test_v4_rejects_comparison_window_outside_effective_timezone() -> None:
    values = _values()
    period = values["reporting_period"]
    comparison = ReportingComparisonWindowV4(
        comparison_id="wrong-timezone",
        comparison_kind="previous_period",
        window=ReportingWindowV4(
            start_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
            end_at_exclusive=datetime(2026, 8, 8, 12, tzinfo=timezone.utc),
        ),
    )
    with pytest.raises(ValidationError, match="window timezone mismatch"):
        ReportingPeriodV4.model_validate(
            period.model_copy(update={"comparison_windows": (comparison,)}).model_dump()
        )
