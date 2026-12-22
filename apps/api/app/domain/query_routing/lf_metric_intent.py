"""Approved LF business meanings; no query IDs, SQL or execution choices."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
from typing import Literal

from app.domain.db.slots import extract_order_identifiers
from app.domain.query_routing.report_work_intent import explicit_report_work_intent


class LfAnalyticsRequestRejected(ValueError):
    def __init__(self, code: str = "LF_ANALYTICS_METRIC_NOT_APPROVED") -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class LfMetricIntent:
    metric_id: str
    subject_ref: str
    trend_requested: bool
    comparison_requested: bool


@dataclass(frozen=True, slots=True)
class LfReportIntent:
    """Deterministic report-family signal; it grants no report scope."""

    requested: bool
    family: Literal["sales_standard_v1", "logistics_standard_v1"] | None = None
    granularity: Literal["day", "week", "month"] | None = None
    reason_code: str | None = None


_APPROVED = (
    (("实际应付金额", "实际应付"), "sales_actual_payable_total"),
    (("销售订单数", "订单数量"), "sales_order_count"),
    (("销售总额", "销售额"), "sales_amount_total"),
    (
        ("实际出库吨数", "实际出库量", "配送吨数"),
        "delivery_quantity_total",
    ),
    (("物流运单数", "运单数"), "shipment_count"),
)
_BLOCKED = (
    "销量",
    "销售数量",
    "物流成本",
    "履约率",
    "未履约量",
    "销售配送差异",
    "贡献度",
    "价量分解",
)
_COMPARISON_TERMS = (
    "对比",
    "比较",
    "相比",
    "环比",
    "增幅",
    "增长率",
    "compare",
)
_ANALYTICS_ACTION_TERMS = (
    "统计",
    "汇总",
    "趋势",
    "同比",
    "环比",
    "平均",
    "排名",
    "分布",
    "占比",
    "变化",
    "按月",
    "月度",
    "按季度",
    "按年",
    "aggregate",
    "trend",
    "average",
    "ranking",
    "summarize",
)
_LOOKUP_PROJECTION_TERMS = (
    "记录",
    "明细",
    "详情",
    "record",
    "detail",
)
_SALES_MONTHLY_REPORT_TERMS = ("销售月报", "销售月度报告", "销售月份报告")
_REPORT_TERMS = (
    "报告",
    "报表",
    "简报",
    "日报",
    "周报",
    "月报",
    "季报",
    "半年报",
    "年报",
    "dailyreport",
    "weeklyreport",
    "monthlyreport",
)
_SALES_REPORT_TERMS = ("销售", "sales")
_UNSUPPORTED_REPORT_SCOPE_TERMS = (
    "物流",
    "成本",
    "客户",
    "产品",
    "地区",
    "区域",
    "logistics",
    "cost",
    "customer",
    "product",
    "region",
)
_UNSUPPORTED_REPORT_PERIOD_TERMS = (
    "季度",
    "季报",
    "半年",
    "半年度",
    "年度",
    "年报",
    "quarter",
    "annual",
    "yearly",
)
_REPORT_GRANULARITY_TERMS = {
    "day": ("日报", "dailyreport"),
    "week": ("周报", "weeklyreport"),
    "month": ("月报", "月度报告", "月份报告", "monthlyreport"),
}

_REPORT_NEGATION = re.compile(
    r"(?:(?:不要|不用|无需|不需要|别)(?:再)?(?:生成|制作|输出|导出)|不生成|不做|不出)"
    r"[^，。；,;！!？?]*(?:报告|报表|简报|[日周月季年]报|半年报)"
    r"|(?:不要|不用|无需|不需要|别).{0,8}(?:报告|报表|简报|[日周月季年]报|半年报)"
)
_REPORT_PURPOSE = re.compile(
    r"(?:用于|用来|给|供|准备|拿去).{0,18}(?:经营会|管理层|董事会|汇报|例会)"
)
_DOCUMENT_NAME = re.compile(r"《[^》]*》|[^\s，。；,;]*\.(?:docx?|pdf|xlsx?|pptx?)", re.I)
# In “本月报告中”, the source word is 报告, not the overlapping 月报.
_REPORT_MENTION = re.compile("(?:" + "|".join(map(re.escape, _REPORT_TERMS)) + r")(?![告表])")
_REPORT_CLAUSES = re.compile(r"[，。；,;！!？?]|但(?:是)?|而是|改为")
_REPORT_ROLE = re.compile(
    r"(?P<output>生成|导出|制作|输出|撰写|编制|编写|整理成|(?:给我|出|做|写)一份)"
    r"|根据|依据|参照|查阅|阅读|解读|引用|提取|摘录|核对|下面是|以下是"
)
_REPORT_FIELD = re.compile(
    r"中|里|内|《|》|期|写的|的(?:结论|正文|标题|摘要|作者)|(?:的)?(?:发布|印发|出具)?(?:日期|时间)"
)


def _without_input_reports(clause: str) -> str:
    """Resolve each mention locally, so reading a weekly report can produce a monthly one."""

    def strip_source(match: re.Match[str]) -> str:
        prefix = clause[max(0, match.start() - 20) : match.start()]
        roles = list(_REPORT_ROLE.finditer(prefix))
        if roles:
            return match.group() if roles[-1].lastgroup == "output" else ""
        if re.search(r"(?:请|要|需)在", prefix) and re.match(
            r"(?:中|里|内)(?:列出|展示|注明)", clause[match.end() :]
        ):
            return match.group()
        return "" if _REPORT_FIELD.match(clause, match.end()) else match.group()

    return _REPORT_MENTION.sub(strip_source, clause)


def _report_granularities(text: str) -> tuple[str, ...]:
    return tuple(
        period
        for period, terms in _REPORT_GRANULARITY_TERMS.items()
        if any(term in text for term in terms)
    )


def _report_request_text(query: str) -> str:
    """Ignore source titles and resolve explicit report instructions by clause."""

    def source_or_output(match: re.Match[str]) -> str:
        name = match.group()
        if name.startswith("《"):
            return "《》"
        # A requested output filename is an instruction; an input filename is opaque.
        return name if re.match(r"(?:请)?(?:帮我)?(?:生成|导出|制作|输出)", name) else ""

    selected = ""
    # A report being read, a report field and an output report can coexist.
    # Keep quoted titles opaque even when they contain clause punctuation.
    text = "".join(_DOCUMENT_NAME.sub(source_or_output, query).split()).lower()
    for clause in _REPORT_CLAUSES.split(text):
        clause = _without_input_reports(clause)
        if not any(term in clause for term in _REPORT_TERMS) and not _REPORT_PURPOSE.search(clause):
            continue
        if _REPORT_NEGATION.search(clause):
            requested, declined = _report_granularities(selected), _report_granularities(clause)
            if requested and declined and set(requested).isdisjoint(declined):
                continue
            selected = ""
        else:
            selected = clause
    return selected


def report_response_mode(query: str) -> Literal["report_only", "analysis_and_report"]:
    """Select existing delivery modes without granting any data capability."""
    text = _report_request_text(query)
    return (
        "report_only"
        if re.search(
            r"(?:只|仅)(?:要|需|生成|输出|给我|提供)?[^，。；,;]{0,16}(?:报告|报表|[日周月季年]报)",
            text,
        )
        or re.search(r"(?:不需要|不要|不用)(?:再)?(?:解释|分析正文|文字说明)", query)
        else "analysis_and_report"
    )


_METRIC_UNCONFIRMED = re.compile(r"(?:指标|统计口径)(?:尚未|还未|没有|未)(?:确认|确定|选定)")


def analytical_metric_status(query: str) -> Literal["unconfirmed", "unapproved"] | None:
    """Status of an analytical request; this never substitutes a business metric."""
    normalized = "".join(query.split())
    if _METRIC_UNCONFIRMED.search(query):
        return "unconfirmed"
    if any(term in normalized for term in _BLOCKED):
        return "unapproved"
    if not any(alias in normalized for aliases, _ in _APPROVED for alias in aliases):
        return "unconfirmed"
    return None


def is_metric_only_reply(query: str) -> bool:
    # Only a bare catalog label is deterministic; richer replies retain semantic planning.
    return query.strip(" \t\r\n。！？!?，,") in {
        alias for aliases, _ in _APPROVED for alias in aliases
    }


def select_lf_metric_intent(query: str) -> LfMetricIntent | None:
    normalized = "".join(query.split()).lower()
    if not normalized:
        return None
    # Metric labels are also ordinary document/table columns.  A request such
    # as "查询订单记录，输出销售总额" is a row projection, not a governed
    # aggregate-metric request.  Let semantic routing keep it on the lookup or
    # explicitly selected knowledge path unless the user separately asks for
    # an analytical operation.
    if any(
        _without_input_reports(clause) != clause and not _REPORT_NEGATION.search(clause)
        for clause in _REPORT_CLAUSES.split(normalized)
    ):
        return None
    if extract_order_identifiers(query) or (
        any(term in normalized for term in _LOOKUP_PROJECTION_TERMS)
        and not any(term in normalized for term in _ANALYTICS_ACTION_TERMS)
    ):
        return None
    if any(term in normalized for term in _BLOCKED):
        raise LfAnalyticsRequestRejected()
    matches = tuple(
        metric_id
        for aliases, metric_id in _APPROVED
        if any(alias in normalized for alias in aliases)
    )
    if len(matches) != 1 or any(term in normalized for term in ("报告", "报表")):
        return None
    metric_id = matches[0]
    is_sales = metric_id.startswith("sales_")
    trend = any(term in normalized for term in ("趋势", "按月", "月度"))
    comparison_requested = (
        is_lf_two_month_comparison_request(normalized)
        or calendar_half_comparison_year(normalized) is not None
    )
    return LfMetricIntent(
        metric_id=metric_id,
        subject_ref="sales_order" if is_sales else "logistics_shipment",
        trend_requested=trend,
        comparison_requested=comparison_requested,
    )


def is_lf_two_month_comparison_request(query: str) -> bool:
    normalized = "".join(query.split()).lower()
    return any(term in normalized for term in _COMPARISON_TERMS)


def calendar_half_comparison_year(query: str) -> int | None:
    """Only an explicit same-year H1/H2 pair; never infer a missing year."""
    text = "".join(query.split()).lower()
    years = set(re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)年?", text))
    if len(years) == 1 and "上半年" in text and "下半年" in text:
        return int(next(iter(years)))
    return None


def file_generation_forbidden(query: str) -> bool:
    """An explicit refusal constrains effects, regardless of model tool arguments."""
    chat_only = r"(?:只|仅)(?:需要|需|要)?在(?:当前|本次)?(?:聊天|对话)(?:中|里|内|窗口中)?(?:展示|显示|呈现|回答|输出)"
    text = re.sub(r"\s+", "", query)
    # A negated chat-only requirement permits an explicit file request.
    text = re.sub(r"(?:不要|不用|无需|不需要|别|禁止|不)" + chat_only, "", text)
    if re.search(chat_only, text):
        return True
    return bool(
        re.search(
            r"(?:不要|不用|无需|不需要|别|禁止|不)(?:再|另外|额外|给我|帮我|为我|任何|新|的|\s)*(?:(?:生成|导出|创建|制作|输出)(?:任何|新|的|\s)*)?(?:文件|excel|xlsx|工作簿)",
            query,
            re.IGNORECASE,
        )
    )


def lf_chat_total_only(query: str) -> bool:
    text = "".join(query.split()).lower()
    target = r"(?:只要|只看|仅需|仅要|只需|仅看|仅返回|只返回)(?:本期|当前|期间|本月|本年|全年|的)*(?:总额|总数|合计|汇总值)"
    text = re.sub(r"(?:不要|不用|不需要|无需|别)" + target, "", text)
    return bool(re.search(target, text))


def lf_chat_concise_answer(query: str) -> bool:
    text = "".join(query.split()).lower()
    text = re.sub(r"(?:不要|不用|无需|不需要|别)(?:只用|只要|用)?(?:一句话|简短回答)", "", text)
    return lf_chat_total_only(text) or any(term in text for term in ("一句话", "简短回答"))


def lf_chat_output_shapes(query: str) -> tuple[str, ...]:
    """Presentation intent only; never changes the metric, time or data scope."""
    text = "".join(query.split()).lower()
    if lf_chat_concise_answer(query):
        return ("answer",)
    analysis = any(
        term in text
        for term in (
            "分析",
            "情况",
            "表现",
            "怎么样",
            "趋势",
            "按月",
            "月度",
            "为什么",
            "原因",
            "对比",
            "比较",
            "环比",
            "变化",
            "同比",
            "分布",
            "占比",
        )
    )
    no_table = bool(
        re.search(
            r"(?:不要|不用|无需|不需要|别|不生成|不做|不出).{0,6}(?:表格|数据表|列表)|(?:无表格|纯文字|仅文字|只用文字)",
            text,
        )
    )
    table = not no_table and (
        analysis
        or any(
            term in text
            for term in (
                "表格",
                "明细",
                "列表",
                "每月",
                "每个月",
                "逐月",
                "各月",
            )
        )
    )
    chart = (
        table and analysis and not any(term in text for term in ("不要图", "不用图", "不需要图"))
    )
    return ("answer",) + (("table",) if table else ()) + (("chart",) if chart else ())


def requests_lf_fixed_sales_monthly_report(query: str) -> bool:
    normalized = "".join(query.split()).lower()
    requested_text = _report_request_text(query)
    if not requested_text or any(term in normalized for term in _BLOCKED):
        return False
    if any(term in normalized for term in ("物流", "履约", "成本", "客户", "产品")):
        return False
    if not any(term in requested_text for term in _SALES_MONTHLY_REPORT_TERMS):
        return False
    return (
        explicit_report_work_intent(_DOCUMENT_NAME.sub("", query), delivery="report").work_mode
        == "standard"
    )


def classify_lf_report_intent(
    query: str,
    *,
    logistics_reports_enabled: bool = False,
) -> LfReportIntent:
    """Classify only the phase-one governed report surface.

    Logistics and broader business dimensions remain explicit unsupported
    outcomes so an incomplete phrase can never fall through to sales V1.
    """

    requested_text = _report_request_text(query)
    normalized = "".join(_DOCUMENT_NAME.sub("", query).split()).lower()
    if not requested_text:
        return LfReportIntent(
            requested=False,
            reason_code="REPORT_DELIVERY_DECLINED" if _REPORT_NEGATION.search(normalized) else None,
        )
    work = explicit_report_work_intent(normalized, delivery="report")
    if work.fixed_template_rejection:
        return LfReportIntent(requested=True, reason_code=work.fixed_template_rejection)
    logistics_requested = any(term in normalized for term in ("物流", "logistics"))
    unsupported_scope_terms = tuple(
        term for term in _UNSUPPORTED_REPORT_SCOPE_TERMS if term not in {"物流", "logistics"}
    )
    if any(term in normalized for term in unsupported_scope_terms) or (
        logistics_requested and not logistics_reports_enabled
    ):
        return LfReportIntent(
            requested=True,
            reason_code="REPORT_FAMILY_NOT_SUPPORTED",
        )
    if any(term in normalized for term in _UNSUPPORTED_REPORT_PERIOD_TERMS):
        return LfReportIntent(
            requested=True,
            family="sales_standard_v1"
            if any(term in normalized for term in _SALES_REPORT_TERMS)
            else None,
            reason_code="REPORT_GRANULARITY_NOT_SUPPORTED",
        )
    granularities = _report_granularities(requested_text)
    if len(granularities) > 1:
        return LfReportIntent(
            requested=True,
            reason_code="REPORT_GRANULARITY_AMBIGUOUS",
        )
    return LfReportIntent(
        requested=True,
        family=(
            "logistics_standard_v1"
            if logistics_requested
            else "sales_standard_v1"
            if any(term in normalized for term in _SALES_REPORT_TERMS)
            else None
        ),
        granularity=granularities[0] if granularities else None,
    )


LF_METRIC_IDS = frozenset(key for _, key in _APPROVED)
_METRIC_BY_LABEL = {name: key for names, key in _APPROVED for name in names}


_CATALOG_LABEL = re.compile(
    "|".join(map(re.escape, sorted(_METRIC_BY_LABEL, key=len, reverse=True)))
)
_OPTION_DIGIT = r"[0-9０-９零〇一二三四五六七八九十]"
OPTION_POSITION = re.compile(
    rf"第\s*({_OPTION_DIGIT}+)(?!{_OPTION_DIGIT}|\s*[季年月周天])"
    rf"|({_OPTION_DIGIT}+)(?=\s*[项个号])(?!\s*个[月季周])"
)


def named_metrics(text: str) -> tuple[tuple[str, str], ...]:
    return tuple((m[0], _METRIC_BY_LABEL[m[0]]) for m in _CATALOG_LABEL.finditer(text))


def changes_metric_choice_scope(text: str) -> bool:
    """Selection cannot introduce another operation, document, or record request."""
    normalized = "".join(text.split()).lower()
    return bool(
        classify_lf_report_intent(text).requested
        or extract_order_identifiers(text)
        or is_lf_two_month_comparison_request(text)
        or any(term in normalized for term in _LOOKUP_PROJECTION_TERMS)
        or any(
            term in normalized
            for term in _ANALYTICS_ACTION_TERMS
            if term not in {"统计", "汇总", "月度", "按月", "aggregate", "summarize"}
        )
    )


def has_unbound_position(text: str) -> bool:
    return bool(
        OPTION_POSITION.search(text) or re.fullmatch(_OPTION_DIGIT + "+", text.strip(" 。！!？?"))
    )


def mask_bound_metric(text: str, metric_id: str) -> str:
    """Keep the calendar parser independent of the position of the approved measure."""
    for label, key in _METRIC_BY_LABEL.items():
        if key == metric_id and label in text:
            text = re.sub(r"(?:的\s*)?" + re.escape(label), " ", text)
    return text


def lf_metric_choices() -> str:
    return "、".join(f"{names[0]}={key}" for names, key in _APPROVED)


def approved_goal_metric(goal, query: str) -> str | None:
    """Only a local, source-backed proposal may resolve an unfamiliar metric phrase."""
    span = goal.requirement_span
    original = query[span.start : span.end]
    if (
        goal.entity_mentions
        or goal.subject_mentions
        or extract_order_identifiers(original)
        or any(s.slot_type in {"business_identifier", "entity"} for s in goal.slot_candidates)
        or any(c.kind in {"business_identifier", "entity"} for c in goal.per_goal_constraints)
    ):
        raise LfAnalyticsRequestRejected("LF_ANALYTICS_SCOPE_UNSUPPORTED")
    if _METRIC_UNCONFIRMED.search(original):
        return None
    proposed = {s.value for s in goal.slot_candidates if s.slot_type == "metric"}
    anchored = False
    for item in goal.per_goal_constraints:
        if item.kind != "metric":
            continue
        source = item.span
        if not source or not span.start <= source.start < source.end <= span.end:
            raise LfAnalyticsRequestRejected("LF_ANALYTICS_METRIC_SOURCE_INVALID")
        phrase = query[source.start : source.end]
        if not phrase.strip() or hashlib.sha256(phrase.encode()).hexdigest() != source.text_sha256:
            raise LfAnalyticsRequestRejected("LF_ANALYTICS_METRIC_SOURCE_INVALID")
        anchored = True
        # A verbatim catalog label is independently resolvable. Never translate an
        # ungrounded label, or accept it in the signed binding instead of an ID.
        value = item.value_candidate
        proposed.add(_METRIC_BY_LABEL.get(value, value) if value == phrase else value)
    if len(proposed) > 1 or not proposed.issubset(LF_METRIC_IDS):
        raise LfAnalyticsRequestRejected()
    selected = select_lf_metric_intent(original)
    if selected:
        if proposed and selected.metric_id not in proposed:
            raise LfAnalyticsRequestRejected("LF_ANALYTICS_METRIC_CONFLICT")
        return selected.metric_id
    if not anchored or analytical_metric_status(original) != "unconfirmed":
        return None
    metric = next(iter(proposed))
    # A quantity expression proves neither which document nor which ledger to count.
    # Require a unique document family in the source, even for high-confidence spans.
    if metric in {"sales_order_count", "shipment_count"}:
        families = {
            key
            for noun, key in (("销售订单", "sales_order_count"), ("运单", "shipment_count"))
            if noun in original
        }
        if families != {metric}:
            return None
    return metric
