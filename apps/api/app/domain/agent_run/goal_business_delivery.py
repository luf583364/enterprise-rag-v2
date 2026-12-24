"""Deterministic Delivery of verified order records, with canonical DB citations."""

from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import stage_result


from datetime import datetime
from decimal import Decimal
import re
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.goal_business_analysis import (
    GoalBusinessAnalysisBatchV1,
    GoalBusinessAnalysisEntryV1,
    GoalBusinessAnalysisBatchV2,
)
from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    OrderRangeRecordsPayloadV1,
)
from app.domain.db.order_range_query import FIELD_LABELS
from app.domain.agent_run.goal_catalog_delivery import _safe_markdown
from app.domain.evidence.citation_mapper import CitationProjection
from app.domain.query_routing.analysis_binding import AnalysisBindingV1, REVIEW_MONTHS
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRefV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3

BUSINESS_FIELD_LABELS = {
    "order_num": "销售订单号",
    "order_day": "订单日期",
    "state_name": "登记状态",
    "express_num": "运单号",
    "product_name": "牌号",
    "month": "月份",
    "order_count": "订单数",
    "sales_tonnes": "销售数量（吨）",
}
ANALYTICS_METRIC_LABELS = {
    "sales_amount_total": "销售额",
    "sales_order_count": "销售订单数",
    "sales_actual_payable_total": "实际应付金额",
    "delivery_quantity_total": "实际出库吨数",
    "shipment_count": "物流运单数",
}


def _format_metric_number(
    value: object, unit: str | None, *, in_wan: bool = False, missing_reason: str | None = None
) -> str:
    if value is None:
        return "月份不全，无法汇总" if missing_reason == "MONTHS_INCOMPLETE" else "无数据"
    if in_wan and unit == "CNY":
        # Move the decimal point without rounding the verified amount.
        exact = Decimal(str(value)).as_tuple()
        scaled = Decimal((exact.sign, exact.digits, exact.exponent - 4))
        text = format(scaled, "f")
        return (text.rstrip("0").rstrip(".") if "." in text else text) + "万元"
    if isinstance(value, int):
        formatted = f"{value:,}"
    elif isinstance(value, float):
        formatted = f"{value:,.2f}" if not value.is_integer() else f"{int(value):,}"
    else:
        formatted = str(value)
    return f"{formatted} {unit}".strip() if unit else formatted


def monthly_summary_line(entry: GoalBusinessAnalysisEntryV1) -> str | None:
    """Project a verified single-month total. Keep ordinary rendering for incomplete answers."""
    answer = entry.monthly_answer
    if (
        not answer
        or entry.has_known_gaps
        # Unknown policy filter counts are retained on the evidence; they say
        # nothing about the completeness of an authorized monthly total.
        or set(entry.limitation_codes) - {"POLICY_FILTER_COUNTS_UNAVAILABLE"}
        or len(entry.payload.metrics) != 2
    ):
        return None
    total = entry.payload.metrics[0]
    unit = {"CNY": "元", "count": "单"}.get(total.unit)
    if not unit:
        return None
    number = format(Decimal(str(total.value)), ",f")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return f"{ANALYTICS_METRIC_LABELS[total.metric_id]} {number} {unit}"


def render_goal_business_entry(
    entry: GoalBusinessAnalysisEntryV1,
    citation_numbers: dict[str, int] | None = None,
    *,
    binding: AnalysisBindingV1 | None = None,
    sectioned: bool = False,
) -> str:
    numbers = citation_numbers or {
        item.citation_id: index for index, item in enumerate(entry.citations, start=1)
    }
    lines = [f"### {entry.ordinal}. {_safe_markdown(entry.standalone_query)}"]
    if isinstance(entry.payload, OrderRangeRecordsPayloadV1):
        payload = entry.payload
        citations = dict(
            zip((row.record_id for row in payload.records), entry.citations, strict=True)
        )
        if not payload.headers.records:
            lines.append("- 本次授权产品及订单日期范围内未返回记录。")
        for header in payload.headers.records:
            lines.append(f"#### 订单 {_safe_markdown(str(header.values['order_id']))}")
            for key, value in header.values.items():
                if key != "order_id":
                    lines.append(
                        f"- {FIELD_LABELS.get(key, key)}：{_safe_markdown(str(value)) if value is not None else '未提供'}"
                    )
            lines.append(f"- 订单来源：【{numbers[citations[header.record_id].citation_id]}】")
            columns = tuple(
                key for key in payload.items.columns if key not in {"item_id", "order_id"}
            )
            lines += [
                "| " + " | ".join(FIELD_LABELS.get(key, key) for key in columns) + " | 来源 |",
                "| " + " | ".join("---" for _ in columns) + " | --- |",
            ]
            for row in payload.items.records:
                if row.values["order_id"] != header.values["order_id"]:
                    continue
                cells = [
                    _safe_markdown(str(row.values[key]))
                    if row.values[key] is not None
                    else "未提供"
                    for key in columns
                ]
                lines.append(
                    "| "
                    + " | ".join(cells)
                    + f" | 【{numbers[citations[row.record_id].citation_id]}】 |"
                )
        lines.append("- 订单总额包含该订单其它商品，并非所选产品金额；未按商品明细重复累计。")
        lines.append("- 销售数量单位及金额币种尚未确认。")
    elif entry.outcome == "empty":
        lines.append("- 本次授权查询范围内没有匹配记录。")
    elif isinstance(entry.payload, AggregateMetricsPayload):
        primary = entry.payload.metrics[0]
        label = ANALYTICS_METRIC_LABELS.get(primary.metric_id, primary.metric_id)
        cite = f"【{numbers[entry.citations[0].citation_id]}】" if entry.citations else ""
        incomplete = entry.review_period and (
            len(entry.payload.metrics) != REVIEW_MONTHS + 1
            or any(month.value is None for month in entry.payload.metrics[1:])
        )
        summary = "已有月份小计" if incomplete else "汇总"
        baseline_label, change_label = "对比基期", "同比/期差变化"
        if binding and binding.comparison_period:
            if primary.metric_id != binding.metric_id:
                raise ValueError("GOAL_COMPOSITE_DELIVERY_GOAL_MISMATCH")
            summary = f"（主期 {binding.primary_period.directive_scope.replace('/', ' 至 ')}）"
            baseline_label = (
                f"基期 {binding.comparison_period.directive_scope.replace('/', ' 至 ')}"
            )
            change_label = "差额（主期减基期）"
        answer = entry.monthly_answer
        in_wan = bool(
            answer
            and answer.request.operation != "threshold"
            and re.search(
                r"(?<![\d零一二两三四五六七八九十百千亿])万(?:元|(?=\s*(?:[，。！？,;；!?]|$)))",
                entry.standalone_query,
            )
            and not re.search(r"(?:不|别|非)[^，。！？,;；]*万|(?<!万)元", entry.standalone_query)
        )
        if answer and answer.request.presentation == "brief":
            if sectioned:
                period = answer.period.directive_scope.replace("/", " 至 ")
                lines[0] += f"（{period}）"
            else:
                lines = []
        decisions = answer.monthly_satisfied if answer else None
        if answer and (decisions is not None or answer.satisfied is not None):
            yes, no = {
                "ge": ("已达到", "未达到"),
                "gt": ("已超过", "未超过"),
                "le": ("不高于", "高于"),
                "lt": ("低于", "不低于"),
            }[answer.request.operator]
            threshold = answer.request.threshold
            if threshold.endswith(("千", "万", "亿")):
                threshold += "元"
        if answer and answer.missing:
            lines.append(f"缺少{'、'.join(answer.missing)}的数据，无法给出完整期间结果。 {cite}")
        elif answer and answer.mean is not None:
            refs = " ".join(f"【{numbers[c.citation_id]}】" for c in entry.citations[1:])
            amount = _format_metric_number(answer.mean, primary.unit, in_wan=in_wan)
            verdict = ""
            if answer.satisfied is not None:
                verdict = f"，按未舍入值判断，{yes if answer.satisfied else no}{threshold}"
            lines.append(f"{label}月均：{amount}{verdict} {refs}")
        elif answer and answer.satisfied is not None:
            amount = _format_metric_number(
                primary.value, "单" if primary.unit == "count" else primary.unit
            )
            shortfall = (
                f"，还差{answer.threshold_shortfall}{'单' if primary.unit == 'count' else '元'}"
                if answer.threshold_shortfall is not None
                else ""
            )
            lines.append(
                f"{label}合计 {amount}，{yes if answer.satisfied else no}{threshold}{shortfall}。 {cite}"
            )
        elif not answer or answer.request.presentation != "monthly_only":
            amount = _format_metric_number(
                primary.value, primary.unit, in_wan=in_wan, missing_reason=primary.missing_reason
            )
            lines.append(f"- {label}{summary}：{amount} {cite}".strip())
        if primary.previous_value is not None or primary.previous_missing_reason is not None:
            baseline = _format_metric_number(
                primary.previous_value, primary.unit, missing_reason=primary.previous_missing_reason
            )
            lines.append(f"- {baseline_label}：{baseline}")
        if entry.comparison_incomplete:
            lines.append("- 缺少比较所需的数据，无法计算差额和变化率。")
        elif entry.comparison_display and entry.comparison_display.presentation == "brief":
            direction, magnitude = entry.comparison_change
            change = _format_metric_number(
                magnitude, "单" if primary.unit == "count" else primary.unit
            )
            lines = lines[:1] if sectioned else []
            lines.append(f"{label}{summary}相比{baseline_label}{direction}，差额 {change}。 {cite}")
        elif primary.delta is not None:
            pct_text = ""
            if entry.comparison_display:
                direction, _ = entry.comparison_change
                change_label = f"{direction}，{change_label}"
            if primary.previous_value is not None and Decimal(str(primary.previous_value)) <= 0:
                pct_text = "（基期为零或负数，不计算变化率）"
            elif isinstance(primary.delta_pct, (int, float)):
                pct_text = f"（{primary.delta_pct:+.2f}%）"
            lines.append(
                f"- {change_label}：{_format_metric_number(primary.delta, primary.unit)}{pct_text}"
                + (f" {cite}" if entry.comparison_display else "")
            )
        monthly = [
            (item, cite_item)
            for item, cite_item in zip(entry.payload.metrics[1:], entry.citations[1:], strict=True)
            if "@" in item.metric_id
            and not item.metric_id.startswith(f"{primary.metric_id}@baseline:")
        ]
        if (
            monthly
            and not entry.comparison_display
            and (not answer or answer.request.presentation != "brief")
        ):
            predicate = f" 门槛 {threshold} |" if decisions is not None else ""
            lines += [
                "",
                f"| 月份 | {label} |{predicate} 来源 |",
                "| --- | --- | --- |" + (" --- |" if predicate else ""),
            ]
            for index, (item, cite_item) in enumerate(monthly):
                month_label = item.metric_id.split("@", 1)[1]
                verdict = f" {yes if decisions[index] else no} |" if decisions is not None else ""
                lines.append(
                    f"| {_safe_markdown(month_label)} | {_format_metric_number(item.value, item.unit, in_wan=in_wan)} |{verdict} 【{numbers[cite_item.citation_id]}】 |"
                )
    elif len(entry.payload.records) == 1 and not entry.trend_insights:
        (row,) = entry.payload.records
        for column in entry.payload.columns:
            value = row.values[column]
            lines.append(
                f"- {_safe_markdown(BUSINESS_FIELD_LABELS.get(column, column))}："
                + (
                    _safe_markdown(str(value))
                    if value is not None
                    else "未登记"
                    if column == "product_name"
                    else "未提供"
                )
            )
        lines.append(f"- 来源：【{numbers[entry.citations[0].citation_id]}】")
    else:
        columns = entry.payload.columns[:4] if entry.trend_insights else entry.payload.columns
        lines += [
            "| "
            + " | ".join(
                _safe_markdown(BUSINESS_FIELD_LABELS.get(column, column)) for column in columns
            )
            + " | 来源 |",
            "| " + " | ".join("---" for _ in columns) + " | --- |",
        ]
        for row, citation in zip(entry.payload.records, entry.citations, strict=True):
            cells = [
                _safe_markdown(str(row.values[column]))
                if row.values[column] is not None
                else "未登记"
                if column == "product_name"
                else "未提供"
                for column in columns
            ]
            lines.append("| " + " | ".join(cells) + f" | 【{numbers[citation.citation_id]}】 |")
    if entry.review_period and entry.trend_insights:
        refs = " ".join(f"【{numbers[c.citation_id]}】" for c in entry.citations[1:])
        lines += ["", *(f"{line} {refs}".strip() for line in entry.trend_insights)]
    elif entry.trend_insights:
        lines += ["", *["- " + _safe_markdown(line) for line in entry.trend_insights]]
    if (
        entry.payload is not None
        and not isinstance(entry.payload, AggregateMetricsPayload)
        and entry.payload.missing_fields
    ):
        fields = "、".join(
            _safe_markdown(
                FIELD_LABELS.get(field, field)
                if isinstance(entry.payload, OrderRangeRecordsPayloadV1)
                else field
            )
            for field in entry.payload.missing_fields
        )
        lines.append(f"- 本次查询结果缺少所需字段：{fields}。未提供这些字段的值。")
    if "DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN" in entry.limitation_codes:
        lines.append("- 数据源未提供更新时间，无法确认记录更新时间。")
    if "RESULT_TRUNCATED" in entry.limitation_codes:
        lines.append("- 查询结果受批准的行数上限限制，不代表全部记录，不能据此计算全量汇总。")
    return "\n".join(lines)


def _render_business(analysis: GoalBusinessAnalysisBatchV1) -> str:
    citations = tuple(citation for entry in analysis.entries for citation in entry.citations)
    numbers = {item.citation_id: index for index, item in enumerate(citations, start=1)}
    return "\n\n".join(render_goal_business_entry(entry, numbers) for entry in analysis.entries)


def render_order_shipments(sales, shipments, numbers):
    """Present the verified order grain. Only a successful logistics read can prove no match."""
    if (sales is not None and sales.outcome != "ready") or shipments.outcome not in {
        "ready",
        "empty",
    }:
        raise ValueError("LF_DETAIL_VERIFIED_PARENT_REQUIRED")
    from app.domain.db.slots import extract_order_identifiers

    order_cells = (
        {
            r.values[
                "order_num"
            ]: f"{_safe_markdown(r.values['order_num'])}【{numbers[c.citation_id]}】"
            for r, c in zip(sales.payload.records, sales.citations, strict=True)
        }
        if sales is not None
        else {
            key: _safe_markdown(key)
            for key in extract_order_identifiers(shipments.standalone_query)
        }
    )
    rows_by_order = {key: [] for key in order_cells}
    if shipments.payload:
        for row, citation in zip(shipments.payload.records, shipments.citations, strict=True):
            order = row.values["order_num"]
            if order not in rows_by_order:
                raise ValueError("LF_DETAIL_RESULT_OUTSIDE_SELECTION")
            rows_by_order[order].append((row, citation))
    lines = [
        f"### {shipments.ordinal}. 订单与关联运单",
        "",
        "| 销售订单 | 关联运单 | 登记状态 |",
        "| --- | --- | --- |",
    ]
    for key, cell in order_cells.items():
        if not rows_by_order[key]:
            lines.append(f"| {cell} | 本次可见范围内无匹配 | — |")
        for row, link in rows_by_order[key]:
            waybill = _safe_markdown(row.values["express_num"])
            state = _safe_markdown(row.values["state_name"] or "未登记")
            lines.append(f"| {cell} | {waybill}【{numbers[link.citation_id]}】 | {state} |")
    return "\n".join(lines)


class GoalBusinessDeliveryProjectionV1(ContractModel):
    schema_version: Literal["goal-business-delivery-projection.v1"] = (
        "goal-business-delivery-projection.v1"
    )
    request_id: ContractId
    actor_id: ContractId
    grant_ref: AuthorizedScopeGrantRefV3
    analysis: GoalBusinessAnalysisBatchV1
    outcome: Literal["ready"] = "ready"
    text: str = Field(min_length=1, max_length=200_000)
    citations: tuple[CitationProjection, ...] = ()
    projected_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        payload = {
            "schema_version": cls.model_fields["schema_version"].default,
            "outcome": "ready",
            **values,
        }
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        deadline = min(
            filter(None, (self.grant_ref.expires_at, self.grant_ref.authorization_revalidate_at))
        )
        expected_citations = tuple(
            citation for entry in self.analysis.entries for citation in entry.citations
        )
        if (
            (self.request_id, self.actor_id, self.grant_ref.grant_hash)
            != (self.analysis.request_id, self.analysis.actor_id, self.analysis.grant_hash)
            or self.projected_at.tzinfo is None
            or self.projected_at.utcoffset() is None
            or not self.analysis.analyzed_at <= self.projected_at < deadline
            or self.citations != expected_citations
            or len({citation.citation_id for citation in self.citations}) != len(self.citations)
            or self.text != _render_business(self.analysis)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("business Delivery correspondence mismatch")
        return self


class GoalBusinessDeliveryProjectionV2(GoalBusinessDeliveryProjectionV1):
    schema_version: Literal["goal-business-delivery-projection.v2"] = (
        "goal-business-delivery-projection.v2"
    )
    analysis: GoalBusinessAnalysisBatchV2


@observe_result("delivery.goal_business", lambda result: stage_result("delivery", result.outcome))
def project_goal_business(
    analysis: GoalBusinessAnalysisBatchV1, grant: AuthorizedScopeGrantV3, *, projected_at: datetime
):
    if type(analysis) not in {GoalBusinessAnalysisBatchV1, GoalBusinessAnalysisBatchV2}:
        raise ValueError("GOAL_BUSINESS_ANALYSIS_VERSION_UNSUPPORTED")
    analysis = type(analysis).model_validate(analysis.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    if (
        analysis.request_id != grant.request_id
        or analysis.actor_id != grant.actor_id
        or analysis.grant_hash != grant.grant_hash
    ):
        raise ValueError("GOAL_BUSINESS_DELIVERY_LINEAGE_MISMATCH")
    projection_type = (
        GoalBusinessDeliveryProjectionV2
        if type(analysis) is GoalBusinessAnalysisBatchV2
        else GoalBusinessDeliveryProjectionV1
    )
    return projection_type.build(
        request_id=grant.request_id,
        actor_id=grant.actor_id,
        grant_ref=grant.to_route_ref_v3(),
        analysis=analysis,
        text=_render_business(analysis),
        citations=tuple(citation for entry in analysis.entries for citation in entry.citations),
        projected_at=projected_at,
    )
