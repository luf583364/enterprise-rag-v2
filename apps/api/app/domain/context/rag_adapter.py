"""Compatibility view of a shared ContextPacket for the existing RAG path."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.agent_run.models import ContextPacket
from app.domain.context.query_plan import QueryPlan
from app.schemas.chat import ChatTurn


@dataclass(frozen=True)
class RagConversationContext:
    context_packet_id: str
    effective_query: str
    query_plan: QueryPlan
    recent_window: list[ChatTurn]
    selected_turns: list[ChatTurn]


class RagConversationContextAdapter:
    """Expose precomputed context only; this class must never select memory."""

    def adapt(self, packet: ContextPacket) -> RagConversationContext:
        return RagConversationContext(
            context_packet_id=packet.context_packet_id,
            effective_query=packet.effective_query,
            query_plan=packet.query_plan,
            recent_window=packet.recent_window,
            selected_turns=packet.selected_turns,
        )
