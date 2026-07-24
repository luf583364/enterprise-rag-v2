"""Deterministic output-token budgets for grounded answer generation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.domain.tokens.estimator import estimate_tokens

_DEFAULT_MAX_OUTPUT_TOKENS = 4096
_DEFAULT_HARD_MAX_TOKENS = 16384
_DEFAULT_MODEL_CONTEXT_LIMIT = 128000
_DEFAULT_SAFETY_MARGIN_TOKENS = 2000
_MIN_OUTPUT_TOKENS = 256


@dataclass(frozen=True)
class GenerationBudget:
    max_output_tokens: int
    prompt_tokens_estimate: int
    clamped: bool
    continuation_output_tokens: int


def build_generation_budget(
    *,
    query_type: str,
    prompt: str,
    query_policy: Mapping[str, Any],
    generation: Mapping[str, Any],
    context: Mapping[str, Any],
) -> GenerationBudget:
    """Build a conservative per-request output budget without performing IO."""

    policy = query_policy.get(query_type)
    policy_mapping = policy if isinstance(policy, Mapping) else {}
    default_output = _positive(generation.get("default_max_tokens"), _DEFAULT_MAX_OUTPUT_TOKENS)
    desired = _positive(policy_mapping.get("max_output_tokens"), default_output)
    hard_max = _positive(generation.get("hard_max_tokens"), _DEFAULT_HARD_MAX_TOKENS)
    model_context_limit = _positive(
        context.get("model_context_limit"), _DEFAULT_MODEL_CONTEXT_LIMIT
    )
    safety_margin = _positive(context.get("safety_margin_tokens"), _DEFAULT_SAFETY_MARGIN_TOKENS)
    prompt_estimate = estimate_tokens(prompt)
    available = model_context_limit - prompt_estimate - safety_margin
    max_output = max(_MIN_OUTPUT_TOKENS, min(desired, hard_max, available))
    total_output_limit = max(_MIN_OUTPUT_TOKENS, min(hard_max, available))
    continuation_output = max(
        0,
        min(max_output, total_output_limit - max_output),
    )
    return GenerationBudget(
        max_output_tokens=max_output,
        prompt_tokens_estimate=prompt_estimate,
        clamped=max_output < desired,
        continuation_output_tokens=continuation_output,
    )


def _positive(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return parsed if parsed > 0 else default
