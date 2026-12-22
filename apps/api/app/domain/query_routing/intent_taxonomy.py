"""Owner-approved semantic intent taxonomy for Query Routing.

The taxonomy describes user outcomes only.  It contains no capability IDs,
tools, physical sources, authorization decisions, or execution parameters.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from enum import StrEnum
import re
from types import MappingProxyType
from typing import Literal, NamedTuple

NAMED_FILE_REFERENCE_RE = re.compile(
    r"《(?P<name>[^《》\r\n]+\.(?:pdf|docx?|xlsx?|pptx?|txt|md|png|jpe?g))》", re.IGNORECASE
)


def document_point_difference(query: str) -> str | None:
    """A single percentage-point lookup across two named sources, not a synthesis."""
    match = re.fullmatch(
        r"(?:请)?(?:比较|对比|对照)?[^《》，,。；;！？\n]{0,40}《[^《》\n]+》"
        r"(?:与|和|及|、)《[^《》\n]+》[，,：:]?"
        r"(?:后者|第二份)(?:的)?(?P<metric>[A-Za-z0-9\u4e00-\u9fff]{1,30}(?:率|占比|比例))"
        r"(?:比|较)(?:前者|第一份)(?:高|低|相差|增加|减少|上升|下降)(?:了)?多少(?:个)?百分点[？?。]?",
        re.sub(r"[ \t]+", "", query.strip()),
    )
    if not match or re.search(
        r"全文|综合|总结|不要|不必|无需|最新|现行|目前|当前|预测|分别", query
    ):
        return None
    return match["metric"]


def historical_market_lookup(
    query: str,
    *,
    reference_year: int | None = None,
) -> tuple[str, int, int, tuple[str, str]] | None:
    """Read the reported change for two markets in one completed annual report."""
    match = re.fullmatch(
        r"(?P<quoted>《)?(?P<title>(?P<year>(?:19|20)[0-9]{2})年[一-龥]{2,48}市场报告)(?(quoted)》)"
        r"(?:中|里)[，,]?(?P<first>[一-龥]{2,20}?)(?:和|与|、)(?P<second>[一-龥]{2,20}?)"
        r"(?:两个|这两个|两项)市场(?:相较于?|相比于?|较)(?P<base>(?:19|20)[0-9]{2})年"
        r"分别(?:怎样变化|如何变化|有何变化|变化如何)[？?。]?",
        query.strip(),
    )
    if not match:
        return None
    year, base = int(match["year"]), int(match["base"])
    if (
        year >= (reference_year if reference_year is not None else datetime.now(UTC).year)
        or base != year - 1
    ):
        return None
    markets = (match["first"], match["second"])
    if markets[0] == markets[1] or any(re.search(r"和|与|及|市场|报告", name) for name in markets):
        return None
    if any(
        re.search(
            r"最新|现在|当前|目前|近期|最近|截至|截止|今年|去年|前年|明年|本年|上年|未来|"
            r"预测|预计|预估|趋势|展望|计划|目标|有效|现行|统计|同期|同比|环比|季度|半年|"
            r"月|日|周|以来|之前|之后|累计|除外|仅限|不含|不要|忽略|剔除|限定|仅看|另查",
            value,
        )
        for value in (match["title"], *markets)
    ):
        return None
    return match["title"], year, base, markets


class DocumentFieldRequest(NamedTuple):
    kind: Literal["fields", "measurement"]
    fields: str


def document_field_request(query: str) -> DocumentFieldRequest | None:
    """Recognize two explicit sources and a bounded, separate field request."""
    match = re.fullmatch(
        r"(?:请)?(?:对照|对比|比较|根据|按|查阅)?《(?P<first>[^《》\r\n]+)》"
        r"(?:与|和|及|、)《(?P<second>[^《》\r\n]+)》[，,：:]?"
        r"(?:请)?(?:分别|各自)(?:给出|列出|说明|说|记载|提到|写明|标注)?"
        r"(?P<fields>[^《》\r\n，,。；;！？?]{0,80}?"
        r"(?:多长|多高|多宽|多重|多久|多少|何时|哪年|哪里|长度|高度|宽度|重量|数量|"
        r"产能|金额|型号|时间|日期|年份|地点|地址)(?:及关系|和关系|与关系)?(?:是多少)?)"
        r"(?P<measurement>[？?。；;，,](?:能否|是否可以|能不能)(?:直接)?(?:认定|确定|确认)"
        r"(?:其中)?(?:一个|任一)(?:数值?|数据)为(?:最终)?实测值)?[？?。]?",
        re.sub(r"[ \t]+", "", query.strip()),
    )
    if not match or match["first"].casefold() == match["second"].casefold():
        return None
    if re.search(
        r"全文|全篇|全部|完整|所有|总结|概括|综合|分析|对比|比较|异同|差[异值距额]|"
        r"相差|计算|合计|推算|预测|最新|现行|目前|当前|实际|有效|不要|不必|无需|忽略|"
        r"增加|减少|高出|低于|多少倍|相同|不同|变化|增幅|对照|版本|相比|相较|比.+[高低多少]|最终|实测",
        match["fields"],
    ):
        return None
    return DocumentFieldRequest(
        "measurement" if match["measurement"] else "fields", match["fields"]
    )


def document_field_lookup(query: str) -> Literal["fields", "measurement"] | None:
    request = document_field_request(query)
    return request.kind if request else None


def bound_point_difference(goal) -> str | None:
    if (
        goal.goal_type == "knowledge.question_answer"
        and goal.output_intent == "answer"
        and goal.document_answer_purpose == "document_content"
        and len(goal.subjects) == 2
        and not goal.depends_on_goal_ids
        and all(NAMED_FILE_REFERENCE_RE.fullmatch(f"《{s.display_label}》") for s in goal.subjects)
    ):
        return document_point_difference(goal.standalone_query)
    return None


class IntentFamily(StrEnum):
    """The six first-stage semantic families plus an understood open class."""

    GENERAL_CONVERSATION = "general_conversation"
    ENTERPRISE_KNOWLEDGE = "enterprise_knowledge"
    BUSINESS_LOOKUP = "business_lookup"
    DESCRIPTIVE_ANALYSIS = "descriptive_analysis"
    COMPARATIVE_ANALYSIS = "comparative_analysis"
    ANALYTICAL_DELIVERY = "analytical_delivery"
    OTHER = "other"


class IntentSubtype(StrEnum):
    """Semantic split required by the analytical/delivery family."""

    CAUSAL_EXPLANATION = "causal_explanation"
    REPORT_DELIVERY = "report_delivery"


# Shared by the compact and compatibility prompts so their source boundary stays aligned.
QUERY_SOURCE_BOUNDARY_RULES = (
    "先判断完成当前任务是否需要企业资料依据，再选择Goal；企业资料不只包括非公开信息。"
    "general_conversation/conversation.social_reply不只表示闲聊：公开知识、文学作品的默写或背诵、"
    "通用翻译、改写、写作、数学和代码讲解，在不依赖内部资料时都属于普通回答。"
    "普通建议的数量、编号、列表、表格或摘要只是回答形式，不能因此要求企业证据或改成业务分析。"
    "普通回答统一使用output_intent=answer、desired_output=answer；数量与格式保留在原文需求中，"
    "不写入企业subjects/constraints，不生成报告交付要求。"
    "作品名称或要求全文不等于选中了内部文档；不能仅因出现书名、标题、默写、翻译或全文就启动知识检索。"
    "enterprise_knowledge/knowledge.question_answer用于必须依据企业内部制度、流程、文档或知识库回答的任务；"
    "明确要求从内部资料中查找、引用、核对的请求仍需检索，不能用通用回答代替。"
    "在企业助手中，具体企业的介绍、主营业务、产品、基地和产业布局默认属于企业资料问答，"
    "应选择knowledge.question_answer并保留实际企业主体；不能因为模型可能知道这些公开信息就改走普通回答。"
    "未点选知识库、使用云端模型或没有说‘查知识库’，都不代表允许跳过企业资料。"
    "不要猜测知识库是否有答案；来源绑定、授权、检索与Evidence核验由后续步骤完成，缺资料不能用模型记忆补造。"
    "查询已有作业记录或表格里的产能、实测值等事实使用knowledge.question_answer；"
    "工位编号、记录日期和单位是事实条件，不能仅凭编号或日期判断要查业务系统或能力不可用。"
    "每班、每小时、一天能完成多少等计量口径保留在问题中，与要求查询哪天实际发生的记录不同。"
    "询问不同版本所记录的某项事实使用output_intent=answer并保留时效或版本条件；"
    "只有比较文档本身的内容时才使用全文comparison并标出文档主体。"
    "区分介绍的对象：介绍通用概念、公开作品、助手自身身份与能力仍可普通回答；"
    "只改写或翻译用户给出的企业介绍不等于查询企业事实。明确要求仅谈通用知识、不查企业资料时保持该限制。"
    "归纳文档内容或比较文档的条款、用途、结构和观点仍属于enterprise_knowledge/knowledge.question_answer，"
    "分别用output_intent=summary或comparison表达回答形式；comparison不自动改成业务Goal。"
    "此类全文归纳/比较的subjects必须逐一保留待阅读文档的原名及原文span（单文档也要保留）；"
    "文档内的公司、项目或要归纳的技术特点写入objective，不能代替文档主体；名称不明不编造。"
    "comparative_analysis/business.comparison用于业务数据的指标、对象或时期比较，不能只因出现比较、差异就选用。"
    "同一动作可有不同来源：翻译用户当前提供的句子属于普通回答，翻译内部合同中的付款条款需要内部资料。"
    "只用历史消解当前输入真实省略的对象；完整的新问题按当前任务判断，不能继承上一轮的企业主题或检索方式。"
    "有明确指代的追问仍保留已确定的内部资料依赖。"
    "用户只要求复述、解释需求且明确暂不查询/检索时，用普通回答保留原文对象和条件，不生成业务执行目标。"
    "否定按对象和作用范围处理：不要只解释请直接查询仍是查询；不要查物流只查销售只排除物流；"
    "不要导出Excel只展示结果只限制交付；引用文字中的不要查询不构成当前操作禁令。"
    "普通回答与内部查询并存时保留各自目标，不把整个请求降成普通回答。"
    "此分类不授予资料访问权限，也不改变用户明确选择的资源范围。\n"
)


def requests_requirement_explanation(query: str) -> bool:
    """Recognize an explicit explain-only control request, outside quoted material."""
    text = re.sub(r'“[^”]*”|‘[^’]*’|「[^」]*」|"[^"\n]*"|`[^`]*`', "", query)
    hold = re.fullmatch(
        r"(?:请)?(?:先|暂时)?(?:不要|别|无需|不必)(?:查询|检索|执行|查找)([^，,；;。！？!?\n]*)[。！!\s]*",
        text.strip(),
    )
    if hold and not re.search(r"查询|检索|执行|查找|只查|读取|导出|生成", hold[1]):
        return True
    # An export prohibition alone does not prohibit reading/querying facts.
    prohibition = re.search(
        r"(?:先|暂时)?(?:不要|别|无需|不必)(?:查询|检索|执行|查找|读取|读文件)", text
    )
    explanation = re.search(
        r"(?:只|仅)(?:告诉我|解释|复述|说明)[^。！？\n]{0,60}(?:需求|理解|怎样|如何|怎么|方案|步骤|流程|方法|思路)",
        text,
    )
    affirmative = re.search(r"(?:请直接|现在就|只查|继续查询|同时(?:查询|检索|读取|执行))", text)
    return bool(prohibition and explanation and not affirmative)


DOCUMENT_ANSWER_PURPOSE_RULES = (
    "企业资料问答、条款解释、文档归纳/比较均需填写document_answer_purpose："
    "仅解释所引资料写了什么用document_content，包括制度、政策、标准的内容问答；"
    "要判断现行制度/标准适用性、最新/当前结论、期间统计或实际业务有效性用business_validity，保留时间等constraints；"
    "用途不明确填null，不能默认内容用途。整体理解否定和用途：明确不判断当前有效性属于内容用途；"
    "制度、政策、标准这些文档类别本身不等于当前有效性判断，文件标题中的数字也不构成业务时间条件。"
    "内容回答不证明制度现行有效；其它Goal填null。"
)


DIRECT_GOAL_BY_INTENT_FAMILY: Mapping[IntentFamily, str] = MappingProxyType(
    {
        IntentFamily.GENERAL_CONVERSATION: "conversation.social_reply",
        IntentFamily.ENTERPRISE_KNOWLEDGE: "knowledge.question_answer",
        IntentFamily.BUSINESS_LOOKUP: "business.order.lookup",
        IntentFamily.DESCRIPTIVE_ANALYSIS: "business.descriptive_analysis",
        IntentFamily.COMPARATIVE_ANALYSIS: "business.comparison",
    }
)

GOAL_BY_INTENT_SUBTYPE: Mapping[IntentSubtype, str] = MappingProxyType(
    {
        IntentSubtype.REPORT_DELIVERY: "delivery.report_request",
    }
)

UNSUPPORTED_INTENT_SUBTYPES = frozenset({IntentSubtype.CAUSAL_EXPLANATION})


def mapped_goal_types(
    intent_families: Iterable[IntentFamily],
    intent_subtypes: Iterable[IntentSubtype] = (),
) -> tuple[str, ...]:
    """Return stable, deduplicated registered-Goal candidates.

    Absence from these maps is intentional: ``other`` and unsupported
    subtypes remain understood semantic outcomes but are never executable.
    """

    mapped = (
        *(
            DIRECT_GOAL_BY_INTENT_FAMILY[family]
            for family in intent_families
            if family in DIRECT_GOAL_BY_INTENT_FAMILY
        ),
        *(
            GOAL_BY_INTENT_SUBTYPE[subtype]
            for subtype in intent_subtypes
            if subtype in GOAL_BY_INTENT_SUBTYPE
        ),
    )
    return tuple(dict.fromkeys(mapped))
