from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.application.delivery.report_snapshot_v4_export import ReportSnapshotV4ExportService
from app.application.delivery.report_snapshot_v4_projection import (
    ReportSnapshotV4RenderModelBuilder,
    _tables,
    build_report_presentation_v4,
)
from app.domain.agent_run.analysis_output import AnalysisLimitationV1
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot_v4 import (
    EffectiveReportSettingsV4,
    ReportSnapshotV4,
    ReportingPeriodV4,
    ReportingWindowV4,
)
from app.tests.test_governed_sales_delivery import _analysis_output, _catalog, _deliver

TZ = ZoneInfo("Asia/Shanghai")
CORE_METRICS = {
    "sales_order_count",
    "sales_amount_total",
    "sales_actual_payable_total",
}


class _Pdf:
    def __init__(self) -> None:
        self.html = b""

    def render(self, html: bytes, *, expected_text: list[str]) -> bytes:
        self.html = html
        assert expected_text == ["销售经营报告"]
        return b"%PDF-1.7\n"


def _v4():
    return _monthly_snapshot(
        _analysis_output(), datetime(2022, 6, 1, tzinfo=TZ), datetime(2022, 7, 1, tzinfo=TZ)
    )


def _monthly_snapshot(output, start, end):
    catalog = _catalog(output)
    result, _, _ = _deliver(output, catalog=catalog)
    assert result.plan is not None
    plan = result.plan
    assert output.verified_snapshot is not None
    assert output.data_as_of is not None
    metric_refs = tuple(
        item
        for item in output.verified_snapshot.analysis_input.directive.metric_refs
        if item.metric_id in CORE_METRICS
    )
    report = ReportSnapshotV4.freeze(
        report_snapshot_id=f"report:sales:{start:%Y-%m}",
        report_family="sales_standard_v1",
        report_profile_ref=VersionedArtifactRefV1(
            artifact_id="profile:sales-standard",
            artifact_schema_version="report-profile.v1",
            revision=1,
            artifact_hash="a" * 64,
        ),
        reporting_period=ReportingPeriodV4(
            granularity="month",
            period_mode="completed",
            period_label=f"{start.year}年{start.month}月",
            timezone="Asia/Shanghai",
            primary_window=ReportingWindowV4(
                start_at=start,
                end_at_exclusive=end,
            ),
        ),
        effective_settings=EffectiveReportSettingsV4(
            locale=plan.locale,
            timezone=plan.timezone,
            currency="CNY",
        ),
        quality="limited",
        presentation_snapshot=build_report_presentation_v4(
            reporting_period=ReportingPeriodV4(
                granularity="month",
                period_mode="completed",
                period_label=f"{start:%Y-%m}",
                timezone="Asia/Shanghai",
                primary_window=ReportingWindowV4(
                    start_at=start,
                    end_at_exclusive=end,
                ),
            ),
            metric_definition_versions=metric_refs,
            dimension_definition_versions=(
                output.verified_snapshot.analysis_input.directive.dimension_refs[0],
            ),
            analysis_outputs=(output,),
            citation_catalogs=(catalog,),
            delivery_plans=(plan,),
        ),
        creator_provenance=CreatorProvenanceV3(
            actor_ref=output.request_ref.actor_id,
            role_id="owner",
            role_version="role.v1",
            authorization_ref=output.scope_grant_ref,
            created_at=output.produced_at,
        ),
        request_ref=output.request_ref,
        runtime_ref=output.runtime_ref,
        analysis_output_refs=(output.to_ref(),),
        verified_analysis_snapshot_refs=(output.verified_snapshot_ref,),
        citation_catalog_refs=(catalog.to_ref(),),
        delivery_plan_refs=(plan.to_ref(),),
        metric_definition_versions=metric_refs,
        dimension_definition_versions=(
            output.verified_snapshot.analysis_input.directive.dimension_refs[0],
        ),
        data_profile_refs=output.runtime_ref.runtime_data_profile_refs,
        source_binding_versions=output.runtime_ref.source_binding_versions,
        limitations=output.limitations,
        data_as_of=output.data_as_of,
        frozen_at=output.produced_at,
    )
    return report, output, catalog, plan


def test_sales_attachment_fixture_matches_standard_report_and_reopened_xlsx():
    """Use the same synthetic orders as focused and investigation cases, as a mock monthly source."""
    import csv
    from decimal import Decimal
    from io import BytesIO

    from openpyxl import load_workbook

    from app.tests.test_attachment_sales_report import FIXTURE
    from app.tests.test_governed_monthly_sales_execution import _compiled, _row
    from app.tests.test_governed_sales_analysis import _coordinator
    from app.tests.test_governed_sales_evidence_pipeline import _batch, _payload, _provenance, _run

    start, end = datetime(2026, 7, 1, tzinfo=TZ), datetime(2026, 8, 1, tzinfo=TZ)
    with FIXTURE.open(encoding="utf-8", newline="") as source:
        july = [r for r in csv.DictReader(source) if r["sale_date"].startswith("2026-07")]
    assert [r["order_id"] for r in july] == ["S07", "S08", "S09"]
    monthly = _row(
        period_month=start.date(),
        sales_order_count=Decimal(len(july)),
        sales_amount_total=sum(Decimal(r["sales_amount_cny"]) for r in july),
        sales_actual_payable_total=sum(Decimal(r["actual_payable_cny"]) for r in july),
        locked_sales_order_count=None,
        locked_sales_amount_total=None,
        locked_sales_actual_payable_total=None,
    )
    compiled = _compiled(period_start=start.date(), period_end_exclusive=end.date())
    payload = _payload(compiled, _provenance(compiled), rows=(monthly,))
    analysis_input = _run(*_batch(compiled=compiled, payload=payload)).analysis_input
    analyzer, _ = _coordinator()
    output = analyzer.analyze(analysis_input, produced_at=analysis_input.handoff_at)
    report, _, _, _ = _monthly_snapshot(output, start, end)
    restored = ReportSnapshotV4.model_validate_json(report.model_dump_json())
    exported = ReportSnapshotV4ExportService(pdf_renderer=_Pdf()).render_frozen(restored)
    assert {
        k.metric_id: Decimal(k.raw_decimal_string) for k in restored.presentation_snapshot.kpis
    } == {
        "sales_order_count": Decimal(3),
        "sales_amount_total": Decimal(2100000),
        "sales_actual_payable_total": Decimal(2050000),
    }
    xlsx = next(a for a in exported.artifacts if a.format == "xlsx")
    assert xlsx.snapshot_content_hash == report.content_hash
    workbook = load_workbook(BytesIO(xlsx.content), data_only=True)
    headers = ("统计周期", "销售订单数", "销售总额", "实际应付金额")
    details = []
    for sheet in workbook:
        rows = iter(sheet.values)
        for row in rows:
            if row[:4] == headers:
                details.append(next(rows)[:4])
    assert details == [("2026-07-01 至 2026-07-31", 3, 2100000, 2050000)]


def test_v4_projection_uses_only_exact_verified_closure_and_all_three_kpis() -> None:
    report, output, catalog, plan = _v4()

    model = ReportSnapshotV4RenderModelBuilder().build(
        report,
        analysis_outputs=(output,),
        citation_catalogs=(catalog,),
        delivery_plans=(plan,),
    )
    restored = ReportSnapshotV4RenderModelBuilder().restore(report)

    assert [item.metric_id for item in model.kpis] == [
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    ]
    assert model.report.period_start.isoformat() == "2022-06-01"
    assert model.report.period_end.isoformat() == "2022-06-30"
    assert model.report.data_as_of == report.data_as_of
    assert model.report.snapshot_content_hash == report.content_hash
    assert model.lineage.release_id == report.runtime_ref.release_id
    assert model.executive_summary.limitations
    assert model.narratives
    assert all(item.citation_ids for item in model.narratives)
    assert report.presentation_snapshot.tables[0].title == "月度销售数据"
    assert report.presentation_snapshot.tables[0].columns[0] == "统计周期"
    assert report.presentation_snapshot.tables[0].rows[0][0] == "2022-06-01 至 2022-06-30"
    assert "sales_month" not in report.presentation_snapshot.tables[0].columns
    assert not report.presentation_snapshot.tables[0].title.startswith("analysis.")
    assert "100.1234567890123456789" in {
        cell for table in report.presentation_snapshot.tables for row in table.rows for cell in row
    }
    assert not any(
        isinstance(cell, float)
        for table in report.presentation_snapshot.tables
        for row in table.rows
        for cell in row
    )
    assert restored == model

    changed = report.model_dump(exclude={"schema_version", "content_hash"})
    changed["analysis_output_refs"] = (
        report.analysis_output_refs[0].model_copy(update={"artifact_hash": "f" * 64}),
    )
    wrong_closure = ReportSnapshotV4.freeze(**changed)
    with pytest.raises(ValueError, match="AnalysisOutput closure mismatch"):
        ReportSnapshotV4RenderModelBuilder().build(
            wrong_closure,
            analysis_outputs=(output,),
            citation_catalogs=(catalog,),
            delivery_plans=(plan,),
        )

    mismatched_values = report.model_dump(exclude={"schema_version", "content_hash"})
    mismatched_values["presentation_snapshot"] = report.presentation_snapshot.model_copy(
        update={
            "kpis": (
                report.presentation_snapshot.kpis[0].model_copy(update={"display_value": "999"}),
                *report.presentation_snapshot.kpis[1:],
            )
        }
    )
    mismatched_presentation = ReportSnapshotV4.freeze(**mismatched_values)
    with pytest.raises(ValueError, match="presentation closure mismatch"):
        ReportSnapshotV4RenderModelBuilder().build(
            mismatched_presentation,
            analysis_outputs=(output,),
            citation_catalogs=(catalog,),
            delivery_plans=(plan,),
        )

    extra_limitation = report.model_dump(exclude={"schema_version", "content_hash"})
    extra_limitation["limitations"] = (
        *report.limitations,
        AnalysisLimitationV1(
            limitation_id="limitation:delivery-invented",
            code="DELIVERY_INVENTED_INFO",
            message="Delivery must not add Analysis limitations",
            severity="info",
        ),
    )
    mismatched_limitations = ReportSnapshotV4.freeze(**extra_limitation)
    with pytest.raises(ValueError, match="Analysis limitation closure mismatch"):
        ReportSnapshotV4RenderModelBuilder().build(
            mismatched_limitations,
            analysis_outputs=(output,),
            citation_catalogs=(catalog,),
            delivery_plans=(plan,),
        )


def test_v4_table_uses_verified_periods_for_sorting_without_mutating_metric_rows() -> None:
    output = _analysis_output(months=2)
    view = output.verified_data_views[0]
    reversed_view = view.model_copy(update={"rows": tuple(reversed(view.rows))})
    reversed_output = output.model_copy(update={"verified_data_views": (reversed_view,)})
    expected_values = {
        row.cells[0].period_start: tuple(
            format(cells[column.column_id].value, "f")
            for column in view.columns
            if column.semantic_field_id in CORE_METRICS
            for cells in ({cell.column_id: cell for cell in row.cells},)
        )
        for row in view.rows
    }

    table = _tables((reversed_output,), CORE_METRICS | {"sales_month"})[0]

    assert [row[0] for row in table.rows] == [
        "2022-06-01 至 2022-06-30",
        "2022-07-01 至 2022-07-31",
    ]
    assert [tuple(row[1:]) for row in table.rows] == [
        expected_values[datetime(2022, 6, 1).date()],
        expected_values[datetime(2022, 7, 1).date()],
    ]
    assert output.verified_data_views[0] == view


@pytest.mark.parametrize(
    ("title_key", "expected_title"),
    (
        ("analysis.report.primary", "本期数据"),
        ("analysis.report.previous_period", "上期数据"),
        ("analysis.report.trend", "趋势数据"),
        ("analysis.report.year_over_year", "同比数据"),
    ),
)
def test_v4_table_maps_internal_standard_title_keys_to_chinese_labels(
    title_key: str,
    expected_title: str,
) -> None:
    output = _analysis_output()
    view = output.verified_data_views[0].model_copy(update={"title_key": title_key})

    table = _tables(
        (output.model_copy(update={"verified_data_views": (view,)}),),
        CORE_METRICS | {"sales_month"},
    )[0]

    assert table.title == expected_title
    assert "analysis." not in table.title


def test_v4_table_rejects_inconsistent_verified_cell_periods() -> None:
    output = _analysis_output()
    view = output.verified_data_views[0]
    row = view.rows[0]
    assert row.cells[0].period_end is not None
    mismatched_cell = row.cells[0].model_copy(
        update={"period_end": row.cells[0].period_end + timedelta(days=1)}
    )
    mismatched_row = row.model_copy(update={"cells": (mismatched_cell, *row.cells[1:])})
    mismatched_view = view.model_copy(update={"rows": (mismatched_row,)})
    mismatched_output = output.model_copy(update={"verified_data_views": (mismatched_view,)})

    with pytest.raises(ValueError, match="inconsistent periods"):
        _tables((mismatched_output,), CORE_METRICS | {"sales_month"})


def test_v4_frozen_export_reuses_the_same_validated_projection() -> None:
    report, output, catalog, plan = _v4()
    service = ReportSnapshotV4ExportService(pdf_renderer=_Pdf())

    closed = service.render_all(
        report,
        analysis_outputs=(output,),
        citation_catalogs=(catalog,),
        delivery_plans=(plan,),
    )
    restored = service.render_frozen(report)

    assert restored.render_model == closed.render_model
    assert [item.format for item in restored.artifacts] == ["html", "pdf", "xlsx", "csv"]
    assert all(item.snapshot_content_hash == report.content_hash for item in restored.artifacts)


def test_v4_export_projects_once_and_preserves_snapshot_and_render_hashes() -> None:
    report, output, catalog, plan = _v4()
    pdf = _Pdf()

    result = ReportSnapshotV4ExportService(pdf_renderer=pdf).render_all(
        report,
        analysis_outputs=(output,),
        citation_catalogs=(catalog,),
        delivery_plans=(plan,),
    )

    assert [item.format for item in result.artifacts] == ["html", "pdf", "xlsx", "csv"]
    assert result.canonical_html.content == pdf.html
    assert all(item.snapshot_content_hash == report.content_hash for item in result.artifacts)
    assert all(
        item.render_input_hash == result.render_model.render_input_hash for item in result.artifacts
    )
    assert "实际应付金额" in result.canonical_html.content.decode("utf-8")
