"""Bounded sales analysis over the rows already admitted to attachment Evidence."""

from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
import re

from app.domain.agent_run.analysis_candidates import (
    AnalysisBudgetUsageV1,
    AnalysisCandidateSetV1,
    AnalysisStrategyRefV1,
    CandidateCalculationV1,
    CandidateClaimV1,
)
from app.domain.agent_run.analysis_verification import CalculationVerificationDecisionV1
from app.domain.agent_run.attachment_analysis_draft import ATTACHMENT_SELECTED_RANGE_ONLY
from app.domain.agent_run.claims import ClaimScopeV2
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.candidates import AttachmentChunkSupportContentV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.report_work_intent import AttachmentSalesQuestion
from app.domain.tokens.estimator import estimate_tokens


_SALES_HEADERS = {
    "销售日期": "sale_date",
    "销售月份": "sales_month",
    "订单号": "order_id",
    "客户编号": "customer_id",
    "客户所属销售区域": "customer_sales_region",
    "人民币销售额（元）": "sales_amount_cny",
}
_TOTAL_LABEL = re.compile(r"(?:合计|小计|总计|汇总|(?:grand\s*|sub\s*)?total)[:：]?", re.I)


@dataclass(frozen=True)
class SalesRow:
    month: date
    region: str
    customer: str
    amount: Decimal
    order_id: str | None
    row_number: int
    payable: Decimal | None


class SalesCoverageGap(ValueError):
    """Safe, reader-facing explanation of an unavailable calculation."""


def _parse_amount(value: str, metric: str) -> Decimal:
    if not re.fullmatch(r"-?\d{1,17}(?:\.\d{1,2})?", value):
        raise SalesCoverageGap(f"{metric}缺失或格式有误，无法核对人民币合计。")
    return Decimal(value)


_ORDER_COLUMNS = {"order_id", "sale_date", "sales_amount_cny"}


def _sales_headers(text, *, order_only):
    aliases = _SALES_HEADERS
    if order_only:
        aliases = {**aliases, "人民币实际应付（元）": "actual_payable_cny"}
    return [aliases.get(name, name) for name in text.split(" | ")]


def supports_order_csv(bundle) -> bool:
    header = None
    for item in bundle.items:
        content = item.candidate.content
        if not isinstance(
            content, AttachmentChunkSupportContentV1
        ) or not content.file_name.lower().endswith(".csv"):
            return False
        if content.row_start == 1 and content.table_id is not None:
            header = _sales_headers(content.text, order_only=True)
    return header is not None and _ORDER_COLUMNS <= set(header)


def _sales_rows(items, *, order_only=False, payable=False):
    chunks = [item.candidate.content for item in items]
    if not chunks or any(not isinstance(c, AttachmentChunkSupportContentV1) for c in chunks):
        raise SalesCoverageGap("缺少已授权的销售表格行。")
    if len(
        {
            (
                c.attachment_ref,
                c.table_id,
                c.manifest_hash,
                c.source_content_hash,
                c.chunk_manifest_hash,
            )
            for c in chunks
        }
    ) != 1 or any(not c.file_name.lower().endswith(".csv") or c.table_id is None for c in chunks):
        raise SalesCoverageGap("请提供一张包含销售日期和人民币销售额的销售 CSV 表。")
    if any(
        c.coverage_status != "complete"
        or c.total_chunks != len(chunks)
        or c.row_start is None
        or c.row_start != c.row_end
        or c.char_start != 0
        for c in chunks
    ) or len({c.row_start for c in chunks}) != len(chunks):
        raise SalesCoverageGap("部分表格行未完整核验，无法计算期间合计。")
    chunks.sort(key=lambda c: c.row_start)
    headers = _sales_headers(chunks[0].text, order_only=order_only)
    if order_only:
        if not _ORDER_COLUMNS <= set(headers) or "sales_month" in headers:
            raise SalesCoverageGap("需要单一逐单口径的订单号、销售日期和人民币销售额（元）。")
        if any(not name or "|" in name for name in headers) or len(headers) != len(set(headers)):
            raise SalesCoverageGap("列名重复或缺失，无法唯一核对订单字段。")
        if payable and "actual_payable_cny" not in headers:
            raise SalesCoverageGap("缺少可核验的人民币实际应付（元）列，无法核定两项合计。")
        if any(c.row_start != i for i, c in enumerate(chunks, 1)):
            raise SalesCoverageGap("附件行号不连续，无法确认完整的逐单范围。")
    orders = "sale_date" in headers
    time_key = "sale_date" if orders else "sales_month"
    required = {time_key, "sales_amount_cny"} | ({"order_id"} if orders else set())
    if (
        chunks[0].row_start != 1
        or len(headers) != len(set(headers))
        or not required <= set(headers)
        or (not orders and {"customer_id", "order_id"}.intersection(headers))
    ):
        raise SalesCoverageGap(
            "需要逐单表的 sale_date、order_id、sales_amount_cny，或月度汇总表的 sales_month、sales_amount_cny。"
        )
    rows, seen = [], set()
    for chunk in chunks[1:]:
        cells = chunk.text.split(" | ")
        if len(cells) != len(headers):
            raise SalesCoverageGap("表格列数不一致，无法核对销售额。")
        row = dict(zip(headers, cells))
        when = row[time_key] if orders else row[time_key] + "-01"
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", when):
            raise SalesCoverageGap("销售日期应为 YYYY-MM-DD，汇总月份应为 YYYY-MM。")
        try:
            month = date.fromisoformat(when).replace(day=1)
        except ValueError:
            raise SalesCoverageGap("销售日期无效，无法核对期间。") from None
        if order_only and any(
            row[key].upper() not in {"CNY", "RMB", "人民币"}
            for key in ("currency", "币种")
            if key in row
        ):
            raise SalesCoverageGap("存在非人民币或不明确的币种，无法核定人民币合计。")
        amount = _parse_amount(row["sales_amount_cny"], "销售额")
        due = _parse_amount(row["actual_payable_cny"], "实际应付") if payable else None
        region = row.get("customer_sales_region", "")
        customer = row.get("customer_id", "")
        # A subtotal has a distinct key, so ordinary duplicate-key checks miss it.
        group = row["order_id"] if orders else region
        if _TOTAL_LABEL.fullmatch(group.strip()) or (
            not orders and "customer_sales_region" in headers and not region.strip()
        ):
            raise SalesCoverageGap(
                "发现合计行或缺少分组标识，无法排除重复计数。请仅提供同一粒度的记录。"
            )
        if any(value and not re.fullmatch(r"[\w .-]{1,64}", value) for value in (region, customer)):
            raise SalesCoverageGap("区域或客户标识格式不明确，无法安全列示分项。")
        key = row["order_id"] if orders else (month, region)
        if order_only and (
            not re.fullmatch(r"[\w.-]{1,64}", key)
            or any(_TOTAL_LABEL.fullmatch(v.strip()) for v in (customer, region))
        ):
            raise SalesCoverageGap("存在汇总行或订单标识不明确，无法核定逐单合计。")
        if not key or key in seen:
            raise SalesCoverageGap("订单标识或月度分组重复或缺失，无法排除重复计数。")
        seen.add(key)
        rows.append(
            SalesRow(month, region, customer, amount, row.get("order_id"), chunk.row_start, due)
        )
    return rows


def _money(amount):
    return f"{format((amount / 10000).normalize(), 'f')} 万元"


def _change(amount):
    if not amount:
        return "持平"
    return ("增加 " if amount > 0 else "减少 ") + _money(abs(amount))


def _totals(rows, dimension):
    totals = defaultdict(Decimal)
    for row in rows:
        totals[getattr(row, dimension)] += row.amount
    return totals


def _customer_impact(current, before, delta):
    if any(not row.customer.strip() for row in (*before, *current)):
        raise SalesCoverageGap("缺少两期客户明细，无法比较客户变化额。")
    now, then = (_totals(period, "customer") for period in (current, before))
    if now.keys() != then.keys():
        raise SalesCoverageGap("两期客户范围不一致，缺行不能按零元处理，无法确定影响最大的客户。")
    changes = {name: amount - then[name] for name, amount in now.items()}
    if not any(changes.values()):
        return ["两期各客户的销售额均持平。"]

    def leaders(amounts):
        peak = max(map(abs, amounts.values()))
        return sorted(name for name, value in amounts.items() if abs(value) == peak)

    def describe(label, names):
        detail = "，".join(f"{name}{_change(changes[name])}" for name in names)
        tie = "并列" if len(names) > 1 else ""
        return f"{label}{tie}最大的是{detail}。"

    largest = leaders(changes)
    lines = [describe("销售额变化绝对值", largest)]
    if delta:
        contributors = leaders({k: v for k, v in changes.items() if v * delta > 0})
        if contributors != largest:
            lines.append(describe("与整体变化方向相同、贡献额", contributors))
    return lines


def _findings(question, items):
    month = question.month
    if question.limitation:
        raise SalesCoverageGap(question.limitation)
    if month is None:
        raise SalesCoverageGap("请明确一个比较月份和年份，以便确定本期和基期。")
    rows = _sales_rows(items)
    previous = (month - timedelta(days=1)).replace(day=1)
    year_ago = month.replace(year=month.year - 1)
    base = year_ago if question.year_basis else previous
    label = "同比" if question.year_basis else "环比"
    region = next(iter(question.regions), None)
    if question.mode == "focused" and not region:
        raise SalesCoverageGap("请明确专题要核对的客户销售区域。")
    local_only = question.focus_only or question.mode == "investigation" and region is not None
    if local_only:
        rows = [r for r in rows if r.region == region]
    periods = defaultdict(list)
    for row in rows:
        periods[row.month].append(row)
    current, before = periods[month], periods[base]
    if not current or not before:
        raise SalesCoverageGap(
            f"附件缺少 {month:%Y-%m} 或 {base:%Y-%m} 的可比记录，无法判断{label}变化。"
        )
    total = sum(r.amount for r in current)
    prior = sum(r.amount for r in before)
    delta = total - prior
    scope = f"附件中{region}" if local_only else "附件可见范围"
    rate = f"（{abs(delta / prior):.1%}）" if prior > 0 and delta else ""
    findings = [
        f"{scope} {month:%Y-%m} 记录的销售额为 {_money(total)}，{base:%Y-%m} 为 {_money(prior)}，{label}{_change(delta)}{rate}。"
    ]
    if not question.customer_impact and not question.year_basis and periods[year_ago]:
        findings.append(
            f"相较 {year_ago:%Y-%m}，同范围销售额{_change(total - sum(r.amount for r in periods[year_ago]))}。"
        )
    if question.mode == "investigation":
        if question.direction == "decrease" and delta >= 0:
            return [*findings, f"所选口径未出现{label}下滑，调查到此结束。"], False
        if question.direction == "increase" and delta <= 0:
            return [*findings, f"所选口径未出现{label}增长，调查到此结束。"], False
        if question.customer_impact:
            try:
                findings.extend(_customer_impact(current, before, delta))
            except SalesCoverageGap as exc:
                return [*findings, str(exc)], True
            findings.append("附件只能核算客户贡献，无法据此判断采购动因。")
            return findings, False
        if not delta:
            return [*findings, "两期销售额持平，调查到此结束。"], False
    if any(not r.region for r in (*before, *current)):
        findings.append("缺少期间内的客户所属销售区域，区域贡献无法核算。")
        return findings, True
    a, b = _totals(current, "region"), _totals(before, "region")
    if a.keys() != b.keys():
        findings.append("两期可见区域不一致，缺行可能表示未覆盖，区域贡献无法完整核对。")
        return findings, True
    changes = {name: value - b[name] for name, value in a.items()}
    if region is None:
        region = min(
            changes, key=lambda name: (changes[name] if delta < 0 else -changes[name], name)
        )
        if sum(value == changes[region] for value in changes.values()) > 1:
            findings.append(f"有多个区域对净变化的贡献额并列，本次继续核对{region}。")
    if region not in changes:
        findings.append("附件缺少所选客户销售区域的同期记录。")
        return findings, True
    if not local_only:
        findings.append(
            f"按客户所属销售区域，{region}从 {_money(b[region])} 变为 {_money(a[region])}，{_change(changes[region])}。"
        )
        others = set(changes) - {region}
        if others:
            name = next(iter(others)) if len(others) == 1 else "其余可见区域合计"
            findings.append(
                f"{name}{_change(delta - changes[region])}，合并后可见范围净额{_change(delta)}。"
            )
        else:
            findings.append("附件只覆盖一个区域，无法核对该区域对全公司的贡献。")
    if question.mode == "focused":
        return findings, not local_only and len(changes) == 1
    selected = [[r for r in period if r.region == region] for period in (current, before)]
    count_decline = False
    if selected[0][0].order_id is not None:
        n, p = (len(period) for period in selected)
        count_decline = n < p
        ticket = (a[region] / n).quantize(Decimal("0.01"))
        prior_ticket = (b[region] / p).quantize(Decimal("0.01"))
        findings.append(
            f"{region}订单数从 {p} 笔变为 {n} 笔，平均每单从 {_money(prior_ticket)} 变为 {_money(ticket)}。"
        )
    if any(not row.customer for period in selected for row in period):
        findings.append(
            f"变化已定位至{region}。缺少两期客户明细，无法核算各客户的贡献。建议核对该区域的客户订单。"
        )
        return findings, True
    now, then = (_totals(period, "customer") for period in selected)
    if count_decline:
        counts = [Counter(row.customer for row in period) for period in selected]
        fewer = sorted(
            (counts[0][name] - counts[1][name], name)
            for name in counts[1]
            if counts[0][name] < counts[1][name]
        )
        if fewer:
            findings.append(
                "订单数减少的客户中，"
                + "，".join(f"{name}少 {abs(count)} 笔" for count, name in fewer[:3])
                + "（按附件记录）。"
            )
    movement = [
        (now[name] - then[name], name)
        for name in now.keys() & then.keys()
        if (now[name] - then[name]) * delta > 0
    ]
    movement.sort(key=lambda item: (-abs(item[0]), item[1]))
    if movement:
        detail = "，".join(f"{name}{_change(value)}" for value, name in movement[:3])
        findings.append(f"{region}两期均有记录的客户中，{detail}。")
    findings.append("客户采购动因尚缺独立证据。建议核对客户订单或销售跟进记录。")
    return findings, True


class RegisteredSalesStrategy(ABC):
    """The calculation verifier replays the registered method on the frozen bundle."""

    strategy_version = verifier_version = "v1"

    @abstractmethod
    def _findings(self, items):
        """Produce the entire bounded answer or an explicit coverage gap."""

    @staticmethod
    def _evidence_order(item):
        return item.evidence_id

    def _calculate(self, bundle):
        items = sorted(bundle.items, key=self._evidence_order)
        if len(items) > 256:
            lines, limited = (
                ["本次销售表超过单次可逐行引用的预算，请提供目标月份及其比较期的汇总表。"],
                True,
            )
            items = items[:1]
        else:
            try:
                lines, limited = self._findings(items)
            except SalesCoverageGap as exc:
                lines, limited = [str(exc)], True
        refs = tuple(item.evidence_id for item in items)
        formula = self.formula_id
        key = canonical_sha256([bundle.bundle_hash, self.question.model_dump(mode="json"), formula])
        result = CandidateCalculationV1(
            calculation_id=f"sales-{key[:24]}",
            formula_id=formula,
            input_evidence_ids=refs,
            result="\n\n".join(lines),
        )
        return result, limited

    def propose(self, analysis_input):
        calc, limited = self._calculate(analysis_input.evidence)
        budget = analysis_input.budget
        fits = (
            budget.max_claims >= 1
            and len(calc.result) <= 16_000
            and estimate_tokens(calc.result) <= budget.max_output_tokens
        )
        claims = (
            (
                CandidateClaimV1(
                    claim_id=f"claim-{calc.calculation_id}",
                    statement_kind="calculation",
                    text=calc.result,
                    scope=ClaimScopeV2(subject_refs=analysis_input.directive.subject_refs),
                    verification_mode="registered_calculation",
                    calculation_ref=calc.calculation_id,
                    evidence_ids=calc.input_evidence_ids,
                ),
            )
            if fits
            else ()
        )
        return AnalysisCandidateSetV1(
            candidate_set_id=f"candidates-{calc.calculation_id}",
            analysis_input_ref=ArtifactRef(
                artifact_id=analysis_input.analysis_input_id,
                revision=1,
                artifact_hash=analysis_input.analysis_input_hash,
            ),
            analysis_input_hash=analysis_input.analysis_input_hash,
            strategy_ref=AnalysisStrategyRefV1(
                strategy_id=self.strategy_id,
                strategy_version="v1",
                strategy_kind=self.strategy_kind,
                implementation_revision="v1",
            ),
            outcome=("ready_with_limitations" if limited else "ready")
            if fits
            else "budget_exceeded",
            claims=claims,
            calculations=(calc,) if fits else (),
            limitations=(
                (ATTACHMENT_SELECTED_RANGE_ONLY,)
                if len(analysis_input.evidence.items) > 256
                else ()
            )
            + (("SALES_REPORT_EVIDENCE_LIMITED",) if limited else ()),
            reason_codes=("SALES_REPORT_ANALYZED",) if fits else ("SALES_REPORT_BUDGET_EXCEEDED",),
            budget_usage=AnalysisBudgetUsageV1(
                required_claims=1,
                produced_claims=len(claims),
                required_comparison_cells=0,
                produced_comparison_cells=0,
                elapsed_ms=0,
            ),
        )

    def verify(self, calculation, evidence):
        expected, _ = self._calculate(evidence)
        supported = calculation == expected
        return CalculationVerificationDecisionV1(
            calculation_id=calculation.calculation_id,
            outcome="supported" if supported else "unsupported",
            reason_code="SALES_REPORT_RECOMPUTED" if supported else "SALES_REPORT_MISMATCH",
            verifier_id=self.verifier_id,
            verifier_version=self.verifier_version,
        )


class AttachmentSalesReportStrategy(RegisteredSalesStrategy):
    strategy_id = verifier_id = "attachment-sales-report"
    strategy_kind = "deterministic_sales_report"

    def __init__(self, question: AttachmentSalesQuestion):
        self.question = question
        self.formula_id = f"sales.{question.mode}.v1"

    def _findings(self, items):
        return _findings(self.question, items)
