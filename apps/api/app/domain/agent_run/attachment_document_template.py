"""Versioned, closed content profile carried by a verified attachment Claim.

The entire canonical value is verified, including titles and audience. Delivery
may format these fields but cannot supply missing business content.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from app.domain.query_routing.query_envelope import ContractModel

ATTACHMENT_TEMPLATE_VERSION = "attachment-document.v2"
ATTACHMENT_OUTPUT_POLICY_VERSION = "attachment-demand-output.v1"
ATTACHMENT_OUTPUT_POLICY_REVISION = 22
DSH_ANSWER_GUIDANCE = (
    "先判断读者拿到回答要做什么，用户指定的字段、顺序、篇幅或格式优先。文件格式决定怎样读取；"
    "材料的实际结构和提问目的共同决定怎样回答。只问一个数值时，用无标题的短答给对象、值、单位；"
    "仅保留影响该值的适用条件，略去同一原文句子里的其它字段。"
    "问差异时先指出最重要的差异，只对齐可比较的对象；问如何操作时按原文先后列步骤，将例外放在对应步骤旁。"
    "总结围绕用户最想知道的实质问题组织。比较、待办和未知项本身即可构成完整总结，不需要另外介绍材料或复述各段；"
    "材料性质、章节与背景只在用户要求或会改变理解时交代。后面已逐项呈现的结果，首段只点最重要的一两项。"
    "技术回顾有明确差距时先讲差距再讲背景；制度保留适用范围、规则与例外；产品目录保留能区分对象的参数。"
    "能提炼出独立且有完整出处的实质结论时，可先用 conclusion；表格或要点已能直接回答时，直接从那里开始。"
    "同一主题下的并列要点可放在一个 finding，每项直接写清要点；"
    "children 仅补充必要的条件、例外或不同层次的信息，不要求每项再贴一段同义原文。"
    "普通总结默认提炼转述；只有用户要求摘录、原话本身是讨论对象或改写会失真时才引用原话。"
    "出处通过 source_chunk_ids 和引用链绑定，不靠在正文逐项重复原文来证明。"
    "简短并列背景可各写一个有标题的 finding。需逐项比较的改进方案用 record_set，表后只补充表中看不出的信息。"
    "同组对象按同一组维度集中比较；补充遗漏维度时优先完善已有位置，不能为一项新信息再复制整组已有参数。"
    "无法在原结构内补齐时，只新增缺少的信息及必要的对象标识；综合判断、例外说明不算重复比较。"
    "这些内容仅在服务于提问且有原文依据时选用；保留影响理解的条件。"
    "章节标题直接点明主题，每项只讲一个重点。并列事实可用 document.items；有序步骤保留显式 Markdown 序号。"
    "原文支持分支或数量关系、且用户允许富文本时，可在 finding.body 写受支持的 Mermaid 或公式并保留必要解释；"
    "业务比较表仍用可核验的 record_set。用户要求只用文字或不要建议时按要求选择候选。"
    "步骤写进列表时，正文不要再重复这串步骤。短答不加栏目，复杂问题按实际需要选主题、对照表、背景或行动；不按固定目录填空。"
    "同口径的对象、参数、问题与依据适合横向对照时用聊天表格；保留单位、条件和来源，每表只解决一个比较问题。"
    "表格逐行独立核验。表名用各行共享的维度，例如“包装与接收窗口”；具体对象放在各自行，"
    "仅在证据确实支持时才把数量、范围或跨行比较写入标题。"
    "逐行选择来源时，除该行数值外，还需包含支撑表名、列名和共享限定条件的原文；其它候选的来源不会自动继承。"
    "共同条件必须保留其适用对象：可以在表前或表后用有来源的正文明确说明适用于哪些对象，或写入每个适用行。"
    "不要只在第一行写共同条件而让其余行看似不受约束；也不要把某一对象的专属条件推广到其他对象。"
    "某条记录只能证明已登记状态时，保留该状态，并明确说明用户所问的哪个字段在所问时点无法确认。"
    "例如问某项当前状态，就说明依据历史记录无法确认该项当前状态；只说原文未列或下一步不明，没有回答该字段。"
    "保留材料的表述性质和约束强度：规定、禁止和前置条件不能归入可选建议，材料建议也不能写成强制规定或已完成事实。"
    "原文并列列出若干事项和若干影响，不等于建立逐一对应关系；没有明确配对依据时，不擅自加上‘分别对应’或给单个事项分配某个影响。"
    "标题与父级条目同样限定其下内容；规则和建议混合时分别组织或用准确的中性标题，不用一个建议标题覆盖材料规定。"
    "转述材料规定或材料建议均是有出处的 finding；系统新增建议才使用 recommendation，并明确区分。"
    "建议与事实分开。有轻重缓急的依据时可按 P0 / P1 / P2 分组，并说清理由；不得虚构优先级、期限、责任人或文件统计。"
    "提交前自查：正文是否直接回应关注点？标题是否指出重点？表格每列是否对比较有用？"
    "删除重复结论，保留用户要求的全部对象、必要限定、出处和无法确认项。每条结论的引用必须覆盖其所有断言；"
    "只看到部分章节或行时不要外推全篇总数。"
)
ATTACHMENT_EXACT_QUOTE_TITLE = "原文摘录"
ATTACHMENT_EXACT_OVERVIEW_TITLE = "已读原文提要"


class AttachmentOutlineItemV2(ContractModel):
    text: str = Field(min_length=1, max_length=1200)
    children: tuple[str, ...] = Field(default=(), max_length=16)

    @model_validator(mode="after")
    def _bounded_children(self):
        if not self.text.strip() or any(
            not value.strip() or len(value) > 1200 for value in self.children
        ):
            raise ValueError("outline items must be bounded nonempty text")
        return self


class AttachmentDocumentContentV2(ContractModel):
    schema_version: Literal["attachment-document.v2"] = ATTACHMENT_TEMPLATE_VERSION
    slot: Literal["conclusion", "overview", "finding", "recommendation"]
    title: str = Field(default="", max_length=120)
    body: str = Field(default="", max_length=1200)
    items: tuple[AttachmentOutlineItemV2, ...] = Field(default=(), max_length=16)
    note: str = Field(default="", max_length=1200)
    audience: str = Field(
        default="",
        max_length=40,
        description="Only for slot=recommendation. For conclusion, overview and finding omit this field or use an empty string; do not add a reader/audience to those slots.",
    )

    @field_validator("items", mode="before")
    @classmethod
    def _plain_items(cls, values):
        if not isinstance(values, (list, tuple)):
            raise ValueError("items must be a list")
        return [{"text": value} if isinstance(value, str) else value for value in values]

    @model_validator(mode="after")
    def _closed_shape(self):
        if not self.body.strip() and not self.items:
            raise ValueError("document content cannot be empty")
        if self.slot == "recommendation":
            if (
                not self.audience.strip()
                or not self.body.strip()
                or self.items
                or self.title
                or self.note
            ):
                raise ValueError("one recommendation contains one step and one audience")
            if "\n" in self.body:
                raise ValueError("recommendation steps must be proposed separately")
        elif self.audience:
            raise ValueError("only recommendations have an audience")
        if self.slot == "conclusion" and (self.items or self.title or self.note):
            raise ValueError("conclusion is a single paragraph")
        return self

    @property
    def claim_text(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )


def document_content(text: str) -> AttachmentDocumentContentV2 | None:
    if not text.startswith("{"):
        return None
    try:
        return AttachmentDocumentContentV2.model_validate_json(text)
    except (ValidationError, ValueError):
        return None
