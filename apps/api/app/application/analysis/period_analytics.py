"""Deterministic calculations over the complete, receipt-verified aggregate dataset."""

from dataclasses import dataclass
from decimal import Decimal, localcontext

from app.domain.analytics.period_dataset import PERIOD_RULES, PeriodDataset
from app.domain.query_routing.query_envelope import PeriodDataQueryV1


@dataclass(frozen=True)
class PeriodAnalysis:
    summary: tuple[str, ...]
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


def _number(value):
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def analyze_period(request: PeriodDataQueryV1, data: PeriodDataset) -> PeriodAnalysis:
    with localcontext() as ctx:
        ctx.prec = 64
        return _calculate(request, data)


def _calculate(request, data):
    volume = request.rule_id == "period_sales_volume"
    logistics = request.rule_id == "period_logistics_overview"
    label = PERIOD_RULES[request.rule_id][0]
    if volume:
        label = "销量"
    elif logistics:
        label = "配送量"
    unit = {"t": "吨", "CNY": "元", "count": "单"}[data.unit]
    grain = {"day": "当日", "week": "本周", "month": "所选月份"}[request.granularity]
    filled = [b for b in data.buckets if b.rows]
    if not filled:
        return PeriodAnalysis((f"{grain}在当前授权范围内无匹配记录。",), (), ())
    totals = {b.start: sum(Decimal(r.value) for r in b.rows) for b in filled}
    total = sum(totals.values())
    summary = [f"{grain}{label}合计 {_number(total)} {unit}。"]
    if volume and request.granularity == "day":
        ranked = sorted(filled[0].rows, key=lambda r: (-Decimal(r.value), r.grade))
        highest = Decimal(ranked[0].value)
        lowest = Decimal(ranked[-1].value)
        rows = []
        for row in ranked:
            amount = Decimal(row.value)
            share = f"{100 * amount / total:.1f}%" if total else "—"
            rows.append((row.grade, _number(amount), share, _number(highest - amount)))
        leaders = [r.grade for r in ranked if Decimal(r.value) == highest]
        if highest != lowest:
            low = [r.grade for r in ranked if Decimal(r.value) == lowest]
            summary.append(
                f"{'、'.join(leaders)} 销量最高，{'、'.join(low)} 最低，相差 {_number(highest - lowest)} 吨。"
            )
        elif len(ranked) > 1:
            summary.append(f"有销售记录的 {len(ranked)} 个牌号销量相同。")
        return PeriodAnalysis(
            tuple(summary), ("牌号", "销量（吨）", "销量占比", "距最高销量（吨）"), tuple(rows)
        )
    if logistics:
        count = sum(r.shipments for b in filled for r in b.rows)
        summary.append(f"共发货 {count} 票，平均每票 {total / count:.2f} 吨。")
    monthly = request.granularity == "month"

    def display_date(day):
        return day.strftime("%Y-%m") if monthly else day.isoformat()

    if len(filled) > 1:
        peak, low = max(totals.values()), min(totals.values())
        interval = "月份" if monthly else "日期"
        if peak == low:
            summary.append(
                f"有记录的 {len(filled)} 个{interval}{label}相同，均为 {_number(peak)} {unit}。"
            )
        else:
            for caption, value in (("最高", peak), ("最低", low)):
                dates = "、".join(display_date(d) for d, v in totals.items() if v == value)
                summary.append(
                    f"有记录的{interval}中，{dates} 的{label}{caption}，为 {_number(value)} {unit}。"
                )
    columns = ("月份" if monthly else "日期", f"{label}（{unit}）")
    if logistics:
        columns += ("发货票数",)
    elif volume:
        columns += ("销量最高牌号",)
    rows = []
    for bucket in data.buckets:
        cells = [
            display_date(bucket.start),
            _number(totals[bucket.start]) if bucket.rows else "无记录",
        ]
        if logistics:
            cells.append(str(bucket.rows[0].shipments) if bucket.rows else "—")
        elif volume:
            best = max((Decimal(r.value) for r in bucket.rows), default=None)
            cells.append("、".join(r.grade for r in bucket.rows if Decimal(r.value) == best) or "—")
        rows.append(tuple(cells))
    return PeriodAnalysis(tuple(summary), columns, tuple(rows))
