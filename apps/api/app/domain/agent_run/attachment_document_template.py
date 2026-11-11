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
ATTACHMENT_OUTPUT_POLICY_REVISION = (
    8  # Prefer a concise lead and scan-friendly sections for document summaries.
)
DSH_ANSWER_GUIDANCE = (
    "先判断读者拿到回答要做什么，用户指定的字段、顺序、篇幅或格式优先。文件格式决定怎样读取；"
    "材料的实际结构和提问目的共同决定怎样回答。只问一个数值时，用无标题的短答给对象、值、单位；"
    "仅保留影响该值的适用条件，略去同一原文句子里的其它字段。"
    "问差异时先指出最重要的差异，只对齐可比较的对象；问如何操作时按原文先后列步骤，将例外放在对应步骤旁。"
    "整份总结先用一两句说材料讲了什么、什么最值得记住；抓住实质内容，勿用文件格式、章节数量代替结论。"
    "技术回顾有明确差距时先讲差距再讲背景；制度保留适用范围、规则与例外；产品目录保留能区分对象的参数。"
    "长篇总结的首段用 conclusion 给出最值得记住的实质结论。已有证据表明数项差异时，把同一主题下的差异"
    "写成一个带标题的 finding，每项以 document.items.text 给短标题、children 给一句证据或影响。"
    "简短并列背景可各写一个有标题的 finding。需逐项比较的改进方案用 record_set，表后只补充表中看不出的信息。"
    "这些内容仅在服务于提问且有原文依据时选用；保留影响理解的条件。"
    "章节标题直接点明主题，每项只讲一个重点。并列事实优先使用 document.items，步骤有顺序时保留序号；"
    "步骤写进列表时，正文不要再重复这串步骤。短答不加栏目，复杂问题按实际需要选主题、对照表、背景或行动；不按固定目录填空。"
    "同口径的对象、参数、问题与依据适合横向对照时用聊天表格；保留单位、条件和来源，每表只解决一个比较问题。"
    "表格逐行独立核验。表名用各行共享的维度，例如“包装与接收窗口”；具体对象放在各自行，"
    "仅在证据确实支持时才把数量、范围或跨行比较写入标题。"
    "建议与事实分开。有轻重缓急的依据时可按 P0 / P1 / P2 分组，并说清理由；不得虚构优先级、期限、责任人或文件统计。"
    "提交前自查：首段能否单独回答问题？标题是否指出重点？表格每列是否对比较有用？"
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
