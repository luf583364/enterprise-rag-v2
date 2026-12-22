"""Bounded reading goals for an introduction to a named subject."""

import re
from enum import StrEnum
from typing import Annotated

from pydantic import Field


class OverviewPoint(StrEnum):
    IDENTITY = "主体定位"
    BUSINESS = "主要业务与产品"
    FOOTPRINT = "业务布局"
    CONTENT = "主要内容"
    APPLICABILITY = "适用范围"
    PROCEDURE = "办理流程"
    USE = "用途"
    FEATURES = "主要特征"
    OBJECTIVE = "项目目标"
    PROGRESS = "项目进展"

    @property
    def missing_code(self) -> str:
        return f"KNOWLEDGE_OVERVIEW_MISSING_{self.name}"


OverviewPoints = Annotated[tuple[OverviewPoint, ...], Field(max_length=3)]
OVERVIEW_PLANNING_GUIDANCE = (
    "对开放的主体介绍，在overview_points中从下列角度选最重要且互补的2到3项："
    + "、".join(OverviewPoint)
    + "。企业概况可选主体定位、主要业务与产品、业务布局；制度或产品按实际对象另选。"
    "具体事实、指定方面或比较问题留空。要点只指导核验，不添加实体、数据源或新的业务要求。"
)

# Keep the focus on a whole named subject. Remaining factual qualifiers stay in the original question.
_OVERVIEW_FRAME = re.compile(
    r"(?:请问|请|帮我|给我|能否|能不能|可以|想了解|我想|从知识库资料|根据资料|"
    r"简要|简单|详细|全面|整体|大致|系统地|介绍|说说|了解|一下|下|的|"
    r"基本情况|主要情况|整体情况|概况|概览|概述|简介|是什么公司|是家什么公司|"
    r"和|与|及|呢|吗|吧|啊|[，、。！？：:,.!?\s])+"
)


def is_subject_overview(question: str, subjects: tuple[str, ...]) -> bool:
    remainder = question
    for subject in sorted(set(subjects), key=len, reverse=True):
        if subject:
            remainder = remainder.replace(subject, "")
    return (
        remainder != question
        and bool(_OVERVIEW_FRAME.fullmatch(remainder))
        and any(
            cue in remainder
            for cue in ("介绍", "说说", "了解", "概况", "概览", "概述", "简介", "情况", "什么公司")
        )
    )
