"""Controlled wording over verified monthly calculations; no new analysis or data reads."""

from decimal import Decimal, ROUND_HALF_UP

from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.analytics.monthly_summary import PREFIX


def monthly_delivery_narrative(snapshot: VerifiedAnalysisSnapshotV3) -> str | None:
    calculations = {item.formula_id: item for item in snapshot.calculations}
    if PREFIX + "mean" not in calculations:
        return None
    anchors = [item for item in snapshot.calculations if item.calculation_kind == "period_sum"]
    if len(anchors) != 1:
        return None
    anchor = anchors[0]
    evidence = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
    observations = [
        evidence[key].candidate.content.observation for key in anchor.input_evidence_ids
    ]
    label = {
        "sales_amount_total": "销售额",
        "sales_actual_payable_total": "实际应付金额",
        "sales_order_count": "销售订单数",
    }.get(anchor.formula_id)
    if label is None:
        return None

    def display(item) -> str:
        value = item.result_decimal
        if item.unit == "CNY":
            if abs(value) >= Decimal("100000000"):
                return f"{(value / Decimal('100000000')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,} 亿元"
            return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,} 元"
        if item.unit == "percent":
            return f"{abs(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}%"
        rendered = format(value, ",f")
        if "." in rendered:
            rendered = rendered.rstrip("0").rstrip(".")
        return rendered + (" 单" if item.unit == "count" else "（源金额，币种未确认）")

    def statistic(key):
        return calculations[PREFIX + key]

    def month_for(item):
        return next(
            f"{obs.period_start:%Y年%m月}"
            for obs in observations
            if obs.value_decimal == item.result_decimal
        )

    def change_text(item):
        return (
            ("增加 " if item.result_decimal > 0 else "减少 ") + display(item)
            if item.result_decimal
            else "持平"
        )

    start, end = observations[0].period_start, observations[-1].period_start
    period = f"{start:%Y年%m月}" if start == end else f"{start:%Y年%m月}至{end:%Y年%m月}"
    overview = f"{period}，当前已验证范围内的{label}合计为 {display(anchor)}"
    if len(observations) > 1:
        overview += f"，月均 {display(statistic('mean'))}"
    paragraphs = [overview + "。"]
    peak, low = statistic("peak"), statistic("low")
    if len(observations) > 1:
        if peak.result_decimal == low.result_decimal:
            paragraphs.append("各月数值相同，当前月度序列没有出现高低波动。")
        else:

            def extreme(item, direction):
                tied = sum(obs.value_decimal == item.result_decimal for obs in observations) > 1
                return (
                    f"{month_for(item)}{'并列' if tied else ''}{direction}，为 {display(item)}"
                    + ("（并列月份中列出最早月份）" if tied else "")
                )

            paragraphs.append(extreme(peak, "最高") + "；" + extreme(low, "最低") + "。")
        half = calculations.get(PREFIX + "half_change")
        # A signed negative baseline reverses the ratio's directional meaning.
        if (
            half is not None
            and len(observations) % 2 == 0
            and peak.result_decimal != low.result_decimal
            and all(obs.value_decimal >= 0 for obs in observations)
        ):
            count = len(observations) // 2
            paragraphs.append(
                f"分阶段看，后 {count} 个月合计较前 {count} 个月{change_text(half)}。"
                "这是所选期间内部的比较，不代表同比增长。"
            )
        declines = [
            item
            for key, item in calculations.items()
            if key.startswith(PREFIX + "largest_decline.")
        ]
        if declines:
            decline = declines[0]
            month = decline.formula_id.rsplit(".", 1)[1]
            paragraphs.append(
                f"值得进一步关注的是 {month}：较上月{change_text(decline)}，"
                "是本期可计算环比中降幅最大的月份。仅凭这组月度汇总，还不能判断变化的业务原因。"
            )
    return "\n\n".join(paragraphs)
