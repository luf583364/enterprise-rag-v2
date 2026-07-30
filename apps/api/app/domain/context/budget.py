"""Deterministic, side-effect-free context budget planning."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.tokens.budget import resolve_generation_budget_limits
from app.domain.tokens.estimator import estimate_tokens

CONTEXT_BUDGET_SCHEMA_VERSION = "context_budget_plan.v1"
_DEFAULT_MEMORY_BUDGET_TOKENS = 4000
_DEFAULT_EVIDENCE_BUDGET_TOKENS = 16000


class ContextBudgetPlanV1(BaseModel):
    """Safe budget snapshot; it deliberately excludes raw query and evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["context_budget_plan.v1"] = CONTEXT_BUDGET_SCHEMA_VERSION
    request_id: str
    workspace_trace_id: str | None = None
    query_type: str
    estimator: Literal["heuristic_v1"] = "heuristic_v1"
    shadow: Literal[True] = True
    model_context_limit_tokens: int = Field(ge=0)
    output_reserve_tokens: int = Field(ge=0)
    safety_margin_tokens: int = Field(ge=0)
    available_input_tokens: int = Field(ge=0)
    query_tokens: int = Field(ge=0)
    memory_tokens: int = Field(ge=0)
    memory_budget_tokens: int = Field(ge=0)
    evidence_budget_tokens: int = Field(ge=0)
    configured_evidence_budget_tokens: int = Field(ge=0)
    estimated_input_tokens: int = Field(ge=0)
    selected_memory_turns: int = Field(ge=0)
    dropped_memory_turns: int = Field(ge=0)
    overflow: bool = False
    reason_codes: tuple[str, ...] = ()


def compile_context_budget_plan(
    *,
    request_id: str,
    workspace_trace_id: str | None,
    query_type: str,
    query: str,
    memory_tokens: int,
    total_memory_turns: int,
    selected_memory_turns: int,
    query_policy: Mapping[str, Any],
    generation: Mapping[str, Any],
    context: Mapping[str, Any],
    working_memory: Mapping[str, Any],
) -> ContextBudgetPlanV1:
    """Compile a deterministic shadow plan without changing runtime selection."""

    limits = resolve_generation_budget_limits(
        query_type=query_type,
        query_policy=query_policy,
        generation=generation,
        context=context,
    )
    output_reserve = min(limits.desired_output_tokens, limits.hard_max_tokens)
    available_input = max(
        0,
        limits.model_context_limit_tokens - output_reserve - limits.safety_margin_tokens,
    )
    query_tokens = estimate_tokens(query)
    normalized_memory_tokens = max(_integer(memory_tokens, 0), 0)
    normalized_total_turns = max(_integer(total_memory_turns, 0), 0)
    normalized_selected_turns = max(_integer(selected_memory_turns, 0), 0)
    estimated_input = query_tokens + normalized_memory_tokens
    memory_budget = _positive(
        working_memory.get("max_memory_tokens"),
        _DEFAULT_MEMORY_BUDGET_TOKENS,
    )
    policy = query_policy.get(query_type)
    policy_mapping = policy if isinstance(policy, Mapping) else {}
    configured_evidence_budget = _positive(
        policy_mapping.get("max_context_tokens"),
        _positive(
            context.get("max_context_tokens"),
            _DEFAULT_EVIDENCE_BUDGET_TOKENS,
        ),
    )
    remaining_input = max(0, available_input - estimated_input)
    evidence_budget = min(configured_evidence_budget, remaining_input)
    dropped_turns = max(0, normalized_total_turns - normalized_selected_turns)
    overflow = estimated_input > available_input
    reason_codes = ["CONTEXT_BUDGET_SHADOW"]
    if dropped_turns:
        reason_codes.append("MEMORY_SELECTION_DROPPED")
    if overflow:
        reason_codes.append("INPUT_BUDGET_EXCEEDED")
    if evidence_budget < configured_evidence_budget:
        reason_codes.append("EVIDENCE_BUDGET_CLAMPED")

    return ContextBudgetPlanV1(
        request_id=request_id,
        workspace_trace_id=workspace_trace_id,
        query_type=query_type,
        model_context_limit_tokens=limits.model_context_limit_tokens,
        output_reserve_tokens=output_reserve,
        safety_margin_tokens=limits.safety_margin_tokens,
        available_input_tokens=available_input,
        query_tokens=query_tokens,
        memory_tokens=normalized_memory_tokens,
        memory_budget_tokens=memory_budget,
        evidence_budget_tokens=evidence_budget,
        configured_evidence_budget_tokens=configured_evidence_budget,
        estimated_input_tokens=estimated_input,
        selected_memory_turns=normalized_selected_turns,
        dropped_memory_turns=dropped_turns,
        overflow=overflow,
        reason_codes=tuple(reason_codes),
    )


def _positive(value: Any, default: int) -> int:
    parsed = _integer(value, default)
    return parsed if parsed > 0 else default


def _integer(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default
