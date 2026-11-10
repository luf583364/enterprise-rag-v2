from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from app.application.delivery.report_render_model_builder import REPORT_RENDERER_VERSION
from app.application.delivery.report_snapshot_v4_projection import (
    ReportSnapshotV4RenderModelBuilder,
)
from app.domain.agent_run.analysis_output import AnalysisLimitationV1
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.domain.reporting.template_models import ReportRenderTemplateRegistry
from app.infrastructure.reporting.business_csv_renderer import render_business_csv
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.xlsx_renderer import XlsxReportRenderer
from app.tests.test_report_snapshot_v4_projection import _v4


POLICY_LIMITATION_TEXT = "当前快照未提供筛选或脱敏的数据条数；这些数量未知，不能按零处理。"
CURRENCY_LIMITATION_TEXT = "销售金额币种尚未确认，报告保留源金额口径。"


def _refreeze(report: ReportSnapshotV4, **updates: object) -> ReportSnapshotV4:
    values = report.model_dump(exclude={"schema_version", "content_hash"})
    values.update(updates)
    return ReportSnapshotV4.freeze(**values)


def _standard_report_with_policy_limitation() -> ReportSnapshotV4:
    report, _, _, _ = _v4()
    limitation = AnalysisLimitationV1(
        limitation_id="limitation:policy-filter-counts-unavailable",
        code="POLICY_FILTER_COUNTS_UNAVAILABLE",
        message="POLICY_FILTER_COUNTS_UNAVAILABLE",
        severity="warning",
    )
    currency = AnalysisLimitationV1(
        limitation_id="limitation:source-currency-unconfirmed",
        code="SOURCE_CURRENCY_UNCONFIRMED",
        message="SOURCE_CURRENCY_UNCONFIRMED",
        severity="warning",
    )
    return _refreeze(report, limitations=(limitation, currency), quality="limited")


def _surface_texts(model, *, include_technical_lineage: bool | None) -> tuple[str, str, str]:
    html_renderer = HtmlReportRenderer()
    xlsx_renderer = XlsxReportRenderer()
    if include_technical_lineage is None:
        html = html_renderer.render_export(model, max_detail_rows=100_000).decode("utf-8")
        csv_text = render_business_csv(model).decode("utf-8-sig")
        xlsx = xlsx_renderer.render(model)
    else:
        html = html_renderer.render_export(
            model,
            max_detail_rows=100_000,
            include_technical_lineage=include_technical_lineage,
        ).decode("utf-8")
        csv_text = render_business_csv(
            model,
            include_technical_lineage=include_technical_lineage,
        ).decode("utf-8-sig")
        xlsx = xlsx_renderer.render(
            model,
            include_technical_lineage=include_technical_lineage,
        )
    workbook = load_workbook(io.BytesIO(xlsx), data_only=False)
    xlsx_text = "\n".join(
        str(cell.value)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    )
    return html, csv_text, xlsx_text


@pytest.mark.parametrize("include_technical_lineage", (None, False))
def test_standard_business_surfaces_hide_claim_prose_and_show_frozen_kpi_summary(
    include_technical_lineage: bool | None,
) -> None:
    report = _standard_report_with_policy_limitation()
    frozen_narratives = report.presentation_snapshot.narratives

    model = ReportSnapshotV4RenderModelBuilder().restore(report)

    expected_summary = (
        "；".join(
            f"{item.label}：{item.display_value}{(' ' + item.unit) if item.unit else ''}"
            for item in report.presentation_snapshot.kpis
        )
        + "。"
    )
    assert model.renderer_version == "report-renderer-2.4.1" == REPORT_RENDERER_VERSION
    assert model.executive_summary.narrative == expected_summary
    assert model.executive_summary.limitations == [POLICY_LIMITATION_TEXT, CURRENCY_LIMITATION_TEXT]
    assert tuple(model.narratives) == frozen_narratives
    assert tuple(item.claim_text_hash for item in model.narratives) == tuple(
        item.claim_text_hash for item in frozen_narratives
    )
    assert report.limitations[0].message == "POLICY_FILTER_COUNTS_UNAVAILABLE"
    assert report.limitations[1].message == "SOURCE_CURRENCY_UNCONFIRMED"

    for surface in _surface_texts(
        model,
        include_technical_lineage=include_technical_lineage,
    ):
        assert expected_summary in surface
        assert POLICY_LIMITATION_TEXT in surface
        assert CURRENCY_LIMITATION_TEXT in surface
        assert "POLICY_FILTER_COUNTS_UNAVAILABLE" not in surface
        assert "SOURCE_CURRENCY_UNCONFIRMED" not in surface
        assert all(narrative.body not in surface for narrative in frozen_narratives)


@pytest.mark.parametrize("include_technical_lineage", (None, False))
def test_ad_hoc_business_surfaces_keep_exact_verified_claim_prose(
    include_technical_lineage: bool | None,
) -> None:
    standard, _, _, _ = _v4()
    report = _refreeze(standard, report_family="ad_hoc")
    frozen_narratives = report.presentation_snapshot.narratives

    model = ReportSnapshotV4RenderModelBuilder().restore(report)

    expected_summary = "\n\n".join(item.body for item in frozen_narratives)
    assert model.executive_summary.narrative == expected_summary
    assert tuple(model.business_narratives()) == frozen_narratives
    assert tuple(model.narratives) == frozen_narratives
    for surface in _surface_texts(
        model,
        include_technical_lineage=include_technical_lineage,
    ):
        assert expected_summary in surface
        assert all(narrative.body in surface for narrative in frozen_narratives)


def test_standard_report_presentation_versions_are_explicit() -> None:
    registry = ReportRenderTemplateRegistry()

    assert registry.for_report_type("sales_standard_v1").template_version == "2.7.0"
    assert registry.for_report_type("logistics_standard_v1").template_version == "1.1.0"
