"""Application boundary for the optional context-budget shadow compiler."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.domain.context.budget import ContextBudgetPlanV1, compile_context_budget_plan


def compile_context_budget_shadow(
    *,
    enabled: bool,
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
) -> ContextBudgetPlanV1 | None:
    """Return no artifact when disabled; otherwise delegate to the pure compiler."""

    if not enabled:
        return None
    return compile_context_budget_plan(
        request_id=request_id,
        workspace_trace_id=workspace_trace_id,
        query_type=query_type,
        query=query,
        memory_tokens=memory_tokens,
        total_memory_turns=total_memory_turns,
        selected_memory_turns=selected_memory_turns,
        query_policy=query_policy,
        generation=generation,
        context=context,
        working_memory=working_memory,
    )
