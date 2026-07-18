"""Minimal, safe continuation state for a request that needs user input."""

from __future__ import annotations

from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.models import AgentRunEnvelope


class PendingClarificationState(BaseModel):
    """Stores only run identity and missing slots, never tool results."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    clarification_id: str = Field(default_factory=lambda: str(uuid4()))
    envelope: AgentRunEnvelope
    context_packet_id: str
    missing_slots: list[str]

    @classmethod
    def create(
        cls,
        *,
        envelope: AgentRunEnvelope,
        context_packet_id: str,
        missing_slots: list[str],
    ) -> "PendingClarificationState":
        return cls(
            envelope=envelope,
            context_packet_id=context_packet_id,
            missing_slots=list(dict.fromkeys(slot for slot in missing_slots if slot)),
        )

    def resume(self, *, envelope: AgentRunEnvelope, user_message: str) -> str:
        if envelope.session_id != self.envelope.session_id:
            raise ValueError("clarification may only resume in the same session")
        return user_message.strip()
