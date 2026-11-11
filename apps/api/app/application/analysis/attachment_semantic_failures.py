"""Safe, typed projection of attachment model transport failures."""

from __future__ import annotations

from collections.abc import Mapping
import re

from pydantic import ValidationError


def attachment_failure_reason_codes(error: Exception) -> tuple[str, ...]:
    """Keep typed causes, never exception messages, validator inputs or provider bodies."""
    codes: list[str] = []
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen and len(seen) < 8:
        seen.add(id(current))
        nested = getattr(current, "reason_codes", ())
        candidates = (
            getattr(current, "code", None),
            *(nested if isinstance(nested, (list, tuple)) else ()),
        )
        codes.extend(
            code
            for code in candidates
            if isinstance(code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,127}", code)
        )
        if isinstance(current, ValidationError):
            fields = {
                "attachment_bindings",
                "input_sources",
                "document_lineages",
                "conversation_sources",
            }
            if current.title == "ModelCallSources":
                for issue in current.errors(
                    include_input=False, include_context=False, include_url=False
                ):
                    if (
                        issue["type"] == "too_long"
                        and len(issue["loc"]) == 1
                        and issue["loc"][0] in fields
                    ):
                        codes.append(f"MODEL_SOURCE_{issue['loc'][0].upper()}_LIMIT_EXCEEDED")
                codes.append("MODEL_SOURCE_CONTRACT_INVALID")
            else:
                codes.append("ATTACHMENT_CONTRACT_VALIDATION_FAILED")
        elif isinstance(current, TimeoutError):
            codes.append("STEP_TIMEOUT")
        current = current.__cause__ or current.__context__
    return tuple(dict.fromkeys(codes))[:32] or ("ATTACHMENT_INTERNAL_ERROR",)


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
        if isinstance(current, TimeoutError) or candidate == "MODEL_PROVIDER_TIMEOUT":
            return timeout_reason
        if typed_reasons and candidate in typed_reasons:
            matched = typed_reasons[candidate]
        current = current.__cause__ or current.__context__
    return matched or unavailable_reason


def attachment_failure_message(reason_codes: tuple[str, ...]) -> str:
    """Describe a known failure without exposing provider text or source details."""
    if "ATTACHMENT_SOURCE_EGRESS_DENIED" in reason_codes:
        return (
            "附件的云端分析许可不可用或已到期。文件已解析不代表已获准发送至云端。"
            "请由具有外发许可管理权限的管理员，为此文件配置当前接收服务的“附件分析”用途许可后重试。"
        )
    operations = ("PROPOSAL", "PROPOSAL_RETRY", "PROPOSAL_REPAIR", "VERIFIER")
    if any(f"ATTACHMENT_SEMANTIC_{op}_RESPONSE_INCOMPLETE" in reason_codes for op in operations):
        return "附件分析模型未返回完整正文，本次未生成可交付的分析结果。请重试；若仍失败，请查看处理详情。"
    if any(f"ATTACHMENT_SEMANTIC_{op}_OUTPUT_BUDGET_EXCEEDED" in reason_codes for op in operations):
        return (
            "附件分析模型达到输出长度上限，结果未完成。本次未生成可交付的分析结果，请查看处理详情。"
        )
    if any(f"ATTACHMENT_SEMANTIC_{op}_TIMEOUT" in reason_codes for op in operations):
        return "附件分析模型响应超时，本次未生成可交付的分析结果。请稍后重试。"
    if any(f"ATTACHMENT_SEMANTIC_{op}_PROVIDER_REJECTED" in reason_codes for op in operations):
        return "模型服务拒绝了附件分析请求，尚未获得可核验的回答。请查看处理详情。"
    if any(f"ATTACHMENT_SEMANTIC_{op}_RESPONSE_INVALID" in reason_codes for op in operations):
        return "附件分析模型返回的格式不符合要求，本次未生成可交付的分析结果。请重试。"
    return "附件分析未能完成，本次未生成可交付的分析结果，请查看处理详情。"


__all__ = ["attachment_semantic_failure_reason", "attachment_failure_message"]
