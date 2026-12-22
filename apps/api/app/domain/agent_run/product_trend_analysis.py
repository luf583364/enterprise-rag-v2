"""Deterministic comparisons over admitted monthly PP sales evidence."""

from decimal import Decimal, InvalidOperation
from datetime import date, timedelta
from app.domain.agent_run.execution_result import BusinessRecordsPayload
from app.domain.analytics.fact_measure import sum_at_fact_grain

TREND_COLUMNS = (
    "month",
    "product_name",
    "order_count",
    "sales_tonnes",
    "period_start",
    "period_end",
    "data_as_of",
)


def analyze_product_trend(payload):
    if not isinstance(payload, BusinessRecordsPayload) or payload.columns != TREND_COLUMNS:
        return ()
    observations = []
    scopes = {
        (r.values["period_start"], r.values["period_end"], r.values["data_as_of"])
        for r in payload.records
    }
    if len(scopes) != 1:
        raise ValueError("PRODUCT_TREND_SCOPE_INVALID")
    start_value, end_value, cutoff_value = next(iter(scopes))
    start, end = date.fromisoformat(str(start_value)), date.fromisoformat(str(end_value))
    cutoff = None if cutoff_value == "unknown" else date.fromisoformat(str(cutoff_value))
    if start >= end:
        raise ValueError("PRODUCT_TREND_SCOPE_INVALID")

    def complete(month):
        next_month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
        return (
            cutoff is not None
            and start <= month
            and next_month <= min(end, cutoff + timedelta(days=1))
        )

    for record in payload.records:
        values = record.values
        try:
            month = date.fromisoformat(str(values["month"]) + "-01")
            quantity = Decimal(str(values["sales_tonnes"]))
            count = Decimal(str(values["order_count"]))
        except (ValueError, InvalidOperation):
            raise ValueError("PRODUCT_TREND_FACT_INVALID") from None
        if (
            not quantity.is_finite()
            or quantity < 0
            or not count.is_finite()
            or count < 1
            or count != count.to_integral_value()
        ):
            raise ValueError("PRODUCT_TREND_FACT_INVALID")
        observations.append((month, quantity))
    if len({m for m, _ in observations}) != len(observations) or observations != sorted(
        observations
    ):
        raise ValueError("PRODUCT_TREND_MONTH_INVALID")
    if len({r.values["product_name"] for r in payload.records}) != 1:
        raise ValueError("PRODUCT_TREND_SCOPE_INVALID")
    total, _ = sum_at_fact_grain(
        payload,
        grain_fields=("product_name", "month"),
        value_field="sales_tonnes",
        unit_code="tonne",
    )
    lines = [
        f"统计期间：{start} 至 {end - timedelta(days=1)}；数据截至：{cutoff or '未确认'}。",
        "统计口径：已定流向、已完结的 PP 销售订单；销售数量单位为吨，未与运单联表。",
        f"本次已返回记录的销售数量合计：{total:f} 吨。",
    ]
    for (previous, base), (current, value) in zip(observations, observations[1:]):
        if current.year * 12 + current.month - (previous.year * 12 + previous.month) != 1:
            lines.append(
                f"{previous:%Y-%m} 与 {current:%Y-%m} 之间缺少月份记录，不计算跨缺口环比。"
            )
            continue
        if not complete(previous) or not complete(current):
            lines.append(
                f"{previous:%Y-%m} 与 {current:%Y-%m} 未能确认均覆盖完整月份，仅列出范围内销量，不计算整月环比。"
            )
            continue
        delta = value - base
        rate = f"{(delta / base * 100):.2f}%" if base else "基期为零，不计算百分比"
        lines.append(f"{current:%Y-%m} 比 {previous:%Y-%m} 变化 {delta:+f} 吨；环比 {rate}。")
    if len(observations) < 2:
        lines.append("只有一个月份的记录，尚不能判断趋势。")
    lines.append("以上为指定范围内的描述性比较，不单独证明变化原因。")
    return tuple(lines)
