"""Deterministic Context Resolution for the P1/P3 chat pipeline."""

from __future__ import annotations

import re
from typing import Literal

from app.domain.analytics.time_model import (
    contains_relative_period_expression,
    replace_calendar_period_reply,
)
from app.domain.query_routing.lf_metric_intent import (
    LfAnalyticsRequestRejected,
    analytical_metric_status,
    file_generation_forbidden,
    is_metric_only_reply,
    select_lf_metric_intent,
)
from app.domain.context.models import ContextResolution
from app.domain.context.query_plan import has_explicit_referent
from app.schemas.chat import ChatTurn

_VERIFY_RE = re.compile(
    r"(?:你确定吗|确定吗|真的吗|是这样吗|没错吧|对吗|"
    r"你答(?:得|的)?准确吗|答案(?:准确|正确)吗|这个答案(?:准确|正确)吗)[？?]?$"
)
_CORRECTION_PREFIX_RE = re.compile(
    r"^(?:不是[，, ]?|我说的是|我是说|纠正一下[：:，, ]?|你说错了[，, ]?|搞错了|"
    r"答案(?:不正确|不对|不准确)|回答(?:不正确|不对|不准确))[，, ]?"
)
_REPLACEMENT_RE = re.compile(
    r"^(?:我说的是|我是说|换成|改成|改为|纠正一下[：:，, ]?)(?P<target>.+?)[。！？?]*$"
)
_CONTRAST_RE = re.compile(r"^不是(?P<old>.+?)[，,]\s*(?:而)?是(?P<target>.+?)[。！？?]*$")
_YEAR_FOLLOWUP_RE = re.compile(r"^(?:那|那么)?(?P<target>\d{4}\s*年)(?:呢)?[。！？?]*$")
_PRESENTATION_TARGET_RE = re.compile(
    r"(?:(?:用|只用)\s*)?(?:表格|列表|编号步骤|流程图|图示|公式|纯文字|普通文字|文字|Markdown|一句话)"
    r"(?=$|[，,；;。\s])",
    re.IGNORECASE,
)
_LENGTH_FOLLOWUP_RE = re.compile(
    r"^(?:请)?(?:再|更)?(?:简短|简洁|精简|详细)(?:一?点|一些)"
    r"(?:[，,]\s*(?:只用|仅用)(?:纯)?文字)?[。！？!?]*$",
)
# Surface text substitution only; executable time values still belong to the time guard.
_EXPLICIT_YEAR_RE = re.compile(r"(?<![A-Za-z0-9])\d{4}\s*年")
_YEAR_TERM_RE = re.compile(r"(?<![A-Za-z0-9])(?:\d{4}\s*年|今年|本年|去年|前年)")
_BARE_SUBJECT_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9（）()·\- ]{2,80}")
_SUBJECT_QUESTION_RE = re.compile(
    r"^(?P<entity>[\u4e00-\u9fffA-Za-z0-9（）()·\- ]{2,80}?)(?:的|是什么|是谁|何时|什么时候)"
)
_RELATIVE_SUBJECT_RE = re.compile(r"(?:母公司|子公司|分公司|总部|它|它们|这家公司|那家公司)")
_SUBJECT_JOIN_RE = re.compile(r"[、，,；;]|和|与|以及|分别|比较")
_COMPANY_TOPIC_RE = re.compile(
    r"^(?:请问|请介绍一下|介绍一下|介绍)?(?P<company>[一-龥A-Za-z0-9（）()· -]{2,76}?(?:公司|集团))"
    r"(?:是做什么的|主要做什么|的主营业务是什么|的基本情况|的业务范围是什么)?[。！？? ]*$"
)
_COMPANY_REFERENCE_RE = re.compile(
    r"^(?:请问[，, ]*)?(?:那么|那)?(?:它(?!们)|(?:这家|那家|该|此)(?:公司|企业))"
    r"(?P<question>(?=[^，,。；;！？?]{0,40}(?:成立|创立|设立|注册|总部|主营业务|经营范围))"
    r"[^，,。；;！？?]{1,64}[。！？?]?)$"
)
_RETRY_RE = re.compile(
    r"^(?:请)?(?:"
    r"(?P<retry_action>"
    r"(?:重新|再|继续|接着)(?:查(?:询)?|检索|搜索|找|看)"
    r"(?:一下|一遍|下)?(?:资料|信息|内容)?"
    r"|继续"
    r")[啊吧呢]?"
    r"(?:[：:，,\s]+|(?=(?P<joined_payload>介绍|说明|概述|讲讲|说说|查询|查找)))?"
    r"(?P<payload>.*?)"
    r")[。！？?]*$"
)
_FOLLOWUP_SHORT_RE = re.compile(r"^(?P<entity>[\u4e00-\u9fa5A-Za-z0-9]{1,20})呢[？?]?$")
_ENTITY_PREFIX_RE = re.compile(
    r"^(?P<entity>[\u4e00-\u9fa5A-Za-z0-9]{2,12}?)(生产|制造|有|的|提供|经营|销售)"
)
# Single smalltalk predicate (iron law #2): drives the resolver greeting branch,
# the router's no-retrieval short-circuit AND the memory-window round skip
# (domain/context/window.py imports it). Group 1 tolerates one tone particle +
# one trailing punctuation mark ("你好啊", "hi!"); group 2 covers 在吗/在不在
# with optional 你 prefix ("你在吗?"). Anchored full-match so "你好厉害" and
# other substantive sentences never qualify.
_GREETING_RE = re.compile(
    r"^(你好|您好|哈喽|嗨|hello|hi|hey|hello there)[啊呀哟嘛吗]?[！!。.？?～~]?$"
    r"|^你?(在吗|在不在)[？?！!]?$",
    re.IGNORECASE,
)

# Retained for the historical greeting-window policy, never for intent validity.
_MIN_COMPLETE_QUESTION_LEN = 6

# Subject-less continuation follow-ups (2026-07-08 screenshot bug). A terse turn
# like "分别有哪些型号" is grammatically a question but carries no subject of its
# own, so it must inherit the previous substantive turn's topic — otherwise
# retrieval runs on a topic-less string and returns off-topic chunks with an
# empty answer. Detection is two-pronged and deterministic (no LLM rewrite,
# matching this module's design). See `_is_subjectless_followup`.
_SUBJECT_PREDICATE_RE = re.compile(
    r"[一-龥A-Za-z0-9]{2,12}(生产|制造|提供|经营|销售|研发|出品|供应|包含|包括)"
)
_INTERROGATIVE_RE = re.compile(r"(哪些|哪几|哪个|哪种|什么|多少|几种|几款|几个)")
_ATTRIBUTE_RE = re.compile(
    r"(型号|规格|牌号|参数|价格|报价|性能|尺寸|材质|颜色|产地|厂家|品牌"
    r"|系列|种类|类型|款式|指标|库存)"
)
_CONTINUATION_CUE_RE = re.compile(
    r"^(分别|那些|那么|那|还有|另外|其他|其它|以及|具体|详细|再|又|也|顺便|接着)"
)
_REQUEST_LEAD_RE = re.compile(r"^(?:请)?(?:你)?(?:告诉我|说说|讲讲|说明|介绍|查一下)[，,：:\s]*")
_SUBJECTLESS_START_RE = re.compile(
    r"^(有没有|有|是|都有|都是|哪些|哪几|哪个|哪种|什么|多少|几种|几款|几个"
    r"|型号|规格|牌号|参数|价格|报价|性能|尺寸|材质|品牌|系列|种类|类型|款式)"
)
_MAX_SUBJECTLESS_LEN = 12
_STYLE_FOLLOWUP_RE = re.compile(
    r"^(?:请)?(?:(?:再|重新)?(?:简单|简要|简短|概要|概括|通俗)?"
    r"(?:介绍|说明|概述|讲讲|说说|总结|梳理)(?:一下|下)?(?:吧|呢|呗)?|"
    r"(?:简单点|说简单点|通俗一点|简短一点)(?:吧|呢|呗)?)[。！？?]*$"
)
_REFERENCE_FOLLOWUP_RE = re.compile(r"(?:该|此|这个|上述)(?:订单|产品|记录|对象|方案|标准)")
_OUTPUT_REFERENCE_ANCHOR = r"(?:上面|上述|前面|前述|刚才|刚刚|上一轮|前一轮|上一条|上条)"
_REFERENCED_EXPORT_RE = re.compile(
    rf"(?:请)?(?:把|将){_OUTPUT_REFERENCE_ANCHOR}(?:的)?"
    r"(?P<scope>(?:全部|所有|完整)?(?:月份|月度数据|结果|数据|表格|明细))"
    r"(?:导出|保存)(?:成|为)?\s*(?P<format>Excel|xlsx|PDF)(?:文件)?[。！？!?]*",
    re.IGNORECASE,
)
_OUTPUT_REFERENCE_KIND = (
    r"内容|回答|结果|结论|建议|行动建议|分析|文档分析|清单|表格|工作簿|excel|xlsx|输出"
)
_OUTPUT_REFERENCE_MODIFIER = (
    r"(?:(?:完整|详细|全面|简要|简短|总体|整体|具体|综合|(?:筛选|生成|更新)后?)(?:的)?)?"
)
_OUTPUT_REFERENCE_RE = re.compile(
    rf"{_OUTPUT_REFERENCE_ANCHOR}(?:的)?[ \t]*{_OUTPUT_REFERENCE_MODIFIER}(?P<direct_kind>{_OUTPUT_REFERENCE_KIND})"
    # Named output references need an explicit conversational action. A bounded
    # object stays in this sentence; dots inside names (e.g. file extensions)
    # do not count as sentence stops. Spatial 'document/interface above' is not
    # a dialogue reference and does not acquire historical source authority.
    rf"|(?:^|[。！？!?；;，,：:\n])[ \t]*(?:请(?:你)?[ \t]*)?(?:先|再)?"
    rf"(?:回到|把|将|根据)[ \t]*{_OUTPUT_REFERENCE_ANCHOR}(?:的)?"
    r"(?:对|针对|关于)(?:[^。！？!?；;\r\n.]|(?<=\w)\.(?=[A-Za-z0-9])){1,160}?的"
    rf"{_OUTPUT_REFERENCE_MODIFIER}(?P<named_kind>{_OUTPUT_REFERENCE_KIND})"
    r"|(?:其余|其他)(?:列|格式|条件|要求|内容|部分|和|与|及|、|的){0,8}(?:保留|不变)",
    re.IGNORECASE,
)


def references_previous_output(query: str) -> bool:
    """Recognize explicit output references without choosing a tool or source."""
    return bool(_OUTPUT_REFERENCE_RE.search(query))


def references_previous_answer(query: str) -> bool:
    return any(
        match.group("direct_kind") == "回答" for match in _OUTPUT_REFERENCE_RE.finditer(query)
    )


def previous_output_kind(query: str) -> Literal["analysis", "workbook"] | None:
    kinds = {
        (match.group("direct_kind") or match.group("named_kind") or "").lower()
        for match in _OUTPUT_REFERENCE_RE.finditer(query)
    }
    analysis = bool(kinds & {"分析", "文档分析", "回答"})
    workbook = bool(kinds & {"表格", "工作簿", "excel", "xlsx"})
    if analysis == workbook:
        return None
    return "analysis" if analysis else "workbook"


_INTRO_TOPIC_RE = re.compile(
    r"^(?:请)?(?:简单|简要|简短|详细)?(?:介绍|说明|概述|讲讲|说说)"
    r"(?:一下|下)?(?P<topic>.+?)[。！？?]*$"
)


def has_independent_subject_predicate(query: str) -> bool:
    return bool(_SUBJECT_PREDICATE_RE.search(query)) and not has_explicit_referent(query)


def introduces_named_topic(query: str) -> bool:
    """Recognize a complete introduction with an explicit subject on a topic switch."""
    match = _INTRO_TOPIC_RE.fullmatch(query.strip())
    if not match or _STYLE_FOLLOWUP_RE.fullmatch(query.strip()):
        return False
    subject = match["topic"].strip()
    return bool(
        _BARE_SUBJECT_RE.fullmatch(subject)
        and not _SUBJECT_JOIN_RE.search(subject)
        and not has_explicit_referent(subject)
        and not _RELATIVE_SUBJECT_RE.search(subject)
        and not _SUBJECTLESS_START_RE.match(subject)
        and not re.search(
            r"上(?:述|面|一)|前面|刚才|刚刚|原(?:来|先)|[这那该此其]|待补|要补|补充|澄清", subject
        )
        and subject not in {"指标", "条件", "范围", "口径", "时间", "要求"}
    )


def _is_subjectless_followup(query: str) -> bool:
    if (
        has_explicit_referent(query)
        or _SUBJECT_PREDICATE_RE.search(query)
        or has_independent_subject_after_cue(query)
    ):
        return False
    has_question = bool(_INTERROGATIVE_RE.search(query))
    has_attr = bool(_ATTRIBUTE_RE.search(query))
    if _CONTINUATION_CUE_RE.match(query) and (has_question or has_attr):
        return True  # Prong A: leading continuation cue
    if _SUBJECTLESS_START_RE.match(query) and has_question and len(query) <= _MAX_SUBJECTLESS_LEN:
        return True  # Prong B: bare interrogative/attribute opener, no subject
    return False


def has_independent_subject_after_cue(query: str) -> bool:
    cue = _CONTINUATION_CUE_RE.match(query.strip())
    if not cue or references_previous_output(query):
        return False
    body = _REQUEST_LEAD_RE.sub("", query.strip()[cue.end() :].lstrip("，,：: "), count=1)
    if (
        has_explicit_referent(body)
        or _SUBJECTLESS_START_RE.match(body)
        or _REFERENCE_FOLLOWUP_RE.search(body)
    ):
        return False
    subject = _previous_subject(body)
    return bool(
        subject
        and not _RELATIVE_SUBJECT_RE.search(subject)
        and not re.search(r"刚才|上次|上面|上述|前面|这笔|那笔|这类|那类", subject)
    )


def resolve_context(query: str, history: list[ChatTurn]) -> ContextResolution:
    query = query.strip()
    last_user_turn = _last_user_message(history)
    last_substantive_user_turn = _last_substantive_user_message(history)

    if is_presentation_followup(query):
        replacement = True
        effective = (
            f"{last_substantive_user_turn.rstrip('。 ')}，{query}"
            if last_substantive_user_turn
            else None
        )
    else:
        replacement, effective = _condition_edit(query, last_substantive_user_turn)
    if not replacement:
        replacement, effective = _replacement_query(query, last_substantive_user_turn)
    if not replacement:
        effective = _referenced_export_query(query, last_substantive_user_turn)
        replacement = effective is not None
    if replacement:
        return ContextResolution(
            dialogue_act="follow_up" if effective else "clarify",
            standalone_query=effective or query,
            must_retrieve=effective is not None,
            must_cite=effective is not None,
            inherited_context={"previous_query": last_substantive_user_turn} if effective else None,
        )

    if _VERIFY_RE.search(query):
        inherited_query = last_substantive_user_turn or last_user_turn
        return ContextResolution(
            dialogue_act="verify_previous_answer",
            standalone_query=inherited_query or query,
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": inherited_query} if inherited_query else None,
        )

    if _CORRECTION_PREFIX_RE.match(query):
        cleaned = _CORRECTION_PREFIX_RE.sub("", query, count=1).strip("：:，,?？ ")
        if cleaned:
            # A proposed value must survive verification. It is user input,
            # never a fact or an executable source/date filter.
            subject = _previous_subject(last_substantive_user_turn or "")
            return ContextResolution(
                dialogue_act="follow_up" if subject else "clarify",
                standalone_query=f"{subject}{query}" if subject else query,
                must_retrieve=bool(subject),
                must_cite=bool(subject),
                inherited_context={"previous_query": last_substantive_user_turn}
                if subject
                else None,
            )
        return ContextResolution(
            dialogue_act="correction",
            standalone_query=cleaned or query,
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_substantive_user_turn or last_user_turn}
            if (last_substantive_user_turn or last_user_turn)
            else None,
        )

    retry_match = _RETRY_RE.match(query)
    if retry_match:
        retry_query = _retry_payload(retry_match)
        if retry_query:
            return ContextResolution(
                dialogue_act="follow_up",
                standalone_query=retry_query,
                must_retrieve=True,
                must_cite=True,
                inherited_context={"previous_query": last_substantive_user_turn}
                if last_substantive_user_turn
                else None,
            )
        if not last_substantive_user_turn:
            return ContextResolution(
                dialogue_act="clarify",
                standalone_query=query,
                must_retrieve=False,
                must_cite=False,
                inherited_context=None,
            )
        return ContextResolution(
            dialogue_act="follow_up",
            standalone_query=last_substantive_user_turn,
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_substantive_user_turn},
        )

    if _GREETING_RE.match(query):
        return ContextResolution(
            dialogue_act="new_question",
            standalone_query=query,
            must_retrieve=False,
            must_cite=False,
            inherited_context=None,
        )

    # Only the user's last single-company topic can bind this reference. An
    # answer may name a parent or a supplier as well as the company in focus.
    reference = _COMPANY_REFERENCE_RE.fullmatch(query)
    if reference and not last_substantive_user_turn:
        return ContextResolution(
            dialogue_act="clarify",
            standalone_query=query,
            must_retrieve=False,
            must_cite=False,
            inherited_context=None,
        )
    if reference and last_substantive_user_turn:
        company = _single_company_topic(last_substantive_user_turn)
        if company:
            return ContextResolution(
                dialogue_act="follow_up",
                standalone_query=company + reference.group("question"),
                entities={"company": company},
                must_retrieve=True,
                must_cite=True,
                inherited_context={"previous_query": last_substantive_user_turn},
            )

    # "X呢" entity-substitution only when X is a real subject/company. A
    # subjectless fragment like "分别有哪些牌号呢" must NOT be spliced in as an
    # entity (it produced a garbled standalone_query); let it fall through to the
    # subject-less follow-up branch below, which inherits the prior topic instead.
    followup_match = _FOLLOWUP_SHORT_RE.match(query)
    if followup_match and not _is_subjectless_followup(followup_match.group("entity")):
        if not last_substantive_user_turn:
            return ContextResolution(
                dialogue_act="clarify",
                standalone_query=query,
                must_retrieve=False,
                must_cite=False,
                inherited_context=None,
            )
        entity = followup_match.group("entity")
        standalone = _substitute_entity(last_substantive_user_turn, entity)
        return ContextResolution(
            dialogue_act="follow_up" if standalone else "clarify",
            standalone_query=standalone or query,
            entities={"company": entity} if standalone else {},
            must_retrieve=bool(standalone),
            must_cite=bool(standalone),
            inherited_context={"previous_query": last_substantive_user_turn}
            if standalone
            else None,
        )

    if last_substantive_user_turn and _is_subjectless_followup(query):
        company_match = _ENTITY_PREFIX_RE.match(last_substantive_user_turn)
        company = company_match.group("entity") if company_match else None
        return ContextResolution(
            dialogue_act="follow_up",
            standalone_query=f"{last_substantive_user_turn} {query}",
            entities={"company": company} if company else {},
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_substantive_user_turn},
        )

    if last_substantive_user_turn and _STYLE_FOLLOWUP_RE.match(query):
        company_match = _ENTITY_PREFIX_RE.match(last_substantive_user_turn)
        company = company_match.group("entity") if company_match else None
        return ContextResolution(
            dialogue_act="follow_up",
            standalone_query=_rewrite_style_followup(last_substantive_user_turn, query),
            entities={"company": company} if company else {},
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_substantive_user_turn},
        )

    if last_substantive_user_turn and (
        _REFERENCE_FOLLOWUP_RE.search(query) or references_previous_output(query)
    ):
        return ContextResolution(
            dialogue_act="follow_up",
            standalone_query=f"{last_substantive_user_turn}；{query}",
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_substantive_user_turn},
        )

    # Context resolution may reject unresolved references, not infer missing
    # intent from character count. Semantic routing owns the remaining input.
    if query:
        return ContextResolution(
            dialogue_act="new_question",
            standalone_query=query,
            must_retrieve=True,
            must_cite=True,
            inherited_context=None,
        )

    return ContextResolution(
        dialogue_act="clarify",
        standalone_query=query,
        must_retrieve=False,
        must_cite=False,
        inherited_context=None,
    )


def _last_user_message(history: list[ChatTurn]) -> str | None:
    for turn in reversed(history):
        if turn.role == "user":
            return turn.content.strip()
    return None


def _last_substantive_user_message(history: list[ChatTurn]) -> str | None:
    previous = None
    for turn in history:
        if turn.role != "user":
            continue
        content = turn.content.strip()
        if not content:
            continue
        if _VERIFY_RE.search(content):
            continue
        if _GREETING_RE.match(content):
            continue
        if is_presentation_followup(content):
            continue
        retry = _RETRY_RE.match(content)
        if retry and not _retry_payload(retry):
            continue
        if retry:
            content = _retry_payload(retry)
        feedback = _CORRECTION_PREFIX_RE.match(content)
        if feedback and not content[feedback.end() :].strip("：:，,。！？? "):
            continue
        export_query = _referenced_export_query(content, previous)
        if export_query is not None:
            previous = export_query
            continue
        if (
            previous
            and is_metric_only_reply(content)
            and analytical_metric_status(previous) == "unconfirmed"
        ):
            previous = previous.rstrip("。 ") + "；本次指标：" + content
            continue
        replaced, effective = _condition_edit(content, previous)
        if not replaced:
            replaced, effective = _replacement_query(content, previous)
        if replaced:
            previous = effective
            continue
        followup = _FOLLOWUP_SHORT_RE.fullmatch(content)
        if previous and followup and not _is_subjectless_followup(followup.group("entity")):
            previous = _substitute_entity(previous, followup.group("entity"))
        else:
            previous = content
    return previous


def _referenced_export_query(query: str, previous: str | None) -> str | None:
    export = _REFERENCED_EXPORT_RE.fullmatch(query)
    if (
        not previous
        or not export
        or export["format"].lower() not in {"excel", "xlsx"}
        or file_generation_forbidden(previous)
    ):
        return None
    try:
        if select_lf_metric_intent(previous) is None:
            return None
    except LfAnalyticsRequestRejected:
        return None
    prior = previous.rstrip("。 ")
    delivery = f"导出{export['scope']}为 Excel"
    return prior if prior.endswith(delivery) else prior + "；" + delivery


def _retry_payload(match: re.Match[str]) -> str:
    payload = (match.group("payload") or "").strip("：:，,。！？? ")
    return payload


def _single_company_topic(query: str) -> str | None:
    topic = _COMPANY_TOPIC_RE.fullmatch(query)
    if not topic:
        return None
    company = topic.group("company")
    if (
        _SUBJECT_JOIN_RE.search(company)
        or _RELATIVE_SUBJECT_RE.search(company)
        or has_explicit_referent(company)
        or re.search(r"公司|集团|查询|对比|介绍|只看|根据", company[:-2])
    ):
        return None
    return company


def _previous_subject(previous_query: str) -> str | None:
    if company := _single_company_topic(previous_query):
        return company
    intro = _INTRO_TOPIC_RE.match(previous_query)
    question = _SUBJECT_QUESTION_RE.match(previous_query)
    predicate = _ENTITY_PREFIX_RE.match(previous_query)
    # A later possessive can belong to the object ("生产什么型号的碳纤维").
    # Keep the first predicate boundary, except inside an explicit company name.
    match = question
    if predicate and (
        question is None
        or (
            predicate.end("entity") < question.end("entity")
            and not question.group("entity").endswith(("公司", "集团"))
        )
    ):
        match = predicate
    # Company names can contain predicate characters (e.g. 有限公司).
    # An explicit possessive boundary keeps the complete surface subject.
    subject = intro.group("topic") if intro else match.group("entity") if match else ""
    if not _BARE_SUBJECT_RE.fullmatch(subject) or _SUBJECT_JOIN_RE.search(subject):
        return None
    return subject


def _substitute_entity(previous_query: str, new_entity: str) -> str | None:
    subject = _previous_subject(previous_query)
    if (
        subject is None
        or has_explicit_referent(new_entity)
        or _RELATIVE_SUBJECT_RE.fullmatch(new_entity)
    ):
        return None
    return previous_query.replace(subject, new_entity, 1)


def is_presentation_followup(query: str) -> bool:
    match = _REPLACEMENT_RE.fullmatch(query) or _CONTRAST_RE.fullmatch(query)
    return bool(
        _LENGTH_FOLLOWUP_RE.fullmatch(query)
        or (match and _PRESENTATION_TARGET_RE.match(match.group("target").strip()))
    )


def _replacement_query(query: str, previous: str | None) -> tuple[bool, str | None]:
    match = (
        _REPLACEMENT_RE.fullmatch(query)
        or _CONTRAST_RE.fullmatch(query)
        or _YEAR_FOLLOWUP_RE.fullmatch(query)
    )
    period_edit, effective = replace_calendar_period_reply(
        match.group("target").strip() if match else query.strip("。！？? "), previous
    )
    if period_edit:
        return True, effective
    if match is None:
        return False, None
    if not previous:
        return True, None
    target = match.group("target").strip()
    if target.startswith("按"):
        return True, None
    year = _YEAR_TERM_RE.match(target)
    if year:
        years = list(_YEAR_TERM_RE.finditer(previous))
        remaining = target[year.end() :].strip("的，, ")
        preserve = re.fullmatch(
            r"(?:季度|月份|月|日期|日|其余(?:条件)?|其他(?:条件)?)(?:保持)?不变", remaining
        )
        if len(years) != 1 or (remaining and remaining not in previous and not preserve):
            return True, None
        old = years[0]
        return True, previous[: old.start()] + year.group(0) + previous[old.end() :]
    if (
        contains_relative_period_expression(target)
        or not _BARE_SUBJECT_RE.fullmatch(target)
        or _RELATIVE_SUBJECT_RE.fullmatch(target)
        or "的" in target
        or _INTERROGATIVE_RE.search(target)
        or _SUBJECT_JOIN_RE.search(target)
    ):
        return True, None
    if "old" in match.groupdict() and match.group("old").strip() != _previous_subject(previous):
        return True, None
    return True, _substitute_entity(previous, target)


def _condition_edit(query: str, previous: str | None) -> tuple[bool, str | None]:
    """Fold explicit user edits only; assistant answers never supply task conditions."""
    value = query.strip("。！？? ")
    dimension = re.fullmatch(r"(?:再|也)?按(.{1,20})(?:拆一下|拆分|分组|细分)", value)
    add_dimension = re.fullmatch(
        r"(?:保留按([^，,；;。]{1,20})[，,]\s*)?(?:再|也)?(?:增加|添加|新增)([^，,；;。]{1,20}?)(?:维度|分组)",
        value,
    )
    regroup = re.fullmatch(
        r"(?:把分组)?(?:改成|改为|换成)(?:只)?按([^，,；;。]{1,20})(?:分组|拆分|细分)", value
    )
    add = re.fullmatch(r"(.{1,20})(?:也一起看|也看看|也看一下)", value)
    replace = re.fullmatch(r"不要(.{1,20})[，,]\s*(?:改成|改为|只看)(.{1,20})", value)
    if not (dimension or add_dimension or regroup or add or replace):
        return False, None
    if not previous:
        return True, None
    if add_dimension:
        kept, added = add_dimension.groups()
        if kept and not re.search(
            r"按" + re.escape(kept) + r"(?=分组|拆分|细分|[，,；;。]|$)", previous
        ):
            return True, None
        value = f"再按{added}分组"
    if regroup:
        matches = list(
            re.finditer(r"按([^，,；;。]{1,20}?)(?=分组|拆分|细分|拆一下|[，,；;。]|$)", previous)
        )
        if len(matches) != 1:
            return True, None
        group = matches[0]
        return True, previous[: group.start(1)] + regroup[1] + previous[group.end(1) :]
    if replace:
        old, new = replace.groups()
        if old.startswith("按") and old.endswith("了") and old not in previous:
            old = old[:-1]
        if previous.count(old) != 1:
            return True, None
        if old.startswith("按") and new.startswith("只按"):
            grouping = r"(?:再|也)?按[^，,；;。]{1,20}?(?:分组|拆分|细分|拆一下)?(?=[，,；;。]|$)"
            matches = list(re.finditer(grouping, previous))
            if not matches or not any(
                match.group().removeprefix("再").startswith(old) for match in matches
            ):
                return True, None
            # Do not erase another '按…' instruction as though it were a grouping.
            if any(
                match.group().removeprefix("再").removeprefix("也")
                not in {old, new.removeprefix("只")}
                and not re.search(r"(?:分组|拆分|细分|拆一下)$", match.group())
                for match in matches
            ):
                return True, None
            parts, start = [], 0
            for index, match in enumerate(matches):
                parts.extend((previous[start : match.start()], new if index == 0 else ""))
                start = match.end()
            parts.append(previous[start:])
            return True, re.sub(r"[，,；;]+(?=[，,；;。]|$)", "", "".join(parts))
        if old in {"同比", "环比"} and new in {"同比", "环比"}:
            # A relative baseline depends on the comparison operator; re-resolve it downstream.
            if len(_YEAR_TERM_RE.findall(previous)) > 1:
                return True, None
            previous = re.sub(r"与第?[一二三四1-4]季度(?:同比|环比)", new, previous)
            previous = re.sub(r"(?:同比|环比)(?:第?[一二三四1-4]季度)?", new, previous)
            return True, previous
        return True, previous.replace(old, new, 1)
    if any(part.strip("。 ") == value for part in re.split(r"[；;]", previous)):
        return True, previous
    return True, previous.rstrip("。 ") + "；" + value + "。"


def _rewrite_style_followup(previous_query: str, query: str) -> str:
    intro_match = _INTRO_TOPIC_RE.match(previous_query)
    if intro_match:
        topic = intro_match.group("topic").strip()
        if topic:
            return f"{query.strip('。！？? ')}{topic}"
    return f"{previous_query} {query}"
