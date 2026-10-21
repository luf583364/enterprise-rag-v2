"""Closed, Decimal-only descriptive formulas over an already verified monthly series."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext


@dataclass(frozen=True)
class MonthlyStatistic:
    formula_id: str
    value: Decimal
    unit: str | None
    period: str = ""


PREFIX = "monthly_summary."
SALES_METRICS = frozenset({"sales_order_count", "sales_amount_total", "sales_actual_payable_total"})


def monthly_statistics(
    points: tuple[tuple[date, Decimal], ...], *, unit: str | None
) -> tuple[MonthlyStatistic, ...]:
    """Inputs must be complete consecutive months; ties select the earliest month."""
    if not points or any(
        not isinstance(value, Decimal) or not value.is_finite() for _, value in points
    ):
        raise ValueError("monthly summary requires finite Decimal observations")
    indices = tuple(month.year * 12 + month.month for month, _ in points)
    if any(month.day != 1 for month, _ in points) or indices != tuple(
        range(indices[0], indices[0] + len(points))
    ):
        raise ValueError("monthly summary requires ordered consecutive full months")
    # Preserve large exact source decimals and enough precision for ratio rounding.
    with localcontext() as context:
        context.prec = max(
            50,
            max(
                len(value.as_tuple().digits) + abs(value.as_tuple().exponent) for _, value in points
            )
            + 16,
        )
        return _calculate(points, unit)


def _calculate(points, unit):
    values = tuple(value for _, value in points)
    total = sum(values, Decimal(0))
    mean = (total / len(values)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    peak = max(range(len(values)), key=values.__getitem__)
    low = min(range(len(values)), key=values.__getitem__)
    result = []

    def add(key, value, period="", *, percent=False):
        result.append(MonthlyStatistic(PREFIX + key, value, "percent" if percent else unit, period))

    def change(key, baseline, current, period):
        if baseline != 0:
            add(
                key,
                ((current - baseline) / baseline * 100).quantize(
                    Decimal("0.0001"), rounding=ROUND_HALF_UP
                ),
                period,
                percent=True,
            )

    add("mean", mean)
    add("peak", values[peak], points[peak][0].strftime("%Y-%m"))
    add("low", values[low], points[low][0].strftime("%Y-%m"))
    add("latest", values[-1], points[-1][0].strftime("%Y-%m"))
    change("peak_vs_mean", mean, values[peak], "较月均")
    change("low_vs_mean", mean, values[low], "较月均")
    if total != 0:
        add(
            "peak_share",
            (values[peak] / total * 100).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
            "占期间合计",
            percent=True,
        )
    if len(points) >= 2:
        change(
            "latest_change",
            values[-2],
            values[-1],
            f"{points[-1][0]:%Y-%m} 较 {points[-2][0]:%Y-%m}",
        )
        if len(points) % 2 == 0:
            middle = len(points) // 2
            change(
                "half_change",
                sum(values[:middle], Decimal(0)),
                sum(values[middle:], Decimal(0)),
                f"后 {middle} 个月较前 {middle} 个月",
            )
        else:
            change("half_change", values[-2], values[-1], "末月较上月（所选月份数为奇数）")
        changes = [
            (index, (values[index] - values[index - 1]) / values[index - 1])
            for index in range(1, len(values))
            if values[index - 1] > 0
        ]
        if changes:
            index, rate = min(changes, key=lambda pair: pair[1])
            if rate < 0:
                change(
                    f"largest_decline.{points[index][0]:%Y-%m}",
                    values[index - 1],
                    values[index],
                    f"{points[index][0]:%Y-%m} 较 {points[index - 1][0]:%Y-%m}",
                )

    previous_quarter = None
    for index, (month, _) in enumerate(points):
        if month.month not in {1, 4, 7, 10} or index + 3 > len(points):
            continue
        quarter = f"{month.year}-Q{(month.month - 1) // 3 + 1}"
        amount = sum(values[index : index + 3], Decimal(0))
        add(f"quarter.{quarter}", amount, quarter)
        if previous_quarter is not None:
            label, baseline = previous_quarter
            change(f"quarter_change.{quarter}", baseline, amount, f"{quarter} 较 {label}")
        previous_quarter = (quarter, amount)
    return tuple(result)
