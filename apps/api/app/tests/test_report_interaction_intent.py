import pytest

from app.domain.query_routing.lf_metric_intent import (
    classify_lf_report_intent,
    report_response_mode,
    requests_lf_fixed_sales_monthly_report,
    select_lf_metric_intent,
)


@pytest.mark.parametrize(
    "query",
    [
        "不要生成销售月报，直接告诉我销售额",
        "不用报表，分析销售变化就可以",
        "介绍《销售报告.docx》写了什么",
        "总结销售报告.pdf的内容",
        "文件末尾是20200820的《有色市场调研》，首页的报告日期是几号？",
        "对照行业周报《供应概况》和《需求概况》，两期库存差多少？",
        "2022年电池市场报告中，两类材料的份额怎样变化？",
        "请查销售月报里的销售总额。",
        "请提交销售月报中的结论。",
        "根据上月的销售周报，说明利润变化。",
        "运营月报里写的报告时间是哪天？",
        "请不要生成报告，只提取周报的发布日期。",
        "根据周报中的数字生成趋势图。",
        "从上次的季报里，能否确认报告期？",
        "提取月报内的订单数量并导出表格。",
        "请在销售月报中查出销售额。",
        "下面是产品周报，请总结正文。",
        "2024年报告中回收率是多少？",
        "本月报告中写了什么？",
        "上周报表里的订单数是多少？",
        "请比较两个版本报告的结论。",
        "最近一个月销售怎么样",
        "正在赶年度报告，请帮忙把这句话改得更简洁。",
        "请润色下面这段文字，用于部门简报。",
        "把这段话翻译成英文，放进销售月报。",
        "下周提交经营季报，麻烦精简这段说明。",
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
        "请在销售报告中列出本期明细。",
        "制作销售月报《上月经营情况》。",
        "依据行业周报中的数字，生成一份销售月报。",
        "先翻译这句话，再生成销售周报。",
        "请制作销售日报，同时润色这段文字。",
        "精简这段话，另外请在销售报告中列出本期明细。",
        "下周要交销售月报，请汇总上月业绩。",
        "请提交销售周报，再改写这段介绍。",
        "要交销售日报，更新这段时间的订单数并修改图表。",
        "请润色这句话，另外准备给管理层的销售经营分析。",
    ],
)
def test_explicit_artifact_or_meeting_purpose_requests_report(query):
    assert classify_lf_report_intent(query).requested


def test_editing_text_does_not_waive_explicit_report_scope_checks():
    signal = classify_lf_report_intent("润色这句话，并生成客户销售月报。")
    assert signal.requested and signal.reason_code == "REPORT_FAMILY_NOT_SUPPORTED"


def test_report_only_uses_existing_mode_and_preserves_explicit_choice():
    assert report_response_mode("只要销售报表") == "report_only"
    assert report_response_mode("销售月报，不需要文字说明") == "report_only"
    assert report_response_mode("分析销售额并生成报表") == "analysis_and_report"
    assert classify_lf_report_intent("不要周报，要销售月报").granularity == "month"


@pytest.mark.parametrize(
    "query",
    [
        "请把销售周报中的数字生成销售月报。",
        "无需制作销售日报但请生成销售月报。",
        "根据销售日报生成一份销售月报。",
        "请生成销售月报，备注里不要重复引用销售周报。",
        "根据销售额给我一份销售月报。",
        "请生成销售月报，不要销售周报。",
        "根据工作量编写销售月报。",
    ],
)
def test_only_requested_output_sets_report_period(query):
    signal = classify_lf_report_intent(query)
    assert signal.requested and signal.granularity == "month" and signal.reason_code is None
    assert requests_lf_fixed_sales_monthly_report(query)


@pytest.mark.parametrize(
    "query",
    [
        "请查销售月报里的销售总额。",
        "请按《渠道周报》查询销售额。",
        "请提取销售周报中的订单数量。",
        "下周要交销售月报，请润色这句：销售总额还有待复核。",
    ],
)
def test_reading_a_report_does_not_activate_the_earlier_business_metric_shortcut(query):
    assert select_lf_metric_intent(query) is None


@pytest.mark.parametrize(
    "query",
    [
        "不要出销售月报，只查2023年销售总额。",
        "不要引用销售周报，只查2024年销售额。",
    ],
)
def test_declining_a_report_preserves_an_independent_metric_lookup(query):
    assert not classify_lf_report_intent(query).requested
    assert select_lf_metric_intent(query).metric_id == "sales_amount_total"


@pytest.mark.parametrize(
    "query",
    [
        "用销售月报里的数据生成销售周报。",
        "不要销售月报，要销售周报。",
    ],
)
def test_input_or_declined_monthly_report_cannot_select_fixed_monthly_output(query):
    assert classify_lf_report_intent(query).granularity == "week"
    assert not requests_lf_fixed_sales_monthly_report(query)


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
