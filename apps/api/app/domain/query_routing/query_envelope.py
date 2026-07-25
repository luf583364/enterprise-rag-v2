"""Immutable server-owned input contract for the Query Routing layer."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

QUERY_ENVELOPE_SCHEMA_VERSION = "query-envelope.v1"

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ContractId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class ContractModel(BaseModel):
    """Base for versioned boundary DTOs: unknown fields and mutation are forbidden."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class RequestedResources(ContractModel):
    """Untrusted resource preferences, never an authorization grant."""

    knowledge_base_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    document_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)
    attachment_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)


class DeliveryPreference(ContractModel):
    mode: Literal["answer", "analysis", "report"]
    stream: bool
    export_formats: tuple[Literal["pdf", "xlsx"], ...] = Field(
        default_factory=tuple,
        max_length=2,
    )


class RequestContext(ContractModel):
    request_id: ContractId
    trace_id: ContractId
    root_span_id: ContractId
    received_at: datetime
    client_correlation_id: ContractId | None = None

    @field_validator("received_at")
    @classmethod
    def _received_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("received_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _request_id_is_trace_id(self) -> "RequestContext":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id during compatibility rollout")
        return self


class ActorContext(ContractModel):
    actor_id: ContractId
    role: NonEmptyStr
    department: NonEmptyStr | None = None
    auth_session_id: ContractId
    identity_version: NonEmptyStr


class ConversationContext(ContractModel):
    conversation_session_id: ContractId
    message_store_revision: int = Field(ge=0)
    history_source: Literal["server"] = "server"


class QueryInput(ContractModel):
    raw_query: str = Field(min_length=1, max_length=16_000)
    locale: NonEmptyStr
    timezone: NonEmptyStr

    @field_validator("raw_query")
    @classmethod
    def _raw_query_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("raw_query must not be blank")
        return value


class RuntimeSnapshot(ContractModel):
    release_id: NonEmptyStr
    configuration_version: NonEmptyStr
    capability_registry_version: NonEmptyStr
    standard_business_model_version: NonEmptyStr
    data_profile_version: NonEmptyStr
    source_binding_version: NonEmptyStr


class ReplayPolicy(ContractModel):
    trace_detail_level: NonEmptyStr
    restricted_snapshot_enabled: bool


class QueryEnvelope(ContractModel):
    """Frozen, server-derived ingress accepted by Query Routing."""

    schema_version: Literal[QUERY_ENVELOPE_SCHEMA_VERSION] = QUERY_ENVELOPE_SCHEMA_VERSION
    request_context: RequestContext
    actor_context: ActorContext
    conversation_context: ConversationContext
    query_input: QueryInput
    workspace_preference: Literal["auto", "knowledge", "business"]
    requested_resources: RequestedResources = Field(default_factory=RequestedResources)
    delivery_preference: DeliveryPreference
    runtime_snapshot: RuntimeSnapshot
    replay_policy: ReplayPolicy
