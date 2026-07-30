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


@dataclass(frozen=True)
class GenerationBudgetLimits:
    """Resolved limits shared by generation and context-budget planning."""

    desired_output_tokens: int
    hard_max_tokens: int
    model_context_limit_tokens: int
    safety_margin_tokens: int


def resolve_generation_budget_limits(
    *,
    query_type: str,
    query_policy: Mapping[str, Any],
    generation: Mapping[str, Any],
    context: Mapping[str, Any],
) -> GenerationBudgetLimits:
    """Resolve configured limits without estimating or consuming prompt text."""

    policy = query_policy.get(query_type)
    policy_mapping = policy if isinstance(policy, Mapping) else {}
    default_output = _positive(
        generation.get("default_max_tokens"),
        _DEFAULT_MAX_OUTPUT_TOKENS,
    )
    return GenerationBudgetLimits(
        desired_output_tokens=_positive(
            policy_mapping.get("max_output_tokens"),
            default_output,
        ),
        hard_max_tokens=_positive(
            generation.get("hard_max_tokens"),
            _DEFAULT_HARD_MAX_TOKENS,
        ),
        model_context_limit_tokens=_positive(
            context.get("model_context_limit"),
            _DEFAULT_MODEL_CONTEXT_LIMIT,
        ),
        safety_margin_tokens=_positive(
            context.get("safety_margin_tokens"),
            _DEFAULT_SAFETY_MARGIN_TOKENS,
        ),
    )


def build_generation_budget(
    *,
    query_type: str,
    prompt: str,
    query_policy: Mapping[str, Any],
    generation: Mapping[str, Any],
    context: Mapping[str, Any],
) -> GenerationBudget:
    """Build a conservative per-request output budget without performing IO."""

    limits = resolve_generation_budget_limits(
        query_type=query_type,
        query_policy=query_policy,
        generation=generation,
        context=context,
    )
    prompt_estimate = estimate_tokens(prompt)
    available = limits.model_context_limit_tokens - prompt_estimate - limits.safety_margin_tokens
    max_output = max(
        _MIN_OUTPUT_TOKENS,
        min(limits.desired_output_tokens, limits.hard_max_tokens, available),
    )
    total_output_limit = max(_MIN_OUTPUT_TOKENS, min(limits.hard_max_tokens, available))
    continuation_output = max(
        0,
        min(max_output, total_output_limit - max_output),
    )
    return GenerationBudget(
        max_output_tokens=max_output,
        prompt_tokens_estimate=prompt_estimate,
        clamped=max_output < limits.desired_output_tokens,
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
