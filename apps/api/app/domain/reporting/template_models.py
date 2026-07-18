"""Server-selected report rendering template definitions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ReportTemplateDefinition(BaseModel):
    template_id: str
    template_version: str
    supported_report_types: tuple[str, ...]
    page_size: str
    orientation: Literal["portrait", "landscape"]
    max_kpis: int
    max_primary_charts: int
    section_order: tuple[str, ...]


SALES_ANALYSIS_V1 = ReportTemplateDefinition(
    template_id="sales_analysis_v1",
    # A visual-template change is part of the immutable render input.  Bump
    # this version so existing artifacts are never silently reused after the
    # six-page formal layout changes.
    template_version="2.1.0",
    supported_report_types=("sales_summary", "analysis_result"),
    page_size="A4",
    orientation="portrait",
    max_kpis=6,
    max_primary_charts=6,
    section_order=(
        "executive_summary",
        "kpis",
        "sales_momentum",
        "dimension_analysis",
        "anomaly_observations",
        "management_follow_up",
        "detail_appendix",
        "scope_and_methodology",
        "lineage",
    ),
)


class ReportRenderTemplateRegistry:
    """Read-only registry; callers cannot provide template files or paths."""

    def __init__(
        self,
        templates: tuple[ReportTemplateDefinition, ...] = (SALES_ANALYSIS_V1,),
    ) -> None:
        self._templates = tuple(templates)

    def for_report_type(self, report_type: str) -> ReportTemplateDefinition:
        for template in self._templates:
            if report_type in template.supported_report_types:
                return template
        raise KeyError(f"no render template for report type: {report_type}")

    def list(self) -> list[ReportTemplateDefinition]:
        return list(self._templates)
