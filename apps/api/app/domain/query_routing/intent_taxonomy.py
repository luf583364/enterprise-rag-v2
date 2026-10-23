"""Owner-approved semantic intent taxonomy for Query Routing.

The taxonomy describes user outcomes only.  It contains no capability IDs,
tools, physical sources, authorization decisions, or execution parameters.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType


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
    "先判断完成当前任务是否依赖企业私有资料，再选择Goal。"
    "general_conversation/conversation.social_reply不只表示闲聊：公开知识、文学作品的默写或背诵、"
    "通用翻译、改写、写作、数学和代码讲解，在不依赖内部资料时都属于普通回答。"
    "普通建议的数量、编号、列表、表格或摘要只是回答形式，不能因此要求企业证据或改成业务分析。"
    "普通回答统一使用output_intent=answer、desired_output=answer；数量与格式保留在原文需求中，"
    "不写入企业subjects/constraints，不生成报告交付要求。"
    "作品名称或要求全文不等于选中了内部文档；不能仅因出现书名、标题、默写、翻译或全文就启动知识检索。"
    "enterprise_knowledge/knowledge.question_answer用于必须依据企业内部制度、流程、文档或知识库回答的任务；"
    "明确要求从内部资料中查找、引用、核对的请求仍需检索，不能用通用回答代替。"
    "归纳文档内容或比较文档的条款、用途、结构和观点仍属于enterprise_knowledge/knowledge.question_answer，"
    "分别用output_intent=summary或comparison表达回答形式；comparison不自动改成业务Goal。"
    "此类全文归纳/比较的subjects必须逐一保留待阅读文档的原名及原文span（单文档也要保留）；"
    "文档内的公司、项目或要归纳的技术特点写入objective，不能代替文档主体；名称不明不编造。"
    "comparative_analysis/business.comparison用于业务数据的指标、对象或时期比较，不能只因出现比较、差异就选用。"
    "同一动作可有不同来源：翻译用户当前提供的句子属于普通回答，翻译内部合同中的付款条款需要内部资料。"
    "只用历史消解当前输入真实省略的对象；完整的新问题按当前任务判断，不能继承上一轮的企业主题或检索方式。"
    "有明确指代的追问仍保留已确定的内部资料依赖。"
    "普通回答与内部查询并存时保留各自目标，不把整个请求降成普通回答。"
    "此分类不授予资料访问权限，也不改变用户明确选择的资源范围。\n"
)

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
