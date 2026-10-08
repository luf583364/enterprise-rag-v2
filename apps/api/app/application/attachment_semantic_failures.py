"""Safe, typed projection of attachment model transport failures."""

from __future__ import annotations

from collections.abc import Mapping


def attachment_semantic_failure_reason(
    error: Exception,
    *,
    timeout_reason: str,
    unavailable_reason: str,
    typed_reasons: Mapping[str, str] | None = None,
) -> str:
    """Project only allowlisted model codes without exposing provider details."""

    current: BaseException | None = error
    seen: set[int] = set()
    matched: str | None = None
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        code = getattr(current, "code", None)
        candidate = code if isinstance(code, str) else str(current).strip()
        if candidate == "egress_source_denied":
            return "ATTACHMENT_SOURCE_EGRESS_DENIED"
        if candidate == "MODEL_PROVIDER_TIMEOUT":
            return timeout_reason
        if typed_reasons and candidate in typed_reasons:
            matched = typed_reasons[candidate]
        current = current.__cause__ or current.__context__
    return matched or unavailable_reason


def attachment_failure_message(reason_codes: tuple[str, ...]) -> str:
    """Describe a known failure without exposing provider text or source details."""
    if "ATTACHMENT_SOURCE_EGRESS_DENIED" in reason_codes:
        return "附件的云端分析许可不可用或已到期，请更新该附件的许可后重试。"
    operations = ("PROPOSAL", "PROPOSAL_RETRY", "PROPOSAL_REPAIR", "VERIFIER")
    if any(f"ATTACHMENT_SEMANTIC_{op}_TIMEOUT" in reason_codes for op in operations):
        return "附件分析模型响应超时，本次未生成可交付的分析结果。请稍后重试。"
    if any(f"ATTACHMENT_SEMANTIC_{op}_RESPONSE_INVALID" in reason_codes for op in operations):
        return "附件分析模型返回的格式不符合要求，本次未生成可交付的分析结果。请重试。"
    return "附件分析未能完成，本次未生成可交付的分析结果，请查看处理详情。"


__all__ = ["attachment_semantic_failure_reason", "attachment_failure_message"]
