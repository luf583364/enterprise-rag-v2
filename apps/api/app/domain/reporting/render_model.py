"""Pure report rendering and safe preview contracts."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.reporting.chart_spec import NormalizedChartSpec
from app.domain.reporting.snapshot import ReportNarrativeSnapshotV1

REPORT_LIMITATION_MESSAGES = {
    "SOURCE_CURRENCY_UNCONFIRMED": "销售金额币种尚未确认，报告保留源金额口径。",
    "PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE": "基期为零时不展示变化率。",
    "INVALID_DATE_SENTINEL": "无效日期哨兵值已排除在月份聚合之外。",
    "ORDER_HEADER_CONFLICT": "存在订单头冲突，受影响订单已排除。",
    "SHIPMENT_CONFLICT": "存在运单核心字段冲突，受影响运单已排除。",
    "POLICY_FILTER_COUNTS_UNAVAILABLE": "当前快照未提供筛选或脱敏的数据条数；这些数量未知，不能按零处理。",
    "REPORT_SECTION_PREVIOUS_PERIOD_OMITTED_MISSING_EVIDENCE": "比较期数据不可用，保留本期结果，不计算增长。",
    "REPORT_SECTION_YEAR_OVER_YEAR_OMITTED_MISSING_EVIDENCE": "同期数据不可用，本次不计算同比。",
    "REPORT_SECTION_TREND_OMITTED_MISSING_EVIDENCE": "趋势数据不完整，已保留可核验的本期汇总。",
    "REPORT_SECTION_ACTUAL_PAYABLE_OMITTED_MISSING_EVIDENCE": "实际应付辅助指标不可用，不影响独立核验的销售额和订单数。",
    "REPORT_SECTION_SOURCE_READ_CONSISTENCY_UNPROVEN": "各次查询绑定相同来源版本，但尚无跨连接同一事务快照的证明。",
}


class ReportHeaderModel(BaseModel):
    report_id: str
    title: str
    subtitle: str
    report_type: str
    period_label: str
    period_start: date
    period_end: date
    data_as_of: datetime
    source_name: str
    source_version: str
    snapshot_content_hash: str
    trace_id: str | None = None
    report_created_at: datetime
    report_created_by: str
    report_created_by_role: str


class ExecutiveSummaryModel(BaseModel):
    narrative: str
    limitations: list[str] = Field(default_factory=list)
    knowledge_enrichment: dict[str, Any] | None = None


class RenderKpi(BaseModel):
    metric_id: str
    label: str
    raw_decimal_string: str | None = None
    display_value: str
    unit: str | None = None
    comparison_value: str | None = None
    comparison_rate: str | None = None
    status: str = "ready"


REPORT_PERIOD_TABLE_TITLES = {
    "primary": "本期数据",
    "previous_period": "上期数据",
    "year_over_year": "同比数据",
}


class RenderTable(BaseModel):
    table_id: str
    title: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    total_rows: int = 0
    is_detail: bool = False
    render_warning: str | None = None


class FrozenDetailModel(BaseModel):
    available: bool
    unavailable_reason: str | None = None
    frozen_row_count: int = 0
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)


class ReportLineageModel(BaseModel):
    source_query_ids: list[str] = Field(default_factory=list)
    metric_versions: dict[str, str] = Field(default_factory=dict)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)
    source_template_id: str
    source_template_version: str
    release_id: str | None = None


def is_standard_report_family(report_type: str) -> bool:
    return report_type in {"sales_standard_v1", "logistics_standard_v1"}


class ReportRenderModel(BaseModel):
    schema_version: int
    template_id: str
    template_version: str
    renderer_version: str
    render_input_hash: str
    report: ReportHeaderModel
    executive_summary: ExecutiveSummaryModel
    narratives: list[ReportNarrativeSnapshotV1] = Field(default_factory=list)
    kpis: list[RenderKpi] = Field(default_factory=list)
    charts: list[NormalizedChartSpec] = Field(default_factory=list)
    tables: list[RenderTable] = Field(default_factory=list)
    detail: FrozenDetailModel
    lineage: ReportLineageModel

    def business_narratives(self) -> list[ReportNarrativeSnapshotV1]:
        """Standard business reports use frozen KPI/table facts, never rewrite Claims.

        Keep the exact verified prose and its references in the frozen model.
        Ad hoc reports retain their selected analysis prose.
        """
        if is_standard_report_family(self.report.report_type):
            return []
        return self.narratives


class PreviewDetailModel(BaseModel):
    available: bool
    unavailable_reason: str | None = None
    frozen_row_count: int = 0
    columns: list[str] = Field(default_factory=list)
    preview_rows: list[list[Any]] = Field(default_factory=list, max_length=20)


class PreviewExecutiveSummaryModel(BaseModel):
    narrative: str
    limitations: list[str] = Field(default_factory=list)


class ReportPreviewModel(BaseModel):
    schema_version: int
    template_id: str
    template_version: str
    renderer_version: str
    render_input_hash: str
    report: ReportHeaderModel
    executive_summary: PreviewExecutiveSummaryModel
    kpis: list[RenderKpi]
    charts: list[NormalizedChartSpec]
    tables: list[RenderTable]
    detail: PreviewDetailModel
    data_as_of: datetime
    source: dict[str, Any]
    limitations: list[str]


ReportOrientation = Literal["portrait", "landscape"]
