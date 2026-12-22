"""Recompute a complete, bounded monthly answer from authorized order rows."""

from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, localcontext

from app.application.analysis.attachment_sales_report import (
    RegisteredSalesStrategy,
    SalesCoverageGap,
    SalesRow,
    _change,
    _money,
    _sales_rows,
    _totals,
)
from app.domain.agent_run.analysis_candidates import ORDER_MONTHLY_FORMULA
from app.domain.query_routing.attachment_order_question import OrderCalculationTerms


def _period(rows: list[SalesRow], month) -> list[SalesRow]:
    selected = [row for row in rows if row.month == month]
    if not selected:
        raise SalesCoverageGap(f"附件缺少 {month:%Y-%m} 的订单，无法核定该月金额，不能按零计算。")
    return selected


def _interval_answer(rows: list[SalesRow], start: date, end: date, payable: bool):
    # The 256-reference ceiling includes the header. A larger interval cannot
    # contain even one admitted record for each month.
    size = (end.year - start.year) * 12 + end.month - start.month + 1
    if not 1 <= size <= 255:
        raise SalesCoverageGap("所选期间超出逐月核验范围，请缩短区间后再核算。")
    selected = [row for row in rows if start <= row.month <= end]
    sales = _totals(selected, "month")
    due = {}
    if payable:
        for row in selected:
            due[row.month] = due.get(row.month, 0) + row.payable

    def amounts(amount, payment):
        return f"销售额 {_money(amount)}" + (f"，实际应付 {_money(payment)}" if payable else "")

    details, missing = [], []
    for offset in range(size):
        years, index = divmod(start.month - 1 + offset, 12)
        month = date(start.year + years, index + 1, 1)
        label = f"{month.year}年{month.month}月"
        if month not in sales:
            missing.append(label)
        else:
            details.append(f"{label} {amounts(sales[month], due.get(month))}。")
    lines = []
    if missing:
        lines.append(f"附件缺少{'、'.join(missing)}的订单，不能按零计算，无法核定完整区间合计。")
    if details:
        scope = "仅已覆盖月份小计" if missing else "附件所列各月合计"
        lines.append(f"{scope}为{amounts(sum(sales.values()), sum(due.values()))}。")
    return lines + details, bool(missing)


def _breakdown(current, before, dimension, delta):
    label = "客户编号" if dimension == "customer" else "客户所属销售区域"
    now, then = (_totals(period, dimension) for period in (current, before))
    if any(not name.strip() for name in now.keys() | then.keys()) or now.keys() != then.keys():
        raise SalesCoverageGap(f"两期{label}缺失或范围不一致，不能把缺行当作零，无法完整拆分。")
    changes = {name: now[name] - then[name] for name in sorted(now)}
    if sum(changes.values()) != delta:
        raise SalesCoverageGap("分项合计与净变化不一致，无法核定贡献。")
    lines = [f"按{label}拆分，基期至本期的净变化为{_change(delta)}。"]
    for name, change in changes.items():
        offset = "，抵消部分下降" if change > 0 and delta < 0 else ""
        lines.append(
            f"{name} 从 {_money(then[name])}变为 {_money(now[name])}，{_change(change)}{offset}。"
        )
    return lines


def _compare(question, basis, rows, current, total):
    month = question.month
    base = (
        month.replace(year=month.year - 1)
        if basis == "同比"
        else (month - timedelta(days=1)).replace(day=1)
    )
    before = _period(rows, base)
    prior = sum(row.amount for row in before)
    delta = total - prior
    rate = f"变化率 {delta / prior:+.2%}" if prior > 0 else "基期金额非正，不给出变化率"
    lines = [f"{base:%Y-%m} 销售额为 {_money(prior)}，{basis}{_change(delta)}，{rate}。"]
    limited = prior <= 0
    wrong = (
        question.direction == "decrease"
        and delta >= 0
        or question.direction == "increase"
        and delta <= 0
    )
    if wrong:
        direction = "下滑" if question.direction == "decrease" else "增长"
        lines.append(f"该月未出现{basis}{direction}，提问中的{direction}前提不成立。")
    elif question.causes:
        lines.append("订单金额只能核实变化，无法据此确定业务原因。")
        limited = True
    if question.dimension:
        try:
            lines.extend(_breakdown(current, before, question.dimension, delta))
        except SalesCoverageGap as exc:
            lines.append(str(exc))
            limited = True
    if question.churn:
        lines.append("仅凭两个月的销售额变化无法判断客户流失，还需核对后续交易和客户状态。")
    return lines, limited


class AttachmentOrderCalculationStrategy(RegisteredSalesStrategy):
    strategy_id = verifier_id = "attachment-order-calculation"
    strategy_kind = "deterministic_order_calculation"
    formula_id = ORDER_MONTHLY_FORMULA

    def __init__(self, question: OrderCalculationTerms):
        self.question = question

    @staticmethod
    def _evidence_order(item):
        return item.candidate.content.row_start or 0, item.evidence_id

    def _findings(self, items):
        with localcontext() as context:
            context.prec = 40
            context.rounding = ROUND_HALF_EVEN
            return self._monthly_answer(items)

    def _monthly_answer(self, items):
        question = self.question
        rows = _sales_rows(items, order_only=True, payable=question.payable)
        if question.through is not None:
            return _interval_answer(rows, question.month, question.through, question.payable)
        current = _period(rows, question.month)
        total = sum(row.amount for row in current)
        summary = f"附件中 {question.month:%Y-%m} 的销售额合计 {_money(total)}"
        if question.payable:
            summary += f"，实际应付合计 {_money(sum(row.payable for row in current))}"
        lines = [summary + "。"]
        if question.details:
            for row in current:
                detail = f"第{row.row_number}行，订单 {row.order_id}，销售额 {_money(row.amount)}"
                if question.payable:
                    detail += f"，实际应付 {_money(row.payable)}"
                lines.append(detail + "。")
        limited = False
        for basis in question.comparisons:
            try:
                comparison, gap = _compare(question, basis, rows, current, total)
                lines.extend(comparison)
                limited |= gap
            except SalesCoverageGap as exc:
                lines.append(f"{basis}无法核定。{exc}")
                limited = True
        return lines, limited
