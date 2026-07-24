"""Untrusted external input contract for the QueryEnvelope v1 boundary."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.domain.query_routing.pending_state import PendingRouteResume

CHAT_INGRESS_CONTRACT_VERSION = "chat-ingress.v1"

IngressId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class IngressModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IngressHistoryTurn(IngressModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=32_000)


class RequestedResourcesInput(IngressModel):
    """Requested scope only; IDs in this DTO never grant access."""

    knowledge_base_ids: tuple[IngressId, ...] = Field(default_factory=tuple, max_length=32)
    document_ids: tuple[IngressId, ...] = Field(default_factory=tuple, max_length=128)
    attachment_refs: tuple[IngressId, ...] = Field(default_factory=tuple, max_length=32)


class DeliveryPreferenceInput(IngressModel):
    mode: Literal["answer", "analysis", "report"]
    stream: bool
    export_formats: tuple[Literal["pdf", "xlsx"], ...] = Field(
        default_factory=tuple,
        max_length=2,
    )


class ChatIngressRequest(IngressModel):
    """The only client-owned values accepted before server trust resolution."""

    contract_version: Literal[CHAT_INGRESS_CONTRACT_VERSION]
    message: str = Field(min_length=1, max_length=16_000)
    conversation_session_id: IngressId
    workspace_preference: Literal["auto", "knowledge", "business"]
    requested_resources: RequestedResourcesInput = Field(
        default_factory=RequestedResourcesInput
    )
    delivery_preference: DeliveryPreferenceInput
    client_correlation_id: str | None = Field(default=None, min_length=1, max_length=64)
    # Untrusted bearer credential. Query Routing validates it against the
    # trusted actor/session from QueryEnvelope; it never becomes authority.
    clarification_resume: PendingRouteResume | None = None
    # Deprecated compatibility input. It remains untrusted and is never merged
    # into the actor-owned server transcript by QueryEnvelopeService.
    history: tuple[IngressHistoryTurn, ...] = Field(default_factory=tuple, max_length=100)

    @field_validator("message")
    @classmethod
    def _message_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank")
        return value
