import pytest

from app.domain.query_routing.lf_metric_intent import (
    classify_lf_report_intent,
    report_response_mode,
    requests_lf_fixed_sales_monthly_report,
)


@pytest.mark.parametrize(
    "query",
    [
        "不要生成销售月报，直接告诉我销售额",
        "不用报表，分析销售变化就可以",
        "介绍《销售报告.docx》写了什么",
        "总结销售报告.pdf的内容",
        "最近一个月销售怎么样",
    ],
)
def test_inline_or_source_title_does_not_request_a_report(query):
    assert not classify_lf_report_intent(query).requested
    assert not requests_lf_fixed_sales_monthly_report(query)


@pytest.mark.parametrize(
    "query",
    [
        "最近一个月销售分析，整理给经营会汇报",
        "准备给管理层的销售经营分析",
        "销售周报",
        "不要周报，要销售月报",
        "请帮我生成销售报告.pdf",
    ],
)
def test_explicit_artifact_or_meeting_purpose_requests_report(query):
    assert classify_lf_report_intent(query).requested


def test_report_only_uses_existing_mode_and_preserves_explicit_choice():
    assert report_response_mode("只要销售报表") == "report_only"
    assert report_response_mode("销售月报，不需要文字说明") == "report_only"
    assert report_response_mode("分析销售额并生成报表") == "analysis_and_report"
    assert classify_lf_report_intent("不要周报，要销售月报").granularity == "month"


def test_online_report_starts_with_verified_content_and_formal_export_keeps_cover():
    from app.application.reporting.report_render_service import ReportRenderService
    from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
    from app.tests._report_export_fixtures import sample_snapshot

    model = ReportRenderService().build(sample_snapshot())
    renderer = HtmlReportRenderer()
    online = renderer.render(model).decode()
    formal = renderer.render_export(model, max_detail_rows=1000).decode()
    assert 'class="report-page cover-page"' not in online
    assert 'class="report-page cover-page"' in formal
    assert online.index('class="kpi-hierarchy"') < online.index(
        'class="report-page performance-page"'
    )
    assert model.executive_summary.narrative in online
    assert "#5a6f8d" in online
    assert "#174b3d" not in online


def test_period_totals_do_not_create_repetitive_distribution_pages():
    from app.application.reporting.report_render_service import ReportRenderService
    from app.domain.reporting.render_model import REPORT_PERIOD_TABLE_TITLES, RenderTable
    from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
    from app.tests._report_export_fixtures import sample_snapshot

    model = ReportRenderService().build(sample_snapshot())
    totals = [
        RenderTable(
            table_id=role,
            title=title,
            columns=["统计周期", "销售总额"],
            rows=[["2025-06", "42.00"]],
            total_rows=1,
        )
        for role, title in REPORT_PERIOD_TABLE_TITLES.items()
    ]
    model = model.model_copy(update={"tables": totals, "charts": []})
    html = HtmlReportRenderer().render(model).decode()
    assert "结构与分布" not in html
    assert model.tables == totals
    assert model.kpis[0].display_value in html
