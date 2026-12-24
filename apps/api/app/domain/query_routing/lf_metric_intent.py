"""Approved LF business meanings; no query IDs, SQL or execution choices."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
from typing import Literal

from app.domain.analytics.monthly_summary import SALES_METRICS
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
_TEXT_FRAGMENT = re.compile(
    r"[这那上下前后][一几]?(?:句|段(?!时间|时期|日子))|(?:以下|如下|下面|上面)(?:文字|内容|表述|原文)"
)
_TEXT_EDIT = re.compile(r"润色|改写|改得|写得|精简|翻译|翻成|修订|修改|调整措辞")
_REPORT_CONTEXT = re.compile(
    r"(?P<instruction>请|帮我|替我)?(?:提交|上交)|[要得需]交|赶(?!紧|快)|用于|用在|放进|放入|写入|写进|插入"
)


def _edits_fragment(clauses: list[str]) -> bool:
    return any(_TEXT_FRAGMENT.search(c) and _TEXT_EDIT.search(c) for c in clauses)


def _without_input_reports(clause: str, *, editing: bool = False) -> str:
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
        # A report deadline or destination can frame an inline editing task.
        # Explicit report instructions above still own their individual mentions.
        if editing and (context := _REPORT_CONTEXT.search(prefix)) and not context["instruction"]:
            return ""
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
    clauses = _REPORT_CLAUSES.split(text)
    editing = _edits_fragment(clauses)
    for clause in clauses:
        clause = _without_input_reports(clause, editing=editing)
        if not any(term in clause for term in _REPORT_TERMS) and not _REPORT_PURPOSE.search(clause):
            continue
        if _REPORT_NEGATION.search(clause):
            requested, declined = _report_granularities(selected), _report_granularities(clause)
            if requested and declined and set(requested).isdisjoint(declined):
                continue
            selected = ""
        elif (
            selected
            and re.fullmatch(
                r"(?:只|仅)(?:要|需要?|输出|生成|提供|看)?(?:一份)?(?:标准)?(?:报告|报表|月报)",
                clause,
            )
            and (not _report_granularities(clause) or "month" in _report_granularities(selected))
        ):
            # A delivery-only suffix does not replace the preceding report family or period.
            selected += "，" + clause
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
    clauses = _REPORT_CLAUSES.split(normalized)
    editing = _edits_fragment(clauses)
    if any(
        _without_input_reports(clause, editing=editing) != clause
        and not _REPORT_NEGATION.search(clause)
        for clause in clauses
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


_REPORT_PAUSE = re.compile(
    r"(?:不要|不允许|不准|禁止|别|不)(?:再)?"
    r"(?:(?:执行)?查询?(?:任何|销售|业务)?(?:库|数据库?)?|访问数据库|取数|执行|生成|制作)了?(?=[，。；,;！？!?]|$)"
    r"|(?:暂停|暂缓|取消(?:这项|这个)?|(?:确认|同意|批准)后再)(?:查|取数|执行|生成|任务)"
)
# These terms can veto a fixed template. They cannot choose a metric or grant access.
_REPORT_SUBSET = re.compile(
    r"(?:(?P<only>只|仅)(?:需要?|要|想|限于?)?|不要|不需要|不用|无需|排除|去掉|扣除|不含|不包含|禁止|别)"
    r"(?P<action>查询?|汇总|统计|计算|算|显示|展示|列出?|保留|输出|包含|包括|含|给(?:出|我)?|提供|关注|写|出|使用|用|放|分析|看)?"
    r"(?:一个指标|本月|当月|本期)?[的：:‘“]?"
)
_REPORT_SUBJECT = re.compile(r"订单|销售单|应付|营业额|营收|前[一二三四五六七八九十\d]+名")


def _restricted_sales_report(text: str) -> bool:
    for clause in _REPORT_CLAUSES.split(text):
        if re.search(r"(?:即可|就够了?|不需要)$", clause) and (
            named_metrics(clause) or _REPORT_SUBJECT.search(clause)
        ):
            return True
        limits = list(_REPORT_SUBSET.finditer(clause))
        for i, match in enumerate(limits):
            if clause.endswith(("不要", "不必", "不用", "无需", "不需要", "别"), 0, match.start()):
                continue
            end = limits[i + 1].start() if i + 1 < len(limits) else len(clause)
            selected = clause[match.end() : end]
            metrics = named_metrics(selected)
            if (
                selected
                and not metrics
                and not _REPORT_MENTION.search(selected)
                and (
                    match["action"] in {"统计", "计算", "汇总", "包括", "包含", "含"}
                    or match[0].startswith(("仅限", "扣除", "不含", "不包含", "排除"))
                    or match["action"] in {"用", "使用"}
                    and "数据" in selected
                )
            ):
                return True
            # A bare negation may govern an explanation or negate the restriction itself.
            if not match["action"] and not (
                _CATALOG_LABEL.match(selected) or _REPORT_SUBJECT.match(selected)
            ):
                continue
            if not metrics and not _REPORT_SUBJECT.search(selected):
                continue
            if (
                match["only"]
                and {key for _, key in metrics} == SALES_METRICS
                and re.fullmatch(r"[、和及与]*(?:[三3]项)?", _CATALOG_LABEL.sub("", selected))
            ):
                continue
            return True
    return False


# A destination can veto file delivery, but only a fully accounted-for request
# can bind metrics. Never remove unknown words (filters, arithmetic, negation).
_CHAT_DESTINATION = re.compile(
    r"(?:发送?|写|贴|放|列|显示|展示|呈现|输出|回复|回答)?(?:在|到|至)"
    r"(?:(?:当前|本次)?(?:聊天|对话)(?:窗口|框)?(?:中|里|内)?|这里|这儿)"
    r"|(?:聊天|对话)(?:中|里|内)(?:显示|展示|回复|回答|给出|列出?)"
)
_MONTHLY_BRIEF = re.compile("|".join((*_SALES_MONTHLY_REPORT_TERMS, "销售月度简报")))
_BRIEF_WORDS = re.compile(
    r"(?:不需要|无需|不用|不要|别)(?:生成|导出|创建)?文件(?=[，,。；;！!？?]|$)"
    r"|(?:每个?指标|每项|一项|各|分别|每项各)(?:占|写|列)?[一1]行"
    r"|麻烦|请|帮我|给我|给出|直接|就行|即可|就好|简短|简洁|简要|一份|一个|个|把|将"
    r"|只|仅|需要?|要|生成|制作|整理|写|出|做|看|显示|展示|提供|列出?|输出|回复|回答"
    r"|统计|汇总|合计|包括|包含|保留|指标|分别|以及|并|和|与|及|的"
    r"|[，,、。；;：:！!？?\s]"
)


def mentions_sales_monthly_report(query: str) -> bool:
    return bool(_MONTHLY_BRIEF.search("".join(query.split())))


def requests_inline_monthly_metrics(text: str) -> bool:
    return bool(mentions_sales_monthly_report(text) and _CHAT_DESTINATION.search(text))


def inline_monthly_metrics(remainder: str) -> tuple[str, ...]:
    """Preserve the explicit catalog order after the calendar has claimed its single month."""
    remainder, titles = _MONTHLY_BRIEF.subn(" ", remainder)
    remainder, destinations = _CHAT_DESTINATION.subn(" ", remainder)
    if titles != 1 or not destinations:
        return ()
    from app.domain.analytics.metric_registry import resolve_metric_alias

    metrics: list[str] = []
    for phrase in filter(None, _BRIEF_WORDS.split(remainder)):
        key = _METRIC_BY_LABEL.get(phrase) or resolve_metric_alias(phrase).resolved_id
        if not key or key not in SALES_METRICS or key in metrics:
            return ()
        metrics.append(key)
    return tuple(metrics)


def requests_lf_fixed_sales_monthly_report(query: str) -> bool:
    signal = classify_lf_report_intent(query, fixed_monthly_only=True)
    return signal.requested and signal.reason_code is None


def classify_lf_report_intent(
    query: str,
    *,
    logistics_reports_enabled: bool = False,
    fixed_monthly_only: bool = False,
) -> LfReportIntent:
    """Classify only the phase-one governed report surface.

    Logistics and broader business dimensions remain explicit unsupported
    outcomes so an incomplete phrase can never fall through to sales V1.
    """

    requested_text = _report_request_text(query)
    normalized = "".join(_DOCUMENT_NAME.sub("", query).split()).lower()
    # A chat-only request which failed binding must never fall back to the
    # fixed report, including when inline sales analysis is unavailable.
    if requests_inline_monthly_metrics(normalized) and requested_text:
        return LfReportIntent(
            requested=True,
            reason_code="LF_EXECUTION_DEFERRED"
            if _REPORT_PAUSE.search(normalized)
            else "REPORT_FOCUS_BINDING_REQUIRED",
        )
    if not requested_text:
        return LfReportIntent(
            requested=False,
            reason_code="REPORT_DELIVERY_DECLINED" if _REPORT_NEGATION.search(normalized) else None,
        )
    if fixed_monthly_only and not any(
        term in requested_text for term in _SALES_MONTHLY_REPORT_TERMS
    ):
        return LfReportIntent(requested=False)
    if "销售" in normalized:
        # time_model imports analysis_binding, which imports this metric catalog.
        from app.domain.analytics.time_model import limits_monthly_report_period

        if _REPORT_PAUSE.search(normalized):
            return LfReportIntent(requested=True, reason_code="LF_EXECUTION_DEFERRED")
        if "month" in _report_granularities(requested_text) and limits_monthly_report_period(
            normalized, fixed_monthly_only=fixed_monthly_only
        ):
            return LfReportIntent(requested=True, reason_code="REPORT_GRANULARITY_NOT_SUPPORTED")
        if _restricted_sales_report(normalized):
            return LfReportIntent(requested=True, reason_code="REPORT_FOCUS_BINDING_REQUIRED")
    work = explicit_report_work_intent(normalized, delivery="report")
    if work.fixed_template_rejection:
        return LfReportIntent(requested=True, reason_code=work.fixed_template_rejection)
    logistics_requested = any(term in normalized for term in ("物流", "logistics"))
    unsupported_scope_terms = tuple(
        term for term in _UNSUPPORTED_REPORT_SCOPE_TERMS if term not in {"物流", "logistics"}
    )
    # The verb ending in “生成” and a period starting with “本” do not name a cost field.
    scope_text = re.sub(r"生成(?=本[年月周日季期])", " ", normalized)
    if (
        any(term in scope_text for term in unsupported_scope_terms)
        or logistics_requested
        and not logistics_reports_enabled
        or "销售" in normalized
        and any(term in normalized for term in (*_BLOCKED, "履约"))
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


def metric_candidate_id(value: str, phrase: str | None) -> str:
    """Only an exact source label denotes its catalog ID. This does not approve a metric."""
    return _METRIC_BY_LABEL.get(value, value) if value == phrase else value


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


def corroborates_metric(
    text: str, metric: str, *, source: Literal["explicit", "inherited", "candidate"]
) -> bool:
    """Check a proposed, directly named or already bound measure against all mentions."""
    from app.domain.analytics.metric_registry import mentioned_metric_candidates

    # Check the full requirement against the unfiltered catalog. Removing denied
    # options must never make an ambiguous alias unique.
    mentions = mentioned_metric_candidates(text)
    if any(
        metric not in group or (len(group) != 1 and source != "inherited") for group in mentions
    ):
        return False
    text = "".join(text.split())
    if metric == "sales_order_count" and _COUNT_CONFLICT.search(text):
        return False
    if metric in _MEASURE_BASIS:
        # A catalog name or an inherited binding cannot hide a second measure.
        if _conflicting_sales_measure(text, metric):
            return False
        if source == "candidate" and len(_MEASURE_BASIS[metric].findall(text)) > 1:
            return False
    evidence = {metric} if mentions or source != "candidate" else set()
    if source == "candidate" and metric in {"sales_order_count", "shipment_count"}:
        families = {
            key
            for noun, key in (("销售订单", "sales_order_count"), ("运单", "shipment_count"))
            if noun in text
        }
        if families != {metric} or (metric == "sales_order_count" and not _count_dimension(text)):
            return False
        evidence.add(metric)
    # Unregistered wording still needs an independent measure distinction.
    # These signals can only veto a sourced proposal, never select a metric.
    if re.search(r"营收|卖[^，。；、]{0,8}(?:元|钱)", text):
        evidence.add("sales_amount_total")
    if "应付" in text:
        evidence.add("sales_actual_payable_total")
    if re.search(r"(?:出库|配送)[^，。；、]{0,8}(?:吨|量)", text):
        evidence.add("delivery_quantity_total")
    return evidence == {metric}


def comparison_condition_text(text: str) -> str:
    """Ignore only a complete, standalone opt-out from a detail display."""
    return re.sub(
        r"(?:^|(?<=[，,。；;！？!?]))\s*(?:不要|不需要|不用|无需|别|不)"
        r"(?:列出?|展示|显示|给出?|输出)?(?:明细|列表|表格)(?=\s*(?:[，,。；;！？!?]|$))",
        lambda m: " " * len(m[0]),
        text,
    )


@dataclass(frozen=True, slots=True)
class SalesMeasureEvidence:
    metric_id: str
    phrase: str | None = None

    def agrees(self, label: str | None, quote: str | None, query: str) -> bool:
        if self.phrase is None:
            from app.domain.analytics.metric_registry import mentioned_metric_ids

            # A direct binding needs no repeated evidence, but a supplied
            # quotation must belong to this request and identify its measure.
            if label is None:
                return quote is None
            if _METRIC_BY_LABEL.get(label) != self.metric_id:
                return False
            if quote is None:
                return True
            if quote not in query:
                return False
            registered = mentioned_metric_ids(quote)
            if registered is None:
                return False
            return (
                registered == {self.metric_id}
                if registered
                else _measure_basis(quote, self.metric_id)
            )
        if not quote or query.count(quote) != 1 or _METRIC_BY_LABEL.get(label) != self.metric_id:
            return False
        if quote in self.phrase:
            return _measure_basis(quote, self.metric_id)
        if self.metric_id != "sales_order_count" or query.count(self.phrase) != 1:
            return False
        # Locate the count expression once in the source. An offset may cut a
        # modifier, but neither span may cut the noun or include a qualifier.
        matches = list(_COUNTED_ORDER.finditer(query))
        if len(matches) != 1:
            return False
        anchor = matches[0]
        for fragment in (self.phrase, quote):
            start = query.index(fragment)
            if not (
                anchor.start() <= start <= anchor.start("noun")
                and anchor.end("noun") <= start + len(fragment) <= anchor.end()
            ):
                return False
        return True


_ORDER_NOUN = r"销售(?:订)?单"
_COUNT_QUESTION = r"(?:多少|几)"
_COUNT_CLASSIFIER = rf"{_COUNT_QUESTION}\s*[张笔单]"
_COUNT_SUFFIX = r"(?:的\s*)?(?:数量|数目|总数|总?[笔单]数)"
# A count quote cannot authorize a status subset, another unit or a regrouping
# elsewhere in the request, even if the two model judgments agree.
_COUNT_CONFLICT = re.compile(
    r"退款|退货|退单|撤单|作废|锁定|总价|总额|付款|(?:合并|拆分)后"
    rf"|{_COUNT_QUESTION}[千亿万]?[元钱吨家位名]"
    rf"|(?:不要|不用|无需|不需要|别)(?:看|查|算|统计)?{_COUNT_SUFFIX}"
)
_COUNT_MODIFIER = rf"(?:(?:一共|总共|共)\s*)?(?:有\s*)?{_COUNT_CLASSIFIER}"
_COUNTED_ORDER = re.compile(
    rf"(?:{_COUNT_MODIFIER}\s*)?(?P<noun>{_ORDER_NOUN})(?:\s*(?:{_COUNT_SUFFIX}|{_COUNT_MODIFIER}))?"
)


def _count_dimension(text: str) -> bool:
    from app.domain.query_routing.analysis_binding import has_order_count_limit

    return has_order_count_limit(text) or bool(
        re.search(rf"{_COUNT_CLASSIFIER}|(?:订单|销售单)\s*{_COUNT_SUFFIX}|单量", text)
    )


_MEASURE_BASIS = {
    "sales_order_count": re.compile(
        rf"{_ORDER_NOUN}(?![价据位品项])|销售[^，。；、]{{0,12}}{_COUNT_QUESTION}[张笔]?单"
    ),
    "sales_actual_payable_total": re.compile(r"(?:应|该|须|需)(?:当|要)?支?付"),
    "sales_amount_total": re.compile(r"销售款(?:额)?|(?:售出|卖)[^，。；、]{0,8}(?:元|钱)"),
}


def _measure_basis(phrase: str, metric: str) -> bool:
    """An independent reading must still identify the quantity in the actual wording."""
    text = "".join(phrase.split())
    return metric in _MEASURE_BASIS and len(_MEASURE_BASIS[metric].findall(text)) == 1


def _conflicting_sales_measure(text: str, metric: str) -> bool:
    if re.search(r"实收|实付|应收|收款|回款|已付|单价|税后|税前", text):
        return True
    return any(
        pattern.search(text)
        for other, pattern in _MEASURE_BASIS.items()
        if other != metric and (other != "sales_order_count" or _count_dimension(text))
    )


def metric_condition_text(goal, text: str) -> str:
    """Project only display clauses. Source checks always use the unmodified request."""
    if goal.goal_type == "business.comparison":
        return comparison_condition_text(text)
    if goal.analysis_answer and goal.analysis_answer.presentation == "monthly_only":
        from app.domain.query_routing.analysis_binding import without_monthly_display

        return without_monthly_display(text)
    return text


def _measure_text(goal, text: str, metric: str) -> str:
    if goal.goal_type == "business.comparison" and metric in {
        "sales_amount_total",
        "sales_actual_payable_total",
    }:
        from app.domain.query_routing.attachment_order_question import mask_change_amount

        return mask_change_amount(text)
    return text


def reviewable_sales_measure(goal, query: str) -> SalesMeasureEvidence | None:
    """Only an already source-checked, unresolved metric may spend the spare review."""
    from app.domain.analytics.metric_registry import mentioned_metric_candidates
    from app.domain.query_routing.attachment_order_question import has_explicit_population_limit

    metrics = [c for c in goal.per_goal_constraints if c.kind == "metric"]
    span = goal.requirement_span
    if len(metrics) != 1 or not metrics[0].span:
        return None
    item = metrics[0]
    text = _measure_text(goal, metric_condition_text(goal, query), item.value_candidate)
    if (
        goal.analysis_followup
        or goal.metric_alternatives
        or goal.recent_business_review
        or query[: span.start].strip()
        or query[span.end :].strip(" \t\n\r。！？!?")
        or analytical_metric_status(text) != "unconfirmed"
        or _METRIC_UNCONFIRMED.search(query)
        or mentioned_metric_candidates(text)
        or any(t in text for t in _LOOKUP_PROJECTION_TERMS)
        or has_explicit_population_limit(text)
    ):
        return None
    if not _measure_basis(text, item.value_candidate):
        return None
    if item.value_candidate == "sales_order_count" and not _count_dimension(text):
        return None
    phrase = query[item.span.start : item.span.end]
    if not _measure_basis(phrase, item.value_candidate) or not corroborates_metric(
        text, item.value_candidate, source="explicit"
    ):
        return None
    return SalesMeasureEvidence(item.value_candidate, phrase)


def approved_goal_metric(
    goal, query: str, *, reviewed_metric: SalesMeasureEvidence | None = None
) -> str | None:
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
    phrases = []
    for item in goal.per_goal_constraints:
        if item.kind != "metric":
            continue
        source = item.span
        if not source or not span.start <= source.start < source.end <= span.end:
            raise LfAnalyticsRequestRejected("LF_ANALYTICS_METRIC_SOURCE_INVALID")
        phrase = query[source.start : source.end]
        if not phrase.strip() or hashlib.sha256(phrase.encode()).hexdigest() != source.text_sha256:
            raise LfAnalyticsRequestRejected("LF_ANALYTICS_METRIC_SOURCE_INVALID")
        phrases.append(phrase)
        proposed.add(metric_candidate_id(item.value_candidate, phrase))
    if len(proposed) > 1 or not proposed.issubset(LF_METRIC_IDS):
        raise LfAnalyticsRequestRejected()
    original = metric_condition_text(goal, original)
    selected = select_lf_metric_intent(original)
    if selected:
        if proposed and selected.metric_id not in proposed:
            raise LfAnalyticsRequestRejected("LF_ANALYTICS_METRIC_CONFLICT")
        metric = selected.metric_id
    elif phrases and analytical_metric_status(original) == "unconfirmed":
        metric = next(iter(proposed))
    else:
        return None
    text = _measure_text(goal, original, metric)
    if selected:
        return metric if corroborates_metric(text, metric, source="explicit") else None
    if corroborates_metric(text, metric, source="candidate"):
        # A phrase quoting only the masked calculation cannot serve as the measure.
        if text != original and not all(
            corroborates_metric(_measure_text(goal, phrase, metric), metric, source="candidate")
            for phrase in phrases
        ):
            return None
        return metric
    if reviewed_metric and reviewed_metric == reviewable_sales_measure(goal, query):
        return metric
    return None
