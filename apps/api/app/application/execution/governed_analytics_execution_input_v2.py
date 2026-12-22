"""Generic, catalog-closed Execution input for governed analytics.

The artifact contains logical contracts only. SQL, physical identifiers,
connections and caller-selected paths remain private to the fixed QueryCatalog.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Literal

from pydantic import Field, field_validator, model_serializer, model_validator

from app.domain.agent_run.artifact_schema_versions import (
    GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.execution_result_v2 import (
    AnalyticsFieldPolicyProjectionV1,
    AnalyticsReportWindowV1,
    AnalyticsReportWindowV2,
    AnalyticsSemanticClosureV1,
)
from app.domain.agent_run.governed_analytics_policy import (
    ResolvedGovernedAnalyticsPoliciesV1,
)
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV2,
)
from app.domain.agent_run.governed_parameter_bindings import (
    GovernedParameterBindingsV1,
    GovernedParameterSchemaArtifactV1,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.sales_provider import Digest
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateV1
from app.domain.analytics.source_binding import SourceBindingV2
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.query_envelope import (
    QUERY_ENVELOPE_SCHEMA_VERSION,
    QUERY_ENVELOPE_V3_SCHEMA_VERSION,
)
from app.domain.query_routing.route_plan import (
    ROUTE_PLAN_SCHEMA_VERSION,
    ROUTE_PLAN_V3_SCHEMA_VERSION,
    ROUTE_PLAN_V6_SCHEMA_VERSION,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


GovernedReportWindowV1 = AnalyticsReportWindowV1
GovernedReportWindowV2 = AnalyticsReportWindowV2


class _GovernedAnalyticsExecutionInputPayloadV2(ContractModel):
    execution_input_id: ContractId
    revision: int = Field(default=1, ge=1)
    query_envelope_ref: VersionedArtifactRefV1
    route_plan_ref: VersionedArtifactRefV1
    scope_grant: AuthorizedScopeGrant
    analysis_directive: AnalysisDirectiveV2
    query_spec: GovernedAnalyticsQuerySpecV2
    parameter_schemas: tuple[GovernedParameterSchemaArtifactV1, ...] = Field(min_length=1)
    parameter_bindings: GovernedParameterBindingsV1
    data_profile: SingleSourceDataProfileV1
    provider_data_version: Digest | None = None
    source_binding: SourceBindingV2
    data_quality_gate: SalesLogisticsDataQualityGateV1
    row_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    field_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    resolved_policies: ResolvedGovernedAnalyticsPoliciesV1
    field_policy_projection: AnalyticsFieldPolicyProjectionV1
    semantic_closure: AnalyticsSemanticClosureV1
    runtime_lineage: RuntimeLineageRefV1
    timezone: NonEmptyStr
    report_window: AnalyticsReportWindowV2 | AnalyticsReportWindowV1 | None = None

    @model_serializer(mode="wrap")
    def _preserve_existing_artifact_identity(self, handler):
        fields = handler(self)
        if self.provider_data_version is None:
            fields.pop("provider_data_version", None)
        return fields

    @field_validator("timezone")
    @classmethod
    def _timezone_is_registered(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Execution input timezone must be an IANA zone") from exc
        return value

    @model_validator(mode="after")
    def _artifact_closure_is_exact(self) -> "_GovernedAnalyticsExecutionInputPayloadV2":
        spec = GovernedAnalyticsQuerySpecV2.model_validate(self.query_spec.model_dump())
        grant = AuthorizedScopeGrant.model_validate(self.scope_grant.model_dump())
        directive = AnalysisDirectiveV2.model_validate(self.analysis_directive.model_dump())
        profile = SingleSourceDataProfileV1.model_validate(self.data_profile.model_dump())
        binding = SourceBindingV2.model_validate(self.source_binding.model_dump())
        gate = SalesLogisticsDataQualityGateV1.model_validate(self.data_quality_gate.model_dump())
        spec.require_analysis_directive(directive)
        allowed_envelope_schemas = {
            QUERY_ENVELOPE_SCHEMA_VERSION,
            QUERY_ENVELOPE_V3_SCHEMA_VERSION,
            "structured-data-query-envelope.v1",
        }
        if (
            self.query_envelope_ref.artifact_schema_version not in allowed_envelope_schemas
            or self.query_envelope_ref.artifact_id != grant.request_id
        ):
            raise ValueError("Execution input QueryEnvelope ref must bind the authorized request")
        route_schema = self.route_plan_ref.artifact_schema_version
        if route_schema != ROUTE_PLAN_SCHEMA_VERSION and not (
            route_schema in {ROUTE_PLAN_V3_SCHEMA_VERSION, ROUTE_PLAN_V6_SCHEMA_VERSION}
            and grant.parent_grant_hash
        ):
            raise ValueError("Execution input RoutePlan ref must use the approved schema")
        if spec.data_profile_refs != (profile.to_ref(),):
            raise ValueError("Execution input DataProfile does not match QuerySpecV2")
        if (
            spec.source_binding_refs != (binding.to_ref(),)
            or binding.profile_ref != profile.to_ref()
        ):
            raise ValueError("Execution input SourceBinding lineage mismatch")
        if spec.data_quality_gate_ref != gate.to_ref():
            raise ValueError("Execution input data quality gate mismatch")
        if spec.scope_grant_ref != grant.to_execution_ref():
            raise ValueError("Execution input ScopeGrant does not match QuerySpecV2")
        if self.row_policy_refs != spec.row_policy_refs:
            raise ValueError("Execution input row policy refs must exactly equal QuerySpecV2")
        if self.field_policy_refs != spec.field_policy_refs:
            raise ValueError("Execution input field policy refs must exactly equal QuerySpecV2")
        if self.resolved_policies.row_policy_refs != self.row_policy_refs:
            raise ValueError("resolved row policy refs must exactly equal Execution input")
        if self.resolved_policies.field_policy_refs != self.field_policy_refs:
            raise ValueError("resolved field policy refs must exactly equal Execution input")
        if (
            self.resolved_policies.request_id != grant.request_id
            or self.resolved_policies.trace_id != grant.trace_id
            or self.resolved_policies.metric_ids
            != tuple(item.metric_id for item in spec.metric_refs)
            or self.resolved_policies.dimension_ids
            != tuple(item.dimension_id for item in spec.dimension_refs)
            or not set(self.resolved_policies.source_ids) <= set(grant.authorized_source_ids)
        ):
            raise ValueError("resolved policy scope exceeds grant or QuerySpecV2 semantics")
        schema_refs = tuple(
            item.to_parameter_ref()
            for item in sorted(self.parameter_schemas, key=lambda item: item.parameter_name)
        )
        if schema_refs != self.parameter_bindings.parameter_schema_refs:
            raise ValueError("parameter schemas do not match parameter bindings")
        if (
            self.parameter_bindings.query_id != spec.query_id
            or self.parameter_bindings.query_version != spec.query_version
            or self.parameter_bindings.to_ref() != spec.parameter_bindings_ref
            or self.parameter_bindings.analysis_directive_ref != directive.to_ref()
            or self.parameter_bindings.scope_grant_ref != spec.scope_grant_ref
            or self.parameter_bindings.runtime_lineage_ref != self.runtime_lineage
        ):
            raise ValueError("parameter binding authority does not match QuerySpecV2")
        if (
            self.runtime_lineage.runtime_data_profile_refs != (profile.to_ref(),)
            or self.runtime_lineage.source_binding_versions != (binding.binding_version,)
            or self.runtime_lineage.capability_registry_version != grant.capability_registry_version
        ):
            raise ValueError("runtime lineage does not match resolved grant and data artifacts")
        if (
            self.field_policy_projection.query_spec_ref != spec.to_ref()
            or self.field_policy_projection.field_policy_refs != self.field_policy_refs
            or self.field_policy_projection.allowed_dimension_refs != spec.dimension_refs
        ):
            raise ValueError("field projection does not match QuerySpecV2")
        if (
            self.semantic_closure.query_spec != spec
            or self.semantic_closure.field_policy_projection != self.field_policy_projection
            or self.semantic_closure.data_profile_refs != spec.data_profile_refs
            or self.semantic_closure.parameter_bindings_ref != spec.parameter_bindings_ref
        ):
            raise ValueError("semantic closure does not match Execution input")
        if self.report_window is not None:
            window = self.report_window
            parameter_values = {
                item.parameter_name: item.value for item in self.parameter_bindings.parameters
            }
            if (
                spec.period_start != window.start_at
                or spec.period_end_exclusive != window.end_at_exclusive
                or parameter_values.get("period_start") != window.start_at
                or parameter_values.get("period_end_exclusive") != window.end_at_exclusive
            ):
                raise ValueError("report window must exactly match governed period bindings")
            zone = ZoneInfo(self.timezone)
            for boundary in (window.start_at, window.end_at_exclusive):
                if not isinstance(boundary.tzinfo, ZoneInfo) or boundary.tzinfo.key != zone.key:
                    raise ValueError("report window timezone must equal Execution input timezone")
        return self


class GovernedAnalyticsExecutionInputV2(_GovernedAnalyticsExecutionInputPayloadV2):
    schema_version: Literal[GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION] = (
        GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "GovernedAnalyticsExecutionInputV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _GovernedAnalyticsExecutionInputPayloadV2.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "GovernedAnalyticsExecutionInputV2":
        payload = _GovernedAnalyticsExecutionInputPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("governed analytics Execution input V2 content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.execution_input_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


__all__ = ["GovernedAnalyticsExecutionInputV2", "GovernedReportWindowV1", "GovernedReportWindowV2"]
