"""Fixed self-introduction for an approved, tool-free conversation turn."""

import re

ASSISTANT_INTRODUCTION = (
    "我是东华能源的专属智能助手。\n\n"
    "我可以帮你处理这些日常工作。\n\n"
    "- **查制度和流程**，从企业知识库中查找相关条款和原文出处。\n"
    "- **查订单和物流**，根据订单号核对订单信息和发运进度。\n"
    "- **分析销售数据**，汇总销售额、订单量，比较不同月份的变化。\n"
    "- **整理文件和文字**，总结你在当前会话上传的文件，检查表格中的重复项，或润色周报。\n\n"
    "具体可用的功能和数据取决于系统配置和你的访问权限。\n\n"
    "你可以直接问我“上个月的销售额是多少？”"
)

_IDENTITY = (
    r"(?:你是(?:谁|哪位)|你叫什么(?:名字)?|你的名字是什么|"
    r"你?(?:简单)?(?:介绍(?:一下|下)?你?自己|自我介绍(?:一下|下)?))"
)
_CAPABILITIES = (
    r"(?:你?都?(?:能|会|可以)(?:帮我)?(?:做|干)?[些点]?什么|"
    r"你都?有(?:什么|哪些)(?:功能|能力)|你是[做干]什么的)"
)
_INTRODUCTION = re.compile(
    rf"(?:你好|嗨)?(?:请问|请|麻烦)?(?:{_IDENTITY}[啊呀呢]?{_CAPABILITIES}?|{_CAPABILITIES})[啊呀呢吗吧]?"
)


def render_assistant_introduction(query: str) -> str | None:
    """Match the entire current question, never a phrase inside another task."""
    question = re.sub(r"[\s，,。！!？?]+", "", query).replace("您", "你")
    return ASSISTANT_INTRODUCTION if _INTRODUCTION.fullmatch(question) else None
