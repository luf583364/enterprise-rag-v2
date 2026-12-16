"""Explicit report requirements used to admit requests to a fixed-template path."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ReportWorkIntentV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["report-work-intent.v1"] = "report-work-intent.v1"
    work_mode: Literal["standard", "focused", "investigation"]
    delivery: Literal["report", "inline"]

    @property
    def fixed_template_rejection(self) -> str | None:
        return _FIXED_TEMPLATE_REJECTIONS.get(self.work_mode)


_FIXED_TEMPLATE_REJECTIONS = {
    "focused": "REPORT_FOCUS_BINDING_REQUIRED",
    "investigation": "REPORT_INVESTIGATION_REQUIRED",
}


def rejected_report_work(code: str | None) -> ReportWorkIntentV1 | None:
    for mode, reason in _FIXED_TEMPLATE_REJECTIONS.items():
        if reason == code:
            return ReportWorkIntentV1(work_mode=mode, delivery="report")
    return None


_SALES_REGION = r"华[东南北中]|西[南北]|东北"
_FOCUS = re.compile(
    r"(?:重点(?:看|分析|关注|讲|解释|说明)|聚焦(?:于)?|限定(?:在|为)|专门分析)"
    r"\s*[^，。；！？,;!?\s]|(?:只看|仅看)(?!(?:标准|正式|固定|销售)*(?:月报|报表|报告))[^，。；！？,;!?\s]"
    r"|(?:对(?:公司|集团|全公司|整体|总体)[^，。；！？,;!?]{0,12}的贡献|专题(?:简报|报告|月报))"
    rf"|(?:{_SALES_REGION})(?:地区|区域|大区|区)?(?:的)?销售(?:月报|报表|报告|简报)"
)
_INVESTIGATION = re.compile(
    r"为什么|为何|原因(?:是|在)哪|(?:查明|解释|排查|分析|调查|查清|核查).{0,12}(?:原因|成因)"
    r"|(?:深入|继续|进一步)(?:调查|排查|追查|核查|查)|(?:有|发现)异常.{0,5}(?:查|调查)"
)
_NEGATED = re.compile(r"(?:不要|不必|不用|无需|不需要|禁止|别)(?:再|去)?(?:分析|解释|追问)?\s*$")


def explicit_report_work_intent(
    query: str, *, delivery: Literal["report", "inline"]
) -> ReportWorkIntentV1:
    """Recognize explicit directives only. The result cannot grant a tool or data scope."""
    for mode, pattern in (("investigation", _INVESTIGATION), ("focused", _FOCUS)):
        for match in pattern.finditer(query):
            if not _NEGATED.search(query[: match.start()]):
                return ReportWorkIntentV1(work_mode=mode, delivery=delivery)
    return ReportWorkIntentV1(work_mode="standard", delivery=delivery)


class AttachmentSalesQuestion(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal["attachment-sales-question.v1"] = "attachment-sales-question.v1"
    mode: Literal["focused", "investigation"]
    month: date | None
    regions: tuple[str, ...]
    focus_only: bool
    year_basis: bool
    direction: Literal["increase", "decrease", "change"]
    limitation: str | None = None
    customer_impact: bool = Field(default=False, exclude_if=lambda value: not value)

    @property
    def route_code(self) -> str:
        return ATTACHMENT_SALES_ROUTES[self.mode]


ATTACHMENT_SALES_ROUTES = {
    "focused": "ATTACHMENT_SALES_FOCUSED",
    "investigation": "ATTACHMENT_SALES_INVESTIGATION",
}

_CUSTOMER_IMPACT = re.compile(
    r"(?:影响|贡献|变化额|变动额)最大(?:的)?客户(?!群|所在|所属|区域|类型|类别)|"
    r"客户(?:对(?:整体|销售额?|营收|净变化|销售变化))?(?:的)?(?:影响|贡献|变化额|变动额)最大"
)


def attachment_sales_question(query: str, reference_date: date) -> AttachmentSalesQuestion | None:
    """Select a standalone sales analysis over the selected attachment."""
    from app.domain.analytics.time_model import named_calendar_month_start, resolve_time_expression

    if not re.search(r"销售|营收|区域.*贡献|华[东西南北中].*贡献", query):
        return None
    if re.search(
        r"运单|物流|知识库|联网|数据库|导出|下载|工作簿|[Pp][Dd][Ff]|[Xx][Ll][Ss][Xx]", query
    ):
        return None
    intent = explicit_report_work_intent(query, delivery="inline")
    customer_impact = bool(_CUSTOMER_IMPACT.search(query) and re.search(r"销售|营收", query))
    if customer_impact and (
        ("环比" in query) == ("同比" in query)
        or re.search(r"不|无需|禁止|别查|别列|排除|剔除|除.{0,12}外|外部|正式系统", query)
    ):
        return None
    if intent.work_mode == "standard" and not customer_impact:
        return None
    try:
        period = resolve_time_expression(
            query, reference_date=reference_date, relative_periods=True
        ).time_range
        month = period.start if period and period.period_type == "month" else None
        if month:
            named_calendar_month_start(query, reference_date)
    except ValueError:
        month = None
    regions = tuple(dict.fromkeys(re.findall(_SALES_REGION, query)))
    focus = re.search(r"只看|仅看|限定在", query)
    focus_only = bool(focus)
    limitation = None
    if customer_impact and focus:
        target = query[focus.end() :].lstrip()
        focus_only = bool(re.match(_SALES_REGION, target))
        if not focus_only and not re.match(r"(?:本次)?(?:附件|文件)", target):
            limitation = "请明确要核对的客户销售区域，或使用附件内全部可见记录比较。"
    if len(regions) > 1 or re.search(
        r"产品|品类|毛利|利润|销量|渠道|品种|单价|应付|回款|目标达成|发货地|收货地", query
    ):
        limitation = (
            "本次销售额分析支持单一客户销售区域和客户贡献，请明确要核对的区域或改用对应指标的数据。"
        )
    elif re.search(r"截至|截止|月初至|上旬|中旬|下旬", query):
        limitation = "这份简报按自然月比较。指定截止日或月内区间需要另行核对同长度的基期。"
    return AttachmentSalesQuestion(
        mode="investigation" if customer_impact else intent.work_mode,
        month=month,
        customer_impact=customer_impact,
        regions=regions,
        focus_only=focus_only,
        year_basis="同比" in query and "环比" not in query,
        limitation=limitation,
        direction=(
            "decrease"
            if re.search(r"下滑|下降|减少|下跌|降低", query)
            else "increase"
            if re.search(r"增长|增加|上升|上涨|提高", query)
            else "change"
        ),
    )
