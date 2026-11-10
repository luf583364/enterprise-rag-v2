from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.application.analysis.governed_logistics_analysis import (
    GovernedAggregateAnalysisCoordinator,
    GovernedLogisticsAnalysisCoordinator,
)
from app.application.analysis.governed_sales_analysis import GovernedSalesAnalysisCoordinator
from app.application.delivery.governed_sales_delivery import GovernedStandardDeliveryCoordinator
from app.application.delivery.report_snapshot_v4_export import ReportSnapshotV4ExportService
from app.application.delivery.report_snapshot_v4_projection import build_report_presentation_v4
from app.domain.agent_run.analysis_output import merge_analysis_limitations
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot_v4 import (
    EffectiveReportSettingsV4,
    ReportSnapshotV4,
    ReportingPeriodV4,
    ReportingWindowV4,
)
from app.tests.test_governed_logistics_evidence_pipeline import _result
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_standard_logistics_report_plan_compiler import (
    _logistics_report_compilation,
)


def test_logistics_analysis_uses_the_shared_evidence_only_coordinator() -> None:
    assert GovernedLogisticsAnalysisCoordinator is GovernedAggregateAnalysisCoordinator
    assert GovernedAggregateAnalysisCoordinator is GovernedSalesAnalysisCoordinator


@pytest.mark.parametrize(
    ("granularity", "exact_date"),
    (
        ("day", date(2025, 1, 2)),
        ("week", date(2025, 1, 6)),
        ("month", date(2025, 1, 1)),
    ),
)
def test_logistics_analysis_keeps_trend_out_of_primary_totals(
    monkeypatch,
    granularity,
    exact_date,
) -> None:
    compilation, _ = _logistics_report_compilation(monkeypatch, granularity, exact_date)
    evidence = _result(compilation)
    coordinator, _ = _coordinator()

    for metric_result in evidence.metric_results:
        analysis_input = metric_result.analysis_input
        output = coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)
        snapshot = output.verified_snapshot
        assert snapshot is not None
        trend_ids = {
            item.evidence_id
            for item in analysis_input.evidence.items
            if item.candidate.content.observation.report_window.window_role == "trend"
        }
        assert {item.unit for item in snapshot.calculations} <= {"count", "tonne"}
        assert all(
            not trend_ids.intersection(calculation.input_evidence_ids)
            for calculation in snapshot.calculations
        )


def test_logistics_v4_presentation_and_all_exports_keep_count_and_tonne(
    monkeypatch,
) -> None:
    compilation, report_plan = _logistics_report_compilation(
        monkeypatch,
        "month",
        date(2025, 1, 1),
    )
    evidence = _result(compilation)
    analysis, _ = _coordinator()
    outputs = tuple(
        analysis.analyze(item.analysis_input, produced_at=item.analysis_input.handoff_at)
        for item in evidence.metric_results
    )
    frozen_at = max(item.produced_at for item in outputs)
    delivery = GovernedStandardDeliveryCoordinator()
    delivered = tuple(
        delivery.deliver(
            output,
            delivery_request=DeliveryRequestV1(
                delivery_request_id=f"delivery-request:logistics:{index}",
                request_ref=output.request_ref,
                surface="report_preview",
                format="view_model",
                detail_level="standard",
                locale="zh-CN",
                timezone="Asia/Shanghai",
                requested_at=frozen_at,
            ),
            citation_catalog=item.citation_catalog,
            analysis_directive=item.analysis_input.directive,
            frozen_at=frozen_at,
        )
        for index, (output, item) in enumerate(
            zip(outputs, evidence.metric_results, strict=True),
            start=1,
        )
    )
    assert all(item[0].plan is not None for item in delivered)
    plans = tuple(item[0].plan for item in delivered)
    catalogs = tuple(item.citation_catalog for item in evidence.metric_results)
    metric_refs = tuple(
        item.analysis_input.directive.metric_refs[0] for item in evidence.metric_results
    )
    dimension_refs = tuple(
        dict.fromkeys(
            ref
            for item in evidence.metric_results
            for ref in item.analysis_input.directive.dimension_refs
        )
    )
    tz = ZoneInfo("Asia/Shanghai")
    reporting_period = ReportingPeriodV4(
        granularity="month",
        period_mode="exact",
        period_label="2025-01",
        timezone="Asia/Shanghai",
        primary_window=ReportingWindowV4(
            start_at=datetime(2025, 1, 1, tzinfo=tz),
            end_at_exclusive=datetime(2025, 2, 1, tzinfo=tz),
        ),
    )
    presentation = build_report_presentation_v4(
        reporting_period=reporting_period,
        metric_definition_versions=metric_refs,
        dimension_definition_versions=dimension_refs,
        analysis_outputs=outputs,
        citation_catalogs=catalogs,
        delivery_plans=plans,
    )
    first = outputs[0]
    assert first.verified_snapshot is not None
    snapshot = ReportSnapshotV4.freeze(
        report_snapshot_id="report-snapshot:standard-logistics:test",
        report_family="logistics_standard_v1",
        report_profile_ref=report_plan.request.report_profile_ref,
        reporting_period=reporting_period,
        effective_settings=EffectiveReportSettingsV4(
            locale="zh-CN",
            timezone="Asia/Shanghai",
            currency="CNY",
        ),
        quality=(
            "limited"
            if any(item.outcome == "deliverable_with_limitations" for item in outputs)
            else "complete"
        ),
        presentation_snapshot=presentation,
        creator_provenance=CreatorProvenanceV3(
            actor_ref=first.request_ref.actor_id,
            role_id="analyst",
            role_version="role.v1",
            authorization_ref=first.scope_grant_ref,
            created_at=frozen_at,
        ),
        request_ref=first.request_ref,
        runtime_ref=first.runtime_ref,
        analysis_output_refs=tuple(item.to_ref() for item in outputs),
        verified_analysis_snapshot_refs=tuple(item.verified_snapshot_ref for item in outputs),
        citation_catalog_refs=tuple(item.to_ref() for item in catalogs),
        delivery_plan_refs=tuple(item.to_ref() for item in plans),
        metric_definition_versions=metric_refs,
        dimension_definition_versions=dimension_refs,
        data_profile_refs=first.runtime_ref.runtime_data_profile_refs,
        source_binding_versions=first.runtime_ref.source_binding_versions,
        limitations=merge_analysis_limitations(
            item for output in outputs for item in output.limitations
        ),
        data_as_of=min(item.data_as_of for item in outputs if item.data_as_of is not None),
        frozen_at=frozen_at,
    )
    exported = ReportSnapshotV4ExportService(pdf_renderer=_Pdf()).render_all(
        snapshot,
        analysis_outputs=outputs,
        citation_catalogs=catalogs,
        delivery_plans=plans,
    )

    assert {item.metric_id for item in exported.render_model.kpis} == {
        "shipment_count",
        "delivery_quantity_total",
    }
    assert {item.unit for item in exported.render_model.kpis} == {"count", "tonne"}
    assert all("sales_" not in item.metric_id for item in exported.render_model.kpis)
    assert {item.format for item in exported.artifacts} == {"html", "pdf", "xlsx", "csv"}


class _Pdf:
    def render(self, _html: bytes, *, expected_text: list[str]) -> bytes:
        assert expected_text
        return b"%PDF-1.7\n"
