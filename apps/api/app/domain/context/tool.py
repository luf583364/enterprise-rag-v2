"""Top-level composition of the existing transient-memory and query-plan logic."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.query_plan import QueryPlan
from app.domain.context.working_memory import WorkingMemorySelection, select_working_memory
from app.domain.context.window import select_memory_window
from app.schemas.chat import ChatTurn


class ConversationContextTool:
    """Build exactly one reusable packet without changing selection algorithms."""

    def __init__(
        self,
        *,
        window_selector: Callable[..., list[ChatTurn]] | None = None,
        memory_selector: Callable[..., WorkingMemorySelection] | None = None,
        query_agent: ConversationQueryAgent | Any | None = None,
        memory_config: Mapping[str, Any] | None = None,
    ) -> None:
        self._window_selector = window_selector or select_memory_window
        self._memory_selector = memory_selector or select_working_memory
        self._query_agent = query_agent or ConversationQueryAgent()
        self._memory_config = memory_config or {}

    def build_packet(
        self,
        *,
        envelope: AgentRunEnvelope,
        full_history: list[ChatTurn],
        query_plan: QueryPlan | None = None,
    ) -> ContextPacket:
        recent_window = self._window_selector(
            full_history,
            max_rounds=_memory_rounds(self._memory_config),
        )
        selection = self._memory_selector(
            envelope.raw_query,
            recent_window,
            config=self._memory_config,
        )
        plan = query_plan or self._query_agent.plan(
            envelope.raw_query,
            full_history,
            recent_window,
            selection.selected_turns,
        )
        return ContextPacket(
            envelope=envelope,
            effective_query=plan.effective_query or plan.raw_query,
            query_plan=plan,
            selected_turns=list(selection.selected_turns),
            recent_window=list(recent_window),
            memory_summary=selection.memory_summary,
            selection_mode=selection.selection_mode,
            relevance_reason=selection.relevance_reason,
            total_turns=selection.total_turns,
            selected_count=selection.selected_count,
            memory_tokens=selection.memory_tokens,
            mode=_packet_mode(plan),
        )


def _memory_rounds(config: Mapping[str, Any]) -> int:
    value = config.get("max_effective_turns", 5)
    if isinstance(value, bool):
        return 5
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return 5
    return parsed if parsed > 0 else 5


def _packet_mode(plan: QueryPlan) -> str:
    if plan.action == "memory_read":
        return "history_recall"
    if plan.action == "clarify":
        return "clarification"
    return "normal"
