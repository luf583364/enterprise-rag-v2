import pytest

from app.domain.reporting.template_registry import ReportTemplateRegistry


def test_one_template_drives_all_six_periods():
    registry = ReportTemplateRegistry()

    templates = [
        registry.get("sales_summary", period)
        for period in ("day", "week", "month", "quarter", "half_year", "year")
    ]

    assert {template.template_id for template in templates} == {"sales_summary"}
    assert {template.template_version for template in templates} == {"1.0"}
    assert all(len(template.plans) == 3 for template in templates)


def test_period_differences_are_declarative_granularity_data():
    template = ReportTemplateRegistry().get("sales_summary", "year")

    assert template.chart_granularity["week"] == "day"
    assert template.chart_granularity["year"] == "month"
    assert [plan.section_id for plan in template.plans] == [
        "summary",
        "trend",
        "region_distribution",
    ]


def test_unknown_template_is_rejected():
    with pytest.raises(KeyError, match="unknown report template"):
        ReportTemplateRegistry().get("missing", "month")
