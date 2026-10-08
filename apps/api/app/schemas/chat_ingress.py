"""Untrusted external input contract for the QueryEnvelope v1 boundary."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.domain.query_routing.pending_state import PendingRouteResume
from app.domain.network_policy.contracts import AnswerMethod
from app.domain.query_routing.query_envelope import (
    AnalysisOutputArtifactRefV2,
    ResourceSelectionMode,
)

CHAT_INGRESS_CONTRACT_VERSION = "chat-ingress.v1"
CHAT_INGRESS_V2_CONTRACT_VERSION = "chat-ingress.v2"
CHAT_INGRESS_V3_CONTRACT_VERSION = "chat-ingress.v3"

IngressId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class IngressModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IngressHistoryTurn(IngressModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=32_000)


class RequestedResourcesInput(IngressModel):
    """Requested scope only; IDs in this DTO never grant access."""

    selection_mode: ResourceSelectionMode = "auto"
    knowledge_base_ids: tuple[IngressId, ...] = Field(default_factory=tuple, max_length=32)
    document_ids: tuple[IngressId, ...] = Field(default_factory=tuple, max_length=128)
    attachment_refs: tuple[IngressId, ...] = Field(default_factory=tuple, max_length=32)

    @model_validator(mode="before")
    @classmethod
    def _infer_legacy_explicit_scope(cls, value: object) -> object:
        if not isinstance(value, dict) or "selection_mode" in value:
            return value
        has_resources = any(
            value.get(field) for field in ("knowledge_base_ids", "document_ids", "attachment_refs")
        )
        return {**value, "selection_mode": "scoped" if has_resources else "auto"}

    @model_validator(mode="after")
    def _selection_mode_matches_requested_scope(self) -> "RequestedResourcesInput":
        has_resources = bool(self.knowledge_base_ids or self.document_ids or self.attachment_refs)
        if self.selection_mode == "scoped" and not has_resources:
            raise ValueError("scoped resource selection requires at least one resource")
        if self.selection_mode != "scoped" and has_resources:
            raise ValueError("only scoped resource selection accepts explicit resources")
        return self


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
    requested_resources: RequestedResourcesInput = Field(default_factory=RequestedResourcesInput)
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


class ChatIngressRequestV2(ChatIngressRequest):
    """Additive ingress used only for an exact historical AnalysisOutput selection."""

    contract_version: Literal[CHAT_INGRESS_V2_CONTRACT_VERSION]
    # Exact client selection only. Resolution and authorization remain
    # server-owned and occur after QueryEnvelope construction.
    requested_analysis_output_ref: AnalysisOutputArtifactRefV2

    @model_validator(mode="after")
    def _historical_analysis_requires_report(self) -> "ChatIngressRequestV2":
        if self.delivery_preference.mode != "report":
            raise ValueError("historical AnalysisOutput selection requires report delivery")
        return self


class ChatIngressRequestV3(ChatIngressRequest):
    contract_version: Literal[CHAT_INGRESS_V3_CONTRACT_VERSION]
    network_contract_version: Literal["network-policy.v1"]
    answer_method: AnswerMethod
    expected_network_binding_revision: int = Field(strict=True, ge=0)
    requested_analysis_output_ref: AnalysisOutputArtifactRefV2 | None = None

    @model_validator(mode="after")
    def _historical_analysis_requires_report(self) -> "ChatIngressRequestV3":
        if (
            self.requested_analysis_output_ref is not None
            and self.delivery_preference.mode != "report"
        ):
            raise ValueError("historical AnalysisOutput selection requires report delivery")
        return self
