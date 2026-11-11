"""Deterministic Query Routing strategy choice for temporary attachments."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal


AttachmentQueryStrategy = Literal["full_text", "targeted"]

_FULL_TEXT_RE = re.compile(
    "(?:全文|整份|完整|总体|概览|概括|总结|审查|风险|核心发现|行动建议|比较|对比|贡献|汇总|合计|前提|"
    "whole\\s+(?:document|workbook|file)|summari[sz]e|review|risks?)",
    flags=re.IGNORECASE,
)
_LOCATOR_RE = re.compile(
    "(?:第\\s*(?:[0-9]+|一|二|三|四|五|六|七|八|九|十|百|千|零|〇)+\\s*(?:章|节|条|款|页)|"
    "(?:表|sheet|工作表)\\s*[0-9A-Za-z一二三四五六七八九十]+|"
    "(?:第\\s*[0-9]+\\s*行)|"
    "(?:(?:article|clause|section|page|row)\\s*[0-9]+)|"
    "(?:table\\s+[A-Za-z0-9_-]+(?:\\s+row\\s*[0-9]+)?))",
    flags=re.IGNORECASE,
)
_HEADING_RE = re.compile(
    "(?:heading|标题|章节|小节)\\s*[:：]?\\s*\\S+",
    flags=re.IGNORECASE,
)
_QUESTION_RE = re.compile("(?:怎么|如何|是什么|是否|多少|哪|一二三四五六七八九十条|规定|期限|责任)")

# Only an unqualified document-summary request may schedule reads without a
# model-selected scope. A section, topic, prohibition or compound task stays
# with the normal tool planner.
_DOCUMENT_SUMMARY = re.compile(
    r"(?:请|帮我|请帮我)?(?:(?P<brief>简要|简短)|详细|全面|完整)?(?:总结|概括|概述|归纳)(?:一下|下)?"
    r"(?:(?:这份|这个|该|所选的?|上传的?|以下|整个|整份)|(?P<all_sources>全部|所有))?(?:附件|文件|文档|材料|手册|全文)"
    r"(?:\s*[（(《](?P<filename>[^\r\n（）。！？；，、《》]+\.[\w]{1,8})[）)》])?(?:的(?:主要内容|核心内容|要点))?"
    r"|(?:please\s+)?summari[sz]e\s+(?:(?P<all_english>all)\s+)?(?:(?:the|this|attached|entire|whole)\s+)*(?:documents?|files?|attachments?|manuals?)",
    re.IGNORECASE,
)


def requests_document_summary(
    query: str, *, multiple_sources: bool = False, include_brief: bool = True
) -> bool:
    match = _DOCUMENT_SUMMARY.fullmatch(query.strip().rstrip("。.!！").rstrip())
    return bool(
        match
        and (include_brief or not match["brief"])
        and (
            not multiple_sources
            or (not match["filename"] and (match["all_sources"] or match["all_english"]))
        )
    )


@dataclass(frozen=True, slots=True)
class AttachmentQueryStrategyDecision:
    strategy: AttachmentQueryStrategy
    reason_codes: tuple[str, ...]


def select_attachment_query_strategy(query: str) -> AttachmentQueryStrategyDecision:
    """Choose conservatively: only bounded questions may leave full-text analysis."""

    normalized = " ".join(str(query or "").strip().split())
    if _FULL_TEXT_RE.search(normalized):
        return AttachmentQueryStrategyDecision(
            strategy="full_text",
            reason_codes=("ATTACHMENT_FULL_TEXT_COMPOSITE_REQUEST",),
        )
    if _LOCATOR_RE.search(normalized) or _HEADING_RE.search(normalized):
        return AttachmentQueryStrategyDecision(
            strategy="targeted",
            reason_codes=(
                "ATTACHMENT_TARGETED_EXPLICIT_HEADING"
                if _HEADING_RE.search(normalized)
                else "ATTACHMENT_TARGETED_EXPLICIT_LOCATOR",
            ),
        )
    if _QUESTION_RE.search(normalized) and len(normalized) >= 4:
        return AttachmentQueryStrategyDecision(
            strategy="targeted",
            reason_codes=("ATTACHMENT_TARGETED_BOUNDED_TOPIC",),
        )
    return AttachmentQueryStrategyDecision(
        strategy="full_text",
        reason_codes=("ATTACHMENT_FULL_TEXT_AMBIGUOUS_REQUEST",),
    )


__all__ = [
    "AttachmentQueryStrategy",
    "AttachmentQueryStrategyDecision",
    "select_attachment_query_strategy",
]
