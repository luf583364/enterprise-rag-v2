"""Conservative token estimates for answer-budget planning.

These functions estimate rather than tokenize. 默认误差约 ±25%，并对中文偏保守
（略高估）以降低上下文溢出风险；两个比例均为可调常量，Batch 3 将使用真实
GLM ``usage`` 校准。
"""

from __future__ import annotations

import math

_CJK_TOKENS_PER_CHAR = 0.75
_OTHER_TOKENS_PER_CHAR = 0.25
_MESSAGE_OVERHEAD_TOKENS = 4


def estimate_tokens(text: str) -> int:
    """Estimate tokens without IO; invalid values are treated as empty text."""

    if not isinstance(text, str) or not text:
        return 0
    cjk_chars = sum(1 for char in text if _is_cjk_or_fullwidth(char))
    other_chars = sum(1 for char in text if not _is_cjk_or_fullwidth(char))
    estimate = (
        cjk_chars * _CJK_TOKENS_PER_CHAR
        + other_chars * _OTHER_TOKENS_PER_CHAR
    )
    return max(1, math.ceil(estimate))


def estimate_messages_tokens(parts: list[str]) -> int:
    """Estimate a message sequence, including a fixed framing cost per part."""

    if not isinstance(parts, list):
        return 0
    return sum(estimate_tokens(part) + _MESSAGE_OVERHEAD_TOKENS for part in parts)


def _is_cjk_or_fullwidth(char: str) -> bool:
    codepoint = ord(char)
    return (
        0x3400 <= codepoint <= 0x9FFF
        or 0xF900 <= codepoint <= 0xFAFF
        or 0x3000 <= codepoint <= 0x303F
        or 0xFF00 <= codepoint <= 0xFFEF
    )
