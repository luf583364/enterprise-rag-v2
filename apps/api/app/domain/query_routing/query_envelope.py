"""Immutable server-owned input contract for the Query Routing layer."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.domain.network_policy.contracts import ResolvedNetworkContextV1

QUERY_ENVELOPE_SCHEMA_VERSION = "query-envelope.v1"
QUERY_ENVELOPE_V2_SCHEMA_VERSION = "query-envelope.v2"
QUERY_ENVELOPE_V3_SCHEMA_VERSION = "query-envelope.v3"

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ContractId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class ContractModel(BaseModel):
    """Base for versioned boundary DTOs: unknown fields and mutation are forbidden."""

    model_config = ConfigDict(extra="forbid", frozen=True)


ResourceSelectionMode = Literal["auto", "scoped", "all_authorized"]


class RequestedResources(ContractModel):
    """Untrusted resource preferences, never an authorization grant."""

    selection_mode: ResourceSelectionMode = "auto"
    knowledge_base_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    document_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)
    attachment_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)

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
    def _selection_mode_matches_requested_scope(self) -> "RequestedResources":
        has_resources = bool(self.knowledge_base_ids or self.document_ids or self.attachment_refs)
        if self.selection_mode == "scoped" and not has_resources:
            raise ValueError("scoped resource selection requires at least one resource")
        if self.selection_mode != "scoped" and has_resources:
            raise ValueError("only scoped resource selection accepts explicit resources")
        return self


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
    # Compatibility/replay projection only.  It is never a permission source;
    # formal authorization is bound by ``authorization_revision`` and resolved
    # from RoleAssignment/RoleCapability persistence at security boundaries.
    role: NonEmptyStr
    authorization_revision: int = Field(default=0, ge=0)
    formal_role_keys: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    department: NonEmptyStr | None = None
    primary_department_id: ContractId | None = None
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


class AnalysisOutputArtifactRefV2(ContractModel):
    """Untrusted selection of one exact historical AnalysisOutput revision."""

    artifact_id: ContractId
    artifact_schema_version: NonEmptyStr
    revision: int = Field(ge=1)
    artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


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


class QueryEnvelopeV2(QueryEnvelope):
    """Additive ingress used only when a report selects historical analysis."""

    schema_version: Literal[QUERY_ENVELOPE_V2_SCHEMA_VERSION] = QUERY_ENVELOPE_V2_SCHEMA_VERSION
    requested_analysis_output_ref: AnalysisOutputArtifactRefV2

    @model_validator(mode="after")
    def _historical_analysis_is_a_report_request(self) -> "QueryEnvelopeV2":
        if self.delivery_preference.mode != "report":
            raise ValueError("historical AnalysisOutput selection requires report delivery")
        return self


class QueryEnvelopeV3(QueryEnvelope):
    """Server-resolved network binding, preserving optional historical selection."""

    schema_version: Literal[QUERY_ENVELOPE_V3_SCHEMA_VERSION] = QUERY_ENVELOPE_V3_SCHEMA_VERSION
    network_context: ResolvedNetworkContextV1
    requested_analysis_output_ref: AnalysisOutputArtifactRefV2 | None = None

    @model_validator(mode="after")
    def _network_context_matches_envelope(self) -> "QueryEnvelopeV3":
        if (
            self.requested_analysis_output_ref is not None
            and self.delivery_preference.mode != "report"
        ):
            raise ValueError("historical AnalysisOutput selection requires report delivery")
        context = self.network_context
        if (
            context.actor_id != self.actor_context.actor_id
            or context.auth_session_id != self.actor_context.auth_session_id
            or context.authorization_revision != self.actor_context.authorization_revision
            or context.conversation_session_id != self.conversation_context.conversation_session_id
            or context.request_id != self.request_context.request_id
            or context.trace_id != self.request_context.trace_id
            or context.release_id != self.runtime_snapshot.release_id
            or context.data_profile_version != self.runtime_snapshot.data_profile_version
            or context.source_binding_version != self.runtime_snapshot.source_binding_version
        ):
            raise ValueError("network context does not match the trusted envelope")
        return self


class SalesDataQueryV1(ContractModel):
    """Untrusted semantic selection; neither SQL nor an authorization grant."""

    schema_version: Literal["sales-data-query.v1"] = "sales-data-query.v1"
    rule_id: Literal["sales_order_count", "sales_amount_total", "sales_actual_payable_total"]
    rule_version: Literal["1"] = "1"
    definition_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    period_start: date
    period_end_exclusive: date
    granularity: Literal["month"] = "month"

    @model_validator(mode="after")
    def _approved_period(self) -> "SalesDataQueryV1":
        if (
            self.period_start.day != 1
            or self.period_end_exclusive.day != 1
            or not date(2024, 1, 1)
            <= self.period_start
            < self.period_end_exclusive
            <= date(2026, 1, 1)
        ):
            raise ValueError("LF queries require complete months within 2024–2025")
        return self


class LogisticsDataQueryV1(SalesDataQueryV1):
    schema_version: Literal["logistics-data-query.v1"] = "logistics-data-query.v1"
    rule_id: Literal["shipment_count", "delivery_quantity_total"]


class PeriodDataQueryV1(ContractModel):
    schema_version: Literal["period-data-query.v1"] = "period-data-query.v1"
    rule_id: Literal[
        "period_sales_volume",
        "period_logistics_overview",
        "period_sales_amount",
        "period_sales_orders",
        "period_sales_payable",
    ]
    rule_version: Literal["1"] = "1"
    definition_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    period_start: date
    period_end_exclusive: date
    granularity: Literal["day", "week", "month"]

    @model_validator(mode="after")
    def _period(self):
        days = (self.period_end_exclusive - self.period_start).days
        if days <= 0 or days > 731:
            raise ValueError("invalid period length")
        if self.granularity == "day" and days != 1:
            raise ValueError("select one business day")
        if self.granularity == "week" and (days != 7 or self.period_start.weekday() != 0):
            raise ValueError("select a Monday to Sunday week")
        if self.granularity == "month" and (
            self.period_start.day != 1 or self.period_end_exclusive.day != 1
        ):
            raise ValueError("select complete months")
        return self


class StructuredDataQueryEnvelopeV1(QueryEnvelope):
    """Authenticated, memory-free Routing ingress for a published data rule."""

    schema_version: Literal["structured-data-query-envelope.v1"] = (
        "structured-data-query-envelope.v1"
    )
    conversation_context: None = None
    data_query: SalesDataQueryV1 | LogisticsDataQueryV1 | PeriodDataQueryV1

    @model_validator(mode="after")
    def _structured_scope(self) -> "StructuredDataQueryEnvelopeV1":
        if (
            self.workspace_preference != "business"
            or self.requested_resources != RequestedResources(selection_mode="all_authorized")
            or self.delivery_preference != DeliveryPreference(mode="analysis", stream=False)
        ):
            raise ValueError("structured query requires business-only, nonstreaming analysis")
        return self


def has_historical_analysis_ref(envelope: QueryEnvelope) -> bool:
    return (
        isinstance(envelope, (QueryEnvelopeV2, QueryEnvelopeV3))
        and envelope.requested_analysis_output_ref is not None
    )
