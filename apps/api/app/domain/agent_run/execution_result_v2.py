"""V2 contracts crossing the Execution -> Evidence boundary.

V1 value objects and compatibility payloads are reused explicitly.  The new
analytics payload is versioned behind a V2 envelope so V1 consumers never see
an undeclared discriminated-union member.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal, TypeAlias
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    BatchStatus,
    BudgetUsage,
    BusinessRecordsPayload,
    CapabilityRef,
    ContentSummary,
    ConversationContextPayload,
    DependencySummary,
    DocumentExcerptsPayload,
    ExecutionMetrics,
    ExecutionResultBatch,
    FailureSummary,
    Freshness,
    NodeRef,
    PlanRef,
    PolicyProof,
    RequestRef,
    RequirementBinding,
    SafeToolError,
    ScopeGrantRef,
    SourceProvenance,
    TemporalScope,
    ToolResultEnvelope,
    ToolResultStatus,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.agent_run.governed_analytics_query_spec import (
    GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION,
    GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION,
    GovernedAnalyticsQuerySpecV1,
    GovernedAnalyticsQuerySpecV2,
)
from app.domain.analytics.sales_model import (
    DimensionDefinitionRefV2,
    DimensionDefinitionV2,
    LogicalFieldRefV1,
    MetricDefinitionRefV2,
    MetricDefinitionV2,
    StatusPolicyDefinitionV1,
    TimeRoleDefinitionV1,
)
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateV1
from app.domain.analytics.source_binding import SourceBindingV2
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    FilterPolicyRefV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.skill_runtime.external_news import ExternalNewsResultsPayloadV1

TOOL_RESULT_V2_SCHEMA_VERSION = "tool-result.v2"
EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION = "execution-result-batch.v2"
ANALYTICS_DATA_VIEW_V1_PAYLOAD_KIND = "analytics_data_view.v1"
ANALYTICS_DATA_VIEW_V1_RESULT_SCHEMA_VERSION = "analytics-data-view.v1"
P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION = "analytics-data-view.p0-monthly-sales.v1"
SUPPORTED_ANALYTICS_RESULT_SCHEMA_VERSIONS = frozenset(
    {
        ANALYTICS_DATA_VIEW_V1_RESULT_SCHEMA_VERSION,
        P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION,
    }
)

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
CoordinateValue: TypeAlias = str | int | bool | None


class AnalyticsDimensionCoordinateV1(ContractModel):
    dimension_id: ContractId
    dimension_definition_version: NonEmptyStr
    coordinate_value: CoordinateValue

    @field_validator("coordinate_value", mode="before")
    @classmethod
    def _coordinate_rejects_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("analytics coordinates must not use float")
        return value

    @model_validator(mode="after")
    def _dimension_identity_is_safe(self) -> "AnalyticsDimensionCoordinateV1":
        _reject_unsafe_projection_identifier(self.dimension_id)
        return self


class AnalyticsComputationProvenanceV1(ContractModel):
    """Execution calculation metadata; this is not Analysis CalculationLineage."""

    formula_ref: MetricDefinitionRefV2
    input_observation_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=128)
    method_id: NonEmptyStr
    method_version: NonEmptyStr

    @model_validator(mode="after")
    def _inputs_are_unique(self) -> "AnalyticsComputationProvenanceV1":
        _assert_unique(self.input_observation_refs, "computation input observation refs")
        return self


class AnalyticsReportWindowV1(ContractModel):
    """Exact report data point bound by Execution and preserved for Evidence."""

    report_request_plan_ref: VersionedArtifactRefV1
    window_role: Literal["primary", "previous_period", "trend", "year_over_year"]
    period_type: Literal["day", "week", "month"]
    point_index: int = Field(ge=0)
    point_count: int = Field(ge=1, le=64)
    start_at: datetime
    end_at_exclusive: datetime
    timezone: NonEmptyStr

    @field_validator("start_at", "end_at_exclusive")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("report window timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _window_is_closed(self) -> "AnalyticsReportWindowV1":
        expected = (
            "report-request-plan.v2"
            if isinstance(self, AnalyticsReportWindowV2)
            else "report-request-plan.v1"
        )
        if self.report_request_plan_ref.artifact_schema_version != expected:
            raise ValueError("report window requires a ReportRequestPlanV1 ref")
        if self.point_index >= self.point_count:
            raise ValueError("report window point index exceeds point count")
        if self.end_at_exclusive <= self.start_at:
            raise ValueError("report window must have positive duration")
        try:
            zone = ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("report window timezone is invalid") from exc
        for field in ("start_at", "end_at_exclusive"):
            boundary = getattr(self, field)
            if (
                isinstance(boundary.tzinfo, ZoneInfo) and boundary.tzinfo.key != zone.key
            ) or boundary.astimezone(zone).utcoffset() != boundary.utcoffset():
                raise ValueError("report window boundary timezone mismatch")
            # JSON retains the offset, not the IANA object; preserve the instant and hash.
            object.__setattr__(self, field, boundary.astimezone(zone))
        return self


class AnalyticsReportWindowV2(AnalyticsReportWindowV1):
    """Exact V2 report point, retaining all V1 scope and time checks."""

    schema_version: Literal["analytics-report-window.v2"] = "analytics-report-window.v2"
    comparison: Literal["previous_equivalent", "year_over_year", "none"] = "previous_equivalent"


class AnalyticsObservationV1(ContractModel):
    observation_id: ContractId
    observation_kind: Literal["source_fact", "calculated"]
    metric_id: ContractId
    metric_definition_version: NonEmptyStr
    value_decimal: Decimal | None
    null_state: Literal["present", "missing", "not_applicable", "restricted"]
    unit_code: NonEmptyStr
    unit_semantics_status: Literal["confirmed", "unconfirmed", "not_applicable"]
    fact_grain: NonEmptyStr
    dedupe_key_refs: tuple[LogicalFieldRefV1, ...] = Field(min_length=1, max_length=16)
    source_logical_field_ref: LogicalFieldRefV1 | None = None
    dimension_coordinates: tuple[AnalyticsDimensionCoordinateV1, ...] = ()
    time_role_id: ContractId
    time_role_definition_version: NonEmptyStr
    period_start: date
    period_end: date
    timezone: NonEmptyStr
    report_window: AnalyticsReportWindowV2 | AnalyticsReportWindowV1 | None = None
    filter_policy_refs: tuple[FilterPolicyRefV2, ...] = Field(min_length=1, max_length=32)
    source_query_ref: VersionedArtifactRefV1
    source_provenance_refs: tuple[Sha256, ...] = Field(min_length=1, max_length=64)
    computation_provenance: AnalyticsComputationProvenanceV1 | None = None
    limitation_codes: tuple[NonEmptyStr, ...] = ()

    @field_validator("value_decimal", mode="before")
    @classmethod
    def _value_rejects_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("analytics values must use Decimal, not float")
        return value

    @field_validator("value_decimal")
    @classmethod
    def _value_is_finite(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("analytics Decimal values must be finite")
        return value

    @model_validator(mode="after")
    def _observation_is_closed(self) -> "AnalyticsObservationV1":
        if (self.null_state == "present") != (self.value_decimal is not None):
            raise ValueError("present null_state requires exactly one Decimal value")
        if self.period_end < self.period_start:
            raise ValueError("observation period_end cannot precede period_start")
        if self.report_window is not None:
            window = self.report_window
            if (
                self.period_start != window.start_at.date()
                or self.period_end != (window.end_at_exclusive - timedelta(microseconds=1)).date()
                or self.timezone != window.timezone
            ):
                raise ValueError("observation period must match its exact report window")
        _assert_unique(
            (item.dimension_id for item in self.dimension_coordinates),
            "dimension coordinates",
        )
        _assert_unique(
            (item.logical_field_id for item in self.dedupe_key_refs),
            "dedupe key refs",
        )
        _assert_unique(
            (item.filter_policy_id for item in self.filter_policy_refs),
            "filter policy refs",
        )
        _assert_unique(self.source_provenance_refs, "source provenance refs")
        _assert_unique(self.limitation_codes, "observation limitation codes")
        if self.observation_kind == "calculated" and self.computation_provenance is None:
            raise ValueError("calculated observations require computation provenance")
        if self.observation_kind == "source_fact" and self.computation_provenance is not None:
            raise ValueError("source facts cannot carry computation provenance")
        if self.unit_semantics_status == "unconfirmed" and not self.limitation_codes:
            raise ValueError("unconfirmed unit semantics require a limitation")
        if self.source_query_ref.artifact_schema_version not in {
            GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION,
            GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION,
        }:
            raise ValueError("analytics observation requires a governed query spec ref")
        for field_ref in self.dedupe_key_refs:
            _reject_unsafe_projection_identifier(field_ref.logical_field_id)
        if self.source_logical_field_ref is not None:
            _reject_unsafe_projection_identifier(self.source_logical_field_ref.logical_field_id)
        return self


class AnalyticsFieldPolicyProjectionV1(ContractModel):
    """Resolved, logical-only field projection for one governed query spec."""

    query_spec_ref: VersionedArtifactRefV1
    field_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1)
    allowed_dimension_refs: tuple[DimensionRefV2, ...] = ()
    allowed_logical_field_refs: tuple[LogicalFieldRefV1, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _projection_is_safe(self) -> "AnalyticsFieldPolicyProjectionV1":
        if self.query_spec_ref.artifact_schema_version not in {
            GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION,
            GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION,
        }:
            raise ValueError("field projection requires a governed query spec ref")
        _assert_unique(
            (item.artifact_id for item in self.field_policy_refs),
            "field policy refs",
        )
        _assert_unique(
            (item.dimension_id for item in self.allowed_dimension_refs),
            "allowed dimension refs",
        )
        _assert_unique(
            (item.logical_field_id for item in self.allowed_logical_field_refs),
            "allowed logical field refs",
        )
        for dimension in self.allowed_dimension_refs:
            _reject_unsafe_projection_identifier(dimension.dimension_id)
        for field_ref in self.allowed_logical_field_refs:
            _reject_unsafe_projection_identifier(field_ref.logical_field_id)
        return self


class AnalyticsSemanticClosureV1(ContractModel):
    """Resolved QuerySpec and semantic definitions used to seal observations."""

    query_spec: GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2
    metric_definitions: tuple[MetricDefinitionV2, ...] = Field(min_length=1)
    dimension_definitions: tuple[DimensionDefinitionV2, ...] = ()
    time_role_definition: TimeRoleDefinitionV1
    status_policy_definitions: tuple[StatusPolicyDefinitionV1, ...] = Field(min_length=1)
    field_policy_projection: AnalyticsFieldPolicyProjectionV1
    data_profile_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1)
    source_bindings: tuple[SourceBindingV2, ...] = Field(min_length=1)
    data_quality_gate: SalesLogisticsDataQualityGateV1
    parameter_bindings_ref: VersionedArtifactRefV1

    @model_validator(mode="after")
    def _semantic_definitions_match_query_spec(self) -> "AnalyticsSemanticClosureV1":
        spec = self.query_spec
        if isinstance(spec, GovernedAnalyticsQuerySpecV2):
            GovernedAnalyticsQuerySpecV2.model_validate(spec.model_dump())
        else:
            GovernedAnalyticsQuerySpecV1.model_validate(spec.model_dump())
        for definition in self.metric_definitions:
            MetricDefinitionV2.model_validate(definition.model_dump())
        for definition in self.dimension_definitions:
            DimensionDefinitionV2.model_validate(definition.model_dump())
        TimeRoleDefinitionV1.model_validate(self.time_role_definition.model_dump())
        for definition in self.status_policy_definitions:
            StatusPolicyDefinitionV1.model_validate(definition.model_dump())
        AnalyticsFieldPolicyProjectionV1.model_validate(self.field_policy_projection.model_dump())
        if self.data_profile_refs != spec.data_profile_refs:
            raise ValueError("semantic closure DataProfile refs must equal QuerySpec")
        if tuple(item.to_ref() for item in self.source_bindings) != spec.source_binding_refs:
            raise ValueError("semantic closure source bindings must equal QuerySpec refs")
        if any(item.status != "enabled" for item in self.source_bindings):
            raise ValueError("semantic closure requires enabled SourceBindings")
        if self.data_quality_gate.to_ref() != spec.data_quality_gate_ref:
            raise ValueError("semantic closure data quality gate must equal QuerySpec ref")
        self.data_quality_gate.require_query_scope(
            data_profile_refs=self.data_profile_refs,
            fact_grain=spec.expected_fact_grain,
            dedupe_key_ids=tuple(item.logical_field_id for item in spec.dedupe_key_refs),
        )
        if self.parameter_bindings_ref != spec.parameter_bindings_ref:
            raise ValueError("semantic closure parameter bindings must equal QuerySpec")
        if self.field_policy_projection.query_spec_ref != spec.to_ref():
            raise ValueError("field projection must bind the exact governed query spec")
        if set(self.field_policy_projection.field_policy_refs) != set(spec.field_policy_refs):
            raise ValueError("field projection must preserve QuerySpec field policies")
        if tuple(item.to_ref() for item in self.metric_definitions) != spec.metric_definition_refs:
            raise ValueError("metric definition content hashes must match QuerySpec")
        if (
            tuple(item.to_ref() for item in self.dimension_definitions)
            != spec.dimension_definition_refs
        ):
            raise ValueError("dimension definition content hashes must match QuerySpec")
        if self.time_role_definition.to_ref() != spec.time_role_definition_ref:
            raise ValueError("time-role definition content hash must match QuerySpec")
        if (
            tuple(item.to_ref() for item in self.status_policy_definitions)
            != spec.status_policy_definition_refs
        ):
            raise ValueError("status-policy definition content hashes must match QuerySpec")
        approved_dimensions = set(self.field_policy_projection.allowed_dimension_refs)
        if approved_dimensions != set(spec.dimension_refs):
            raise ValueError("field projection dimensions must equal QuerySpec dimensions")
        allowed_fields = set(self.field_policy_projection.allowed_logical_field_refs)
        required_fields = set(spec.dedupe_key_refs)
        required_fields.update(
            item.logical_source_field
            for item in self.metric_definitions
            if item.logical_source_field is not None
        )
        required_fields.update(item.logical_source_field for item in self.dimension_definitions)
        required_fields.add(self.time_role_definition.logical_source_field)
        for policy in self.status_policy_definitions:
            required_fields.update(policy.required_non_null_fields)
        if not required_fields <= allowed_fields:
            raise ValueError("semantic logical fields exceed field-policy projection")
        return self

    @property
    def query_spec_ref(self) -> VersionedArtifactRefV1:
        return self.query_spec.to_ref()


class AnalyticsDataViewPayloadV1(ContractModel):
    payload_kind: Literal[ANALYTICS_DATA_VIEW_V1_PAYLOAD_KIND] = ANALYTICS_DATA_VIEW_V1_PAYLOAD_KIND
    data_view_id: ContractId
    observations: tuple[AnalyticsObservationV1, ...] = Field(min_length=1)
    source_query_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=64)
    semantic_closures: tuple[AnalyticsSemanticClosureV1, ...] = Field(min_length=1, max_length=64)
    row_count: int = Field(ge=0)

    @classmethod
    def create(
        cls,
        *,
        resolved_query_specs: tuple[
            GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2, ...
        ],
        semantic_closures: tuple[AnalyticsSemanticClosureV1, ...],
        **values: object,
    ) -> "AnalyticsDataViewPayloadV1":
        refs = tuple(item.to_ref() for item in resolved_query_specs)
        if refs != tuple(item.query_spec_ref for item in semantic_closures):
            raise ValueError("resolved QuerySpecs must equal semantic closure QuerySpecs")
        return cls(
            **values,
            source_query_refs=refs,
            semantic_closures=semantic_closures,
        )

    @model_validator(mode="after")
    def _observations_are_closed(self) -> "AnalyticsDataViewPayloadV1":
        for observation in self.observations:
            AnalyticsObservationV1.model_validate(observation.model_dump())
        for closure in self.semantic_closures:
            AnalyticsSemanticClosureV1.model_validate(closure.model_dump())
        observation_ids = {item.observation_id for item in self.observations}
        if len(observation_ids) != len(self.observations):
            raise ValueError("analytics observation ids must be unique")
        _assert_unique(self.source_query_refs, "analytics source query refs")
        _assert_unique(
            (item.query_spec.spec_id for item in self.semantic_closures),
            "analytics semantic closures",
        )
        closures = {item.query_spec_ref: item for item in self.semantic_closures}
        if set(self.source_query_refs) != set(closures):
            raise ValueError("source query refs must resolve to exact semantic closures")
        for observation in self.observations:
            closure = closures.get(observation.source_query_ref)
            if closure is None:
                raise ValueError("observation query spec ref does not resolve")
            require_analytics_observation_semantic_closure(observation, closure)
            computation = observation.computation_provenance
            if computation is None:
                continue
            if observation.observation_id in computation.input_observation_refs:
                raise ValueError("calculated observation cannot reference itself")
            if not set(computation.input_observation_refs) <= observation_ids:
                raise ValueError("computation input observation refs must resolve in the payload")
        return self

    def require_resolved_query_spec(
        self,
        query_spec: GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2,
    ) -> AnalyticsSemanticClosureV1:
        """Resolve-and-verify hook used at Execution and Evidence ingress."""

        for closure in self.semantic_closures:
            if closure.query_spec_ref == query_spec.to_ref():
                if isinstance(query_spec, GovernedAnalyticsQuerySpecV2):
                    GovernedAnalyticsQuerySpecV2.model_validate(query_spec.model_dump())
                else:
                    GovernedAnalyticsQuerySpecV1.model_validate(query_spec.model_dump())
                return closure
        raise ValueError("resolved governed query spec does not match payload")


ToolPayloadV2 = Annotated[
    BusinessRecordsPayload
    | AggregateMetricsPayload
    | DocumentExcerptsPayload
    | ConversationContextPayload
    | AnalyticsDataViewPayloadV1
    | ExternalNewsResultsPayloadV1,
    Field(discriminator="payload_kind"),
]


class PayloadDescriptorV2(ContractModel):
    payload_kind: Literal[
        "business_records.v1",
        "aggregate_metrics.v1",
        "document_excerpts.v1",
        "conversation_context.v1",
        "analytics_data_view.v1",
        "external_news_results.v1",
    ]
    storage_mode: Literal["inline_ephemeral", "restricted_ref", "none"]
    data_classification: Literal["internal", "confidential", "restricted"]
    item_count: int = Field(ge=0)
    content_hash: Sha256
    restricted_payload_ref: ContractId | None = None

    @model_validator(mode="after")
    def _storage_is_consistent(self) -> "PayloadDescriptorV2":
        if (self.storage_mode == "restricted_ref") != (self.restricted_payload_ref is not None):
            raise ValueError("restricted_ref storage requires exactly one restricted_payload_ref")
        if self.storage_mode == "none" and self.item_count != 0:
            raise ValueError("none storage cannot report payload items")
        if self.storage_mode == "none" and self.content_hash != canonical_sha256(None):
            raise ValueError("none storage must use the canonical empty payload hash")
        if self.storage_mode == "restricted_ref" and self.item_count == 0:
            raise ValueError("restricted payload ref requires at least one item")
        return self


class ToolResultEnvelopeV2(ContractModel):
    schema_version: Literal[TOOL_RESULT_V2_SCHEMA_VERSION] = TOOL_RESULT_V2_SCHEMA_VERSION
    tool_call_id: ContractId
    idempotency_key: NonEmptyStr
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    node_ref: NodeRef
    capability_ref: CapabilityRef
    status: ToolResultStatus
    requirement_bindings: tuple[RequirementBinding, ...] = ()
    policy_proof: PolicyProof
    provenance: tuple[SourceProvenance, ...] = ()
    entity_refs: tuple[ContractId, ...] = ()
    knowledge_base_ids: tuple[ContractId, ...] = ()
    document_ids: tuple[ContractId, ...] = ()
    temporal_scope: TemporalScope = Field(default_factory=TemporalScope)
    freshness: Freshness
    payload_descriptor: PayloadDescriptorV2
    payload: ToolPayloadV2 | None = None
    warning_codes: tuple[NonEmptyStr, ...] = ()
    limitation_codes: tuple[NonEmptyStr, ...] = ()
    execution_metrics: ExecutionMetrics
    error: SafeToolError | None = None

    @model_validator(mode="after")
    def _result_is_closed(self) -> "ToolResultEnvelopeV2":
        _assert_unique(
            (item.requirement_id for item in self.requirement_bindings),
            "requirement binding ids",
        )
        _assert_unique((item.provenance_hash for item in self.provenance), "provenance entries")
        _assert_unique(self.entity_refs, "result entity refs")
        _assert_unique(self.knowledge_base_ids, "result knowledge base ids")
        _assert_unique(self.document_ids, "result document ids")
        _assert_unique(self.warning_codes, "warning codes")
        _assert_unique(self.limitation_codes, "limitation codes")
        self._validate_policy_and_runtime()
        self._validate_payload()
        if self.status in {"failed", "timeout", "cancelled", "denied", "skipped"}:
            if self.error is None:
                raise ValueError("non-success result requires a safe error")
            if self.payload is not None or self.payload_descriptor.storage_mode != "none":
                raise ValueError("non-success result cannot carry payload content")
        elif self.error is not None:
            raise ValueError("successful or empty result cannot carry an error")
        if self.status == "empty" and (
            self.payload is not None
            or self.payload_descriptor.storage_mode != "none"
            or self.payload_descriptor.item_count != 0
        ):
            raise ValueError("empty result cannot carry payload content")
        if self.status == "ok" and self.payload_descriptor.item_count == 0:
            raise ValueError("ok result must report at least one payload item")
        if self.status == "timeout" and not self.execution_metrics.timed_out:
            raise ValueError("timeout status requires timed_out metric")
        if self.status == "cancelled" and not self.execution_metrics.cancellation_observed:
            raise ValueError("cancelled status requires cancellation metric")
        return self

    def _validate_policy_and_runtime(self) -> None:
        proof = self.policy_proof
        grant = self.scope_grant_ref
        if (proof.grant_id, proof.grant_version, proof.grant_hash) != (
            grant.grant_id,
            grant.grant_version,
            grant.grant_hash,
        ):
            raise ValueError("policy proof must bind the same ScopeGrant ref")
        if proof.authorized_capability_id != self.capability_ref.capability_id:
            raise ValueError("policy proof must authorize the result capability")
        if proof.output_classification != self.payload_descriptor.data_classification:
            raise ValueError("policy proof classification must match payload descriptor")
        if (
            proof.decision == "filtered"
            and (proof.redacted_field_count is None or proof.removed_row_count is None)
            and "POLICY_FILTER_COUNTS_UNAVAILABLE" not in self.limitation_codes
        ):
            raise ValueError("unknown policy filter counts require an explicit limitation")
        if not set(self.entity_refs) <= set(proof.authorized_entity_refs):
            raise ValueError("result entity refs exceed policy proof")
        if not {item.source_id for item in self.provenance} <= set(proof.authorized_source_ids):
            raise ValueError("result provenance exceeds authorized sources")
        runtime = self.runtime_lineage_ref
        if proof.policy_snapshot_version != runtime.policy_snapshot_version:
            raise ValueError("policy proof must match runtime policy snapshot")
        if any(item.release_id != runtime.release_id for item in self.provenance):
            raise ValueError("provenance release must match runtime lineage")
        profile_ids = {item.artifact_id for item in runtime.runtime_data_profile_refs}
        if not {item.data_profile_id for item in self.provenance} <= profile_ids:
            raise ValueError("provenance DataProfile must resolve in runtime lineage")
        if self.status in {"ok", "empty"} and not self.provenance:
            raise ValueError("successful or empty result requires provenance")

    def _validate_payload(self) -> None:
        if self.payload is None:
            if self.payload_descriptor.storage_mode == "inline_ephemeral":
                raise ValueError("inline_ephemeral payload must be present")
            if self.status == "ok" and self.payload_descriptor.storage_mode != "restricted_ref":
                raise ValueError("ok result requires inline payload or restricted ref")
            return
        if self.payload_descriptor.storage_mode != "inline_ephemeral":
            raise ValueError("inline payload requires inline_ephemeral storage")
        if self.payload.payload_kind != self.payload_descriptor.payload_kind:
            raise ValueError("payload descriptor kind must match payload kind")
        if canonical_sha256(self.payload) != self.payload_descriptor.content_hash:
            raise ValueError("payload content hash mismatch")
        if _payload_item_count_v2(self.payload) != self.payload_descriptor.item_count:
            raise ValueError("payload item count mismatch")
        if isinstance(self.payload, DocumentExcerptsPayload):
            self._validate_document_lineage(self.payload)
        if isinstance(self.payload, AnalyticsDataViewPayloadV1):
            provenance_hashes = {item.provenance_hash for item in self.provenance}
            temporal = self.temporal_scope
            if (
                temporal.period_start is None
                or temporal.period_end is None
                or temporal.timezone is None
            ):
                raise ValueError("analytics result requires a complete temporal scope")
            for closure in self.payload.semantic_closures:
                self._validate_analytics_query_spec(closure)
            for observation in self.payload.observations:
                if not set(observation.source_provenance_refs) <= provenance_hashes:
                    raise ValueError("analytics observation provenance does not resolve")
                if (
                    observation.timezone != temporal.timezone
                    or observation.period_start < temporal.period_start
                    or observation.period_end > temporal.period_end
                ):
                    raise ValueError("analytics observation temporal scope mismatch")

    def _validate_analytics_query_spec(
        self,
        closure: AnalyticsSemanticClosureV1,
    ) -> None:
        spec = closure.query_spec
        if spec.scope_grant_ref != self.scope_grant_ref:
            raise ValueError("analytics QuerySpec ScopeGrant mismatch")
        if spec.capability_id != self.capability_ref.capability_id:
            raise ValueError("analytics QuerySpec capability mismatch")
        if set(spec.data_profile_refs) != set(self.runtime_lineage_ref.runtime_data_profile_refs):
            raise ValueError("analytics QuerySpec DataProfile refs mismatch runtime")
        if {item.binding_version for item in closure.source_bindings} != set(
            self.runtime_lineage_ref.source_binding_versions
        ):
            raise ValueError("analytics QuerySpec source bindings mismatch runtime")
        if (
            spec.result_schema_ref.artifact_schema_version
            not in SUPPORTED_ANALYTICS_RESULT_SCHEMA_VERSIONS
        ):
            raise ValueError("analytics QuerySpec result schema mismatch")
        if {item.artifact_id for item in spec.row_policy_refs} != set(
            self.policy_proof.row_policy_refs
        ):
            raise ValueError("analytics QuerySpec row policies mismatch proof")
        if {item.artifact_id for item in spec.field_policy_refs} != set(
            self.policy_proof.field_policy_refs
        ):
            raise ValueError("analytics QuerySpec field policies mismatch proof")

    def _validate_document_lineage(self, payload: DocumentExcerptsPayload) -> None:
        lineages = tuple(
            item.knowledge_base_lineage
            for item in payload.excerpts
            if item.knowledge_base_lineage is not None
        )
        if not lineages:
            return
        if not {item.kb_id for item in lineages} <= set(self.knowledge_base_ids):
            raise ValueError("knowledge base lineage exceeds result knowledge base scope")
        if not {item.document_id for item in lineages} <= set(self.document_ids):
            raise ValueError("knowledge base lineage exceeds result document scope")
        for lineage in lineages:
            expected_index_version = (
                lineage.document_index_version_id
                if lineage.source_kind == "chunk"
                else lineage.table_fact_index_version_id
            )
            if not any(
                source.index_version == expected_index_version
                and source.document_id == lineage.document_id
                for source in self.provenance
            ):
                raise ValueError("knowledge base lineage provenance mismatch")

    @property
    def envelope_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.tool_call_id,
            artifact_schema_version=self.schema_version,
            revision=1,
            artifact_hash=self.envelope_hash,
        )

    @property
    def payload_hash(self) -> str:
        return self.payload_descriptor.content_hash


class ExecutionResultBatchV2(ContractModel):
    schema_version: Literal[EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION] = (
        EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION
    )
    batch_id: ContractId
    revision: int = Field(default=1, ge=1)
    parent_batch_ref: VersionedArtifactRefV1 | None = None
    idempotency_key: NonEmptyStr
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    execution_round: int = Field(ge=1)
    execution_mode: Literal["initial", "bounded_delta", "resumed"] = "initial"
    superstep: int = Field(ge=0)
    status: BatchStatus
    results: tuple[ToolResultEnvelopeV2, ...]
    dependency_summary: DependencySummary
    budget_usage: BudgetUsage
    failure_summary: FailureSummary
    content_summary: ContentSummary
    started_at: datetime
    completed_at: datetime

    @field_validator("started_at", "completed_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("batch timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _batch_is_closed(self) -> "ExecutionResultBatchV2":
        if self.completed_at < self.started_at:
            raise ValueError("completed_at must not be before started_at")
        if (self.revision == 1) != (self.parent_batch_ref is None):
            raise ValueError("only batch revision 1 may omit parent_batch_ref")
        if self.parent_batch_ref is not None and (
            self.parent_batch_ref.artifact_id != self.batch_id
            or self.parent_batch_ref.artifact_schema_version
            != EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION
            or self.parent_batch_ref.revision != self.revision - 1
        ):
            raise ValueError("parent batch must reference the immediately previous V2 revision")
        _assert_unique((item.tool_call_id for item in self.results), "tool_call_id values")
        _assert_unique((item.idempotency_key for item in self.results), "tool idempotency keys")
        _assert_unique((item.node_ref.node_id for item in self.results), "batch node results")
        for result in self.results:
            if result.request_ref != self.request_ref:
                raise ValueError("result request_ref must match batch request_ref")
            if result.plan_ref != self.plan_ref:
                raise ValueError("result plan_ref must match batch plan_ref")
            if result.scope_grant_ref != self.scope_grant_ref:
                raise ValueError("result ScopeGrant must match batch ScopeGrant")
            if result.runtime_lineage_ref != self.runtime_lineage_ref:
                raise ValueError("result runtime lineage must match batch runtime lineage")
            if result.node_ref.execution_round != self.execution_round:
                raise ValueError("result execution round must match batch")
            if result.node_ref.superstep != self.superstep:
                raise ValueError("result superstep must match batch")
        if self.status != derive_batch_status_v2(self.results):
            raise ValueError("batch status does not match result statuses")
        if self.dependency_summary.total_nodes != len(self.results):
            raise ValueError("dependency summary total must match results")
        if self.dependency_summary.terminal_nodes != len(self.results):
            raise ValueError("every sealed batch result must be terminal")
        if self.failure_summary != summarize_failures_v2(self.results):
            raise ValueError("failure summary does not match results")
        if self.content_summary != summarize_content_v2(self.results):
            raise ValueError("content summary does not match results")
        return self

    @property
    def batch_hash(self) -> str:
        return canonical_sha256(self)


def describe_inline_payload_v2(
    payload: ToolPayloadV2,
    *,
    item_count: int | None = None,
    data_classification: Literal["internal", "confidential", "restricted"] = "confidential",
) -> PayloadDescriptorV2:
    count = _payload_item_count_v2(payload) if item_count is None else item_count
    return PayloadDescriptorV2(
        payload_kind=payload.payload_kind,
        storage_mode="inline_ephemeral",
        data_classification=data_classification,
        item_count=count,
        content_hash=canonical_sha256(payload),
    )


def adapt_tool_result_v1_to_v2(
    source: ToolResultEnvelope,
    *,
    runtime_lineage_ref: RuntimeLineageRefV1,
) -> ToolResultEnvelopeV2:
    """Pure structural projection; legacy payload meaning is never upgraded."""

    _validate_v1_runtime_projection(source, runtime_lineage_ref)
    values = source.model_dump(
        exclude={"schema_version", "runtime_ref", "payload_descriptor", "payload"}
    )
    descriptor = PayloadDescriptorV2.model_validate(source.payload_descriptor.model_dump())
    return ToolResultEnvelopeV2(
        **values,
        runtime_lineage_ref=runtime_lineage_ref,
        payload_descriptor=descriptor,
        payload=source.payload,
    )


def adapt_execution_result_batch_v1_to_v2(
    source: ExecutionResultBatch,
    *,
    runtime_lineage_ref: RuntimeLineageRefV1,
) -> ExecutionResultBatchV2:
    """Project a sealed revision-1 V1 batch without querying or enriching data."""

    if source.revision != 1 or source.parent_batch_ref is not None:
        raise ValueError("only revision-1 V1 batches can be projected without a V2 parent")
    results = tuple(
        adapt_tool_result_v1_to_v2(item, runtime_lineage_ref=runtime_lineage_ref)
        for item in source.results
    )
    values = source.model_dump(
        exclude={
            "schema_version",
            "runtime_ref",
            "results",
            "parent_batch_ref",
            "failure_summary",
            "content_summary",
        }
    )
    return ExecutionResultBatchV2(
        **values,
        runtime_lineage_ref=runtime_lineage_ref,
        results=results,
        failure_summary=summarize_failures_v2(results),
        content_summary=summarize_content_v2(results),
    )


def derive_batch_status_v2(results: tuple[ToolResultEnvelopeV2, ...]) -> BatchStatus:
    success_count = sum(item.status in {"ok", "empty"} for item in results)
    if success_count == len(results) and results:
        return "completed"
    if success_count:
        return "partial"
    if results and all(item.status == "cancelled" for item in results):
        return "cancelled"
    if results and all(item.status in {"denied", "skipped"} for item in results):
        return "denied"
    return "failed"


def summarize_failures_v2(results: tuple[ToolResultEnvelopeV2, ...]) -> FailureSummary:
    return FailureSummary(
        denied=sum(item.status == "denied" for item in results),
        failed=sum(item.status == "failed" for item in results),
        timed_out=sum(item.status == "timeout" for item in results),
        cancelled=sum(item.status == "cancelled" for item in results),
        skipped=sum(item.status == "skipped" for item in results),
        reason_codes=tuple(sorted({item.error.code for item in results if item.error is not None})),
    )


def summarize_content_v2(results: tuple[ToolResultEnvelopeV2, ...]) -> ContentSummary:
    payload_results = tuple(
        item
        for item in results
        if item.payload is not None or item.payload_descriptor.storage_mode == "restricted_ref"
    )
    return ContentSummary(
        payload_result_count=len(payload_results),
        item_count=sum(item.payload_descriptor.item_count for item in payload_results),
        payload_hashes=tuple(
            sorted({item.payload_descriptor.content_hash for item in payload_results})
        ),
        source_count=sum(len(item.provenance) for item in results),
        classifications=tuple(
            sorted({item.payload_descriptor.data_classification for item in results})
        ),
    )


def _validate_v1_runtime_projection(
    source: ToolResultEnvelope,
    runtime: RuntimeLineageRefV1,
) -> None:
    legacy = source.runtime_ref
    if legacy.release_id != runtime.release_id:
        raise ValueError("V1 release does not match V2 runtime lineage")
    if legacy.capability_registry_version != runtime.capability_registry_version:
        raise ValueError("V1 capability registry does not match V2 runtime lineage")
    if legacy.source_binding_version not in runtime.source_binding_versions:
        raise ValueError("V1 source binding does not resolve in V2 runtime lineage")
    if legacy.policy_snapshot_version != runtime.policy_snapshot_version:
        raise ValueError("V1 policy snapshot does not match V2 runtime lineage")
    if legacy.runtime_data_profile_id not in {
        item.artifact_id for item in runtime.runtime_data_profile_refs
    }:
        raise ValueError("V1 DataProfile does not resolve in V2 runtime lineage")


def _payload_item_count_v2(payload: ToolPayloadV2) -> int:
    if isinstance(payload, ExternalNewsResultsPayloadV1):
        return len(payload.items)
    if isinstance(payload, BusinessRecordsPayload):
        return len(payload.records)
    if isinstance(payload, AggregateMetricsPayload):
        return len(payload.metrics)
    if isinstance(payload, DocumentExcerptsPayload):
        return len(payload.excerpts)
    if isinstance(payload, ConversationContextPayload):
        return len(payload.selected_turn_refs)
    return len(payload.observations)


def require_analytics_observation_semantic_closure(
    observation: AnalyticsObservationV1,
    closure: AnalyticsSemanticClosureV1,
) -> None:
    spec = closure.query_spec
    metrics = {
        (item.metric_id, item.definition_version): item for item in closure.metric_definitions
    }
    metric_key = (observation.metric_id, observation.metric_definition_version)
    metric = metrics.get(metric_key)
    if metric is None:
        raise ValueError("observation metric/version exceeds QuerySpec")
    if metric_key not in {(item.metric_id, item.definition_version) for item in spec.metric_refs}:
        raise ValueError("observation metric/version exceeds QuerySpec")
    if observation.fact_grain != spec.expected_fact_grain or (
        observation.fact_grain != metric.fact_grain
    ):
        raise ValueError("observation fact grain mismatch")
    if observation.dedupe_key_refs != spec.dedupe_key_refs or (
        observation.dedupe_key_refs != metric.dedupe_key_refs
    ):
        raise ValueError("observation dedupe keys mismatch")
    expected_source = metric.logical_source_field
    if observation.source_logical_field_ref != expected_source:
        raise ValueError("observation logical source field mismatch")
    dimension_refs = {
        DimensionDefinitionRefV2(
            dimension_id=item.dimension_id,
            definition_version=item.dimension_definition_version,
        )
        for item in observation.dimension_coordinates
    }
    spec_dimension_refs = {
        DimensionDefinitionRefV2(
            dimension_id=item.dimension_id,
            definition_version=item.definition_version,
        )
        for item in spec.dimension_refs
    }
    if dimension_refs != spec_dimension_refs or not spec_dimension_refs <= set(
        metric.allowed_dimensions
    ):
        raise ValueError("observation dimension/version projection mismatch")
    if (observation.time_role_id, observation.time_role_definition_version) != (
        spec.time_role_ref.time_role_id,
        spec.time_role_ref.definition_version,
    ) or (observation.time_role_id, observation.time_role_definition_version) != (
        metric.time_role_id,
        metric.time_role_version,
    ):
        raise ValueError("observation time role/version mismatch")
    if not set(observation.filter_policy_refs) <= set(spec.filter_policy_refs):
        raise ValueError("observation filter/status policy versions mismatch")
    metric_status_refs = {
        (item.status_policy_id, item.definition_version) for item in metric.status_policy_refs
    }
    observation_status_refs = {
        (item.filter_policy_id, item.definition_version) for item in observation.filter_policy_refs
    }
    if metric_status_refs != observation_status_refs:
        raise ValueError("observation filter/status policy versions mismatch")
    expected_unit_status = {
        "CONFIRMED": "confirmed",
        "UNCONFIRMED": "unconfirmed",
        "NOT_APPLICABLE": "not_applicable",
    }[metric.unit_semantics_status]
    if observation.unit_code != metric.unit_code or (
        observation.unit_semantics_status != expected_unit_status
    ):
        raise ValueError("observation unit semantics mismatch")
    computation = observation.computation_provenance
    if metric.formula is None:
        if computation is not None:
            raise ValueError("source metric cannot carry formula provenance")
    else:
        if computation is None or computation.formula_ref != MetricDefinitionRefV2(
            metric_id=metric.metric_id,
            definition_version=metric.definition_version,
        ):
            raise ValueError("calculated metric formula provenance mismatch")
        expected_method = {
            "multiply": "decimal_multiply",
            "ratio": "decimal_ratio",
        }[metric.formula.operator]
        if computation.method_id != expected_method or computation.method_version != "v1":
            raise ValueError("calculation method/version does not match typed formula")


def _require_definition_refs(
    actual: Iterable[tuple[str, str]],
    expected: Iterable[tuple[str, str]],
    label: str,
) -> None:
    actual_values = tuple(actual)
    expected_values = tuple(expected)
    if len(actual_values) != len(set(actual_values)) or set(actual_values) != set(expected_values):
        raise ValueError(f"resolved {label} definitions must exactly match QuerySpec")


_UNSAFE_PROJECTION_IDENTIFIERS = {
    "address",
    "buycompanyname",
    "driver",
    "driver_name",
    "expressorderid",
    "leave_out_date",
    "mobile",
    "orderid",
    "phone",
    "realtotalprice",
    "sale_count",
    "sale_price",
    "sendercompany",
    "tel",
    "totalamount",
    "vehicle",
    "vehicle_no",
}


def _reject_unsafe_projection_identifier(identifier: str) -> None:
    normalized = identifier.strip().lower()
    tokens = set(normalized.replace("-", "_").split("_"))
    if (
        normalized in _UNSAFE_PROJECTION_IDENTIFIERS
        or {"phone", "address", "driver", "vehicle", "mobile", "tel"} & tokens
        or "." in normalized
    ):
        raise ValueError("analytics projection rejects PII and physical-field aliases")


def _assert_unique(values: Iterable[object], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


__all__ = [
    "ANALYTICS_DATA_VIEW_V1_PAYLOAD_KIND",
    "ANALYTICS_DATA_VIEW_V1_RESULT_SCHEMA_VERSION",
    "EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION",
    "TOOL_RESULT_V2_SCHEMA_VERSION",
    "P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION",
    "SUPPORTED_ANALYTICS_RESULT_SCHEMA_VERSIONS",
    "AnalyticsComputationProvenanceV1",
    "AnalyticsDataViewPayloadV1",
    "AnalyticsDimensionCoordinateV1",
    "AnalyticsFieldPolicyProjectionV1",
    "AnalyticsObservationV1",
    "AnalyticsReportWindowV1",
    "AnalyticsSemanticClosureV1",
    "ExecutionResultBatchV2",
    "PayloadDescriptorV2",
    "ToolResultEnvelopeV2",
    "adapt_execution_result_batch_v1_to_v2",
    "adapt_tool_result_v1_to_v2",
    "derive_batch_status_v2",
    "describe_inline_payload_v2",
    "summarize_content_v2",
    "summarize_failures_v2",
    "require_analytics_observation_semantic_closure",
]
