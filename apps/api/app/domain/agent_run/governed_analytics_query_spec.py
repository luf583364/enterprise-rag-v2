"""Execution-owned internal query specification for governed analytics.

This artifact compiles a Routing directive into governed semantic references.
It is not a top-level business plan and deliberately has no SQL, physical
schema, provider, connector, connection, or free-form parameter fields.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import Annotated, ClassVar, Literal, Protocol

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.domain.agent_run.execution_result import ScopeGrantRef
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_quality import (
    DATA_QUALITY_GATE_SCHEMA_VERSION,
    SalesLogisticsDataQualityGateRefV1,
    SalesLogisticsDataQualityGateV1,
)
from app.domain.analytics.sales_model import (
    DimensionDefinitionV2,
    FactGrainV2,
    LogicalFieldRefV1,
    MetricDefinitionV2,
    StatusPolicyDefinitionV1,
    TimeRoleDefinitionV1,
)
from app.domain.analytics.source_binding import SOURCE_BINDING_V2_SCHEMA_VERSION, SourceBindingV2
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
    SemanticDefinitionArtifactRefV1,
)
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveRefV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION = "governed-analytics-query-spec.v1"
GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION = "governed-analytics-query-spec.v2"
GOVERNED_ANALYTICS_QUERY_CATALOG_ENTRY_SCHEMA_VERSION = "governed-analytics-query-catalog-entry.v1"

RegistryId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=256,
        pattern=r"^[a-z][a-z0-9._-]*$",
    ),
]


class QueryExecutionBudgetV1(ContractModel):
    timeout_ms: int = Field(gt=0)
    row_limit: int = Field(gt=0)
    byte_budget: int = Field(gt=0)

    def is_same_or_narrower_than(self, parent: "QueryExecutionBudgetV1") -> bool:
        return (
            self.timeout_ms <= parent.timeout_ms
            and self.row_limit <= parent.row_limit
            and self.byte_budget <= parent.byte_budget
        )


class QueryCancellationPolicyV1(ContractModel):
    propagate_request_cancellation: Literal[True] = True
    deadline_behavior: Literal["cancel_and_return_typed_timeout"] = (
        "cancel_and_return_typed_timeout"
    )
    partial_result_policy: Literal["discard_unsealed_result"] = "discard_unsealed_result"


class _GovernedAnalyticsQuerySpecPayloadV1(ContractModel):
    _parent_schema_version: ClassVar[str] = GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION
    spec_id: ContractId
    revision: int = Field(ge=1)
    parent_spec_ref: VersionedArtifactRefV1 | None = None
    analysis_directive_ref: AnalysisDirectiveRefV2
    query_id: RegistryId
    query_version: NonEmptyStr
    capability_id: RegistryId
    metric_refs: tuple[MetricRefV2, ...] = Field(min_length=1, max_length=64)
    dimension_refs: tuple[DimensionRefV2, ...] = Field(default=(), max_length=64)
    time_role_ref: TimeRoleRefV2
    filter_policy_refs: tuple[StatusPolicyRefV1, ...] = Field(default=(), max_length=32)
    metric_definition_refs: tuple[SemanticDefinitionArtifactRefV1, ...] = Field(
        min_length=1, max_length=64
    )
    dimension_definition_refs: tuple[SemanticDefinitionArtifactRefV1, ...] = Field(
        default=(), max_length=64
    )
    time_role_definition_ref: SemanticDefinitionArtifactRefV1
    status_policy_definition_refs: tuple[SemanticDefinitionArtifactRefV1, ...] = Field(
        min_length=1, max_length=32
    )
    source_binding_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    data_profile_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    data_quality_gate_ref: SalesLogisticsDataQualityGateRefV1
    scope_grant_ref: ScopeGrantRef
    row_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    field_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    expected_fact_grain: FactGrainV2
    dedupe_key_refs: tuple[LogicalFieldRefV1, ...] = Field(min_length=1, max_length=16)
    result_schema_ref: VersionedArtifactRefV1
    parameter_bindings_ref: VersionedArtifactRefV1
    budget: QueryExecutionBudgetV1
    cancellation_policy: QueryCancellationPolicyV1

    @model_validator(mode="after")
    def _governance_closure_is_complete(self) -> "_GovernedAnalyticsQuerySpecPayloadV1":
        if self.revision == 1:
            if self.parent_spec_ref is not None:
                raise ValueError("initial query spec cannot carry a parent ref")
        else:
            parent = self.parent_spec_ref
            if parent is None:
                raise ValueError("revised query spec requires its immediate parent ref")
            if (
                parent.artifact_id != self.spec_id
                or parent.artifact_schema_version != self._parent_schema_version
                or parent.revision != self.revision - 1
            ):
                raise ValueError("query spec parent ref must identify the immediate revision")
        _unique_by_id(
            ((item.metric_id, item.definition_version) for item in self.metric_refs),
            "metric refs",
        )
        _unique_by_id(
            ((item.dimension_id, item.definition_version) for item in self.dimension_refs),
            "dimension refs",
        )
        _unique_by_id(
            ((item.status_policy_id, item.definition_version) for item in self.filter_policy_refs),
            "filter policy refs",
        )
        _unique_by_id(
            ((item.logical_field_id, item.definition_version) for item in self.dedupe_key_refs),
            "dedupe key refs",
        )
        _unique_artifacts(self.metric_definition_refs, "metric definition refs")
        _unique_artifacts(self.dimension_definition_refs, "dimension definition refs")
        _unique_artifacts(self.status_policy_definition_refs, "status policy definition refs")
        _unique_artifacts(self.source_binding_refs, "source binding refs")
        _unique_artifacts(self.data_profile_refs, "DataProfile refs")
        _unique_artifacts(self.row_policy_refs, "row policy refs")
        _unique_artifacts(self.field_policy_refs, "field policy refs")
        if any(
            item.artifact_schema_version
            not in {"single-source-data-profile.v1", "composite-data-profile.v1"}
            for item in self.data_profile_refs
        ):
            raise ValueError("DataProfile refs must identify published DataProfile artifacts")
        if any(
            item.artifact_schema_version != SOURCE_BINDING_V2_SCHEMA_VERSION
            for item in self.source_binding_refs
        ):
            raise ValueError(
                "source binding refs must identify published SourceBindingV2 artifacts"
            )
        if self.data_quality_gate_ref.artifact_schema_version != DATA_QUALITY_GATE_SCHEMA_VERSION:
            raise ValueError("query spec requires a typed data quality gate ref")
        _require_semantic_artifact_metadata(self)
        if any(
            not item.artifact_schema_version.startswith("row-policy.")
            for item in self.row_policy_refs
        ):
            raise ValueError("row policy refs must identify row-policy artifacts")
        if any(
            not item.artifact_schema_version.startswith("field-policy.")
            for item in self.field_policy_refs
        ):
            raise ValueError("field policy refs must identify field-policy artifacts")
        if not self.result_schema_ref.artifact_schema_version.startswith("analytics-data-view."):
            raise ValueError("result schema ref must identify an analytics data view schema")
        if not self.parameter_bindings_ref.artifact_schema_version.startswith(
            "governed-parameter-bindings."
        ):
            raise ValueError("parameter bindings ref must identify a governed parameter artifact")
        return self


class GovernedAnalyticsQuerySpecV1(_GovernedAnalyticsQuerySpecPayloadV1):
    """Self-verifying internal Execution artifact bound to Routing authority."""

    schema_version: Literal[GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION] = (
        GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(
        cls,
        *,
        analysis_directive: AnalysisDirectiveV2,
        metric_definitions: tuple[MetricDefinitionV2, ...],
        dimension_definitions: tuple[DimensionDefinitionV2, ...],
        time_role_definition: TimeRoleDefinitionV1,
        status_policy_definitions: tuple[StatusPolicyDefinitionV1, ...],
        source_bindings: tuple[SourceBindingV2, ...],
        data_quality_gate: SalesLogisticsDataQualityGateV1,
        **values: object,
    ) -> "GovernedAnalyticsQuerySpecV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        values.pop("analysis_directive_ref", None)
        for derived in (
            "metric_definition_refs",
            "dimension_definition_refs",
            "time_role_definition_ref",
            "status_policy_definition_refs",
            "source_binding_refs",
            "data_quality_gate_ref",
        ):
            values.pop(derived, None)
        payload = _GovernedAnalyticsQuerySpecPayloadV1.model_validate(
            {
                **values,
                "analysis_directive_ref": analysis_directive.to_ref(),
                "metric_definition_refs": tuple(item.to_ref() for item in metric_definitions),
                "dimension_definition_refs": tuple(item.to_ref() for item in dimension_definitions),
                "time_role_definition_ref": time_role_definition.to_ref(),
                "status_policy_definition_refs": tuple(
                    item.to_ref() for item in status_policy_definitions
                ),
                "source_binding_refs": tuple(item.to_ref() for item in source_bindings),
                "data_quality_gate_ref": data_quality_gate.to_ref(),
            }
        )
        _require_directive_semantic_closure(payload, analysis_directive)
        _require_resolved_artifacts(
            payload,
            metric_definitions=metric_definitions,
            dimension_definitions=dimension_definitions,
            time_role_definition=time_role_definition,
            status_policy_definitions=status_policy_definitions,
            source_bindings=source_bindings,
            data_quality_gate=data_quality_gate,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "GovernedAnalyticsQuerySpecV1":
        payload = _GovernedAnalyticsQuerySpecPayloadV1(
            **self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("governed analytics query spec content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.spec_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

    def matches_analysis_directive(self, directive: AnalysisDirectiveV2) -> bool:
        try:
            _require_directive_semantic_closure(self, directive)
        except ValueError:
            return False
        return True

    def require_analysis_directive(self, directive: AnalysisDirectiveV2) -> None:
        """Resolve-and-verify hook for the Execution artifact resolver."""

        _require_directive_semantic_closure(self, directive)

    def is_same_or_narrower_retry_of(self, parent: "GovernedAnalyticsQuerySpecV1") -> bool:
        """Pure, fail-closed retry comparison; unknown changes are never narrower."""

        return _is_same_or_narrower_retry(
            self,
            parent,
            expected_scope_grant_ref=parent.scope_grant_ref,
        )

    def require_same_or_narrower_retry_of(
        self,
        parent: "GovernedAnalyticsQuerySpecV1",
    ) -> None:
        if not self.is_same_or_narrower_retry_of(parent):
            raise ValueError("retry query spec must preserve or narrow every governed boundary")

    def require_same_or_narrower_retry_of_v2(
        self,
        parent: "GovernedAnalyticsQuerySpecV1",
        *,
        current_scope_grant_ref: ScopeGrantRef,
    ) -> None:
        """V2 retry permits only the exact, separately-validated child Grant ref."""

        if not _is_same_or_narrower_retry(
            self,
            parent,
            expected_scope_grant_ref=current_scope_grant_ref,
        ):
            raise ValueError("V2 retry query spec must preserve or narrow every governed boundary")


class FixedAnalyticsCatalogItem(Protocol):
    """Read-only logical descriptor resolved from the server-owned fixed catalog."""

    id: str
    query_version: str
    capability_id: str
    authorized_source_id: str
    metric_ids: tuple[str, ...]
    dimension_ids: tuple[str, ...]
    time_role_id: str
    status_policy_refs: tuple[str, ...]
    included_statuses: tuple[int, ...]
    separately_reported_statuses: tuple[int, ...]
    separate_status_result_fields: tuple[str, ...]
    fact_grain: str
    dedupe_key_refs: tuple[str, ...]
    parameters: tuple[object, ...]
    result_fields: tuple[str, ...]
    source_binding_ref: VersionedArtifactRefV1
    data_profile_ref: VersionedArtifactRefV1
    scope_grant_ref: ScopeGrantRef
    row_policy_refs: tuple[str, ...]
    field_policy_refs: tuple[str, ...]
    budget: QueryExecutionBudgetV1
    limitation_codes: tuple[str, ...]
    sql_template_hash: str


class FixedParameterBindings(Protocol):
    query_id: str
    query_version: str
    parameters: tuple[object, ...]

    def to_ref(self) -> VersionedArtifactRefV1: ...


class _GovernedAnalyticsQuerySpecPayloadV2(_GovernedAnalyticsQuerySpecPayloadV1):
    _parent_schema_version: ClassVar[str] = GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION
    query_template_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_id: RegistryId
    entity_id: RegistryId
    metric_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=64)
    dimension_ids: tuple[RegistryId, ...] = Field(default=(), max_length=64)
    period_start: date | datetime
    period_end_exclusive: date | datetime
    grouping: Literal["month"] = "month"
    parameters_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    query_catalog_ref: VersionedArtifactRefV1

    @field_validator("period_start", "period_end_exclusive", mode="before")
    @classmethod
    def _period_temporal_type_is_preserved(cls, value: object) -> object:
        # A midnight ISO timestamp must not coerce to a date during JSON replay.
        if isinstance(value, str) and ("T" in value or "t" in value or " " in value):
            value = datetime.fromisoformat(value)
        if isinstance(value, datetime) and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("QuerySpecV2 datetime periods must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _logical_catalog_projection_is_exact(self) -> "_GovernedAnalyticsQuerySpecPayloadV2":
        if self.metric_ids != tuple(item.metric_id for item in self.metric_refs):
            raise ValueError("QuerySpecV2 metric IDs must equal metric refs")
        if self.dimension_ids != tuple(item.dimension_id for item in self.dimension_refs):
            raise ValueError("QuerySpecV2 dimension IDs must equal dimension refs")
        if type(self.period_start) is not type(self.period_end_exclusive):
            raise ValueError("QuerySpecV2 period boundaries must use one temporal type")
        if self.period_start >= self.period_end_exclusive:
            raise ValueError("QuerySpecV2 periods must be ordered")
        if not isinstance(self.period_start, datetime) and (
            self.period_start.day != 1 or self.period_end_exclusive.day != 1
        ):
            raise ValueError("QuerySpecV2 date periods must be calendar-month boundaries")
        if self.parameters_hash != self.parameter_bindings_ref.artifact_hash:
            raise ValueError("QuerySpecV2 parameters hash must equal the binding artifact hash")
        if (
            self.query_catalog_ref.artifact_schema_version
            != GOVERNED_ANALYTICS_QUERY_CATALOG_ENTRY_SCHEMA_VERSION
            or self.query_catalog_ref.artifact_id
            != f"analytics-query-catalog-entry:{self.query_id}:{self.query_version}"
        ):
            raise ValueError("QuerySpecV2 catalog ref identity mismatch")
        return self


class GovernedAnalyticsQuerySpecV2(_GovernedAnalyticsQuerySpecPayloadV2):
    """Catalog-closed QuerySpec without SQL or physical-source identifiers."""

    schema_version: Literal[GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION] = (
        GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create_from_catalog_item(
        cls,
        *,
        catalog_item: FixedAnalyticsCatalogItem,
        analysis_directive: AnalysisDirectiveV2,
        metric_definitions: tuple[MetricDefinitionV2, ...],
        dimension_definitions: tuple[DimensionDefinitionV2, ...],
        time_role_definition: TimeRoleDefinitionV1,
        status_policy_definitions: tuple[StatusPolicyDefinitionV1, ...],
        source_bindings: tuple[SourceBindingV2, ...],
        data_quality_gate: SalesLogisticsDataQualityGateV1,
        row_policy_refs: tuple[VersionedArtifactRefV1, ...],
        field_policy_refs: tuple[VersionedArtifactRefV1, ...],
        parameter_bindings: FixedParameterBindings,
        **values: object,
    ) -> "GovernedAnalyticsQuerySpecV2":
        """Create only from a descriptor already resolved by ``QueryCatalog``."""

        for forbidden in (
            "query_id",
            "query_version",
            "capability_id",
            "query_template_hash",
            "metric_refs",
            "dimension_refs",
            "time_role_ref",
            "filter_policy_refs",
            "source_binding_refs",
            "data_profile_refs",
            "scope_grant_ref",
            "expected_fact_grain",
            "dedupe_key_refs",
            "budget",
            "source_id",
            "entity_id",
            "metric_ids",
            "dimension_ids",
            "period_start",
            "period_end_exclusive",
            "grouping",
            "parameters_hash",
            "parameter_bindings_ref",
            "data_quality_gate_ref",
            "query_catalog_ref",
        ):
            if forbidden in values:
                raise ValueError(f"{forbidden} must derive from the fixed analytics catalog")
        if not metric_definitions:
            raise ValueError("fixed analytics catalog requires resolved metric definitions")
        resolved_metric_refs = tuple(
            MetricRefV2(metric_id=item.metric_id, definition_version=item.definition_version)
            for item in metric_definitions
        )
        resolved_dimension_refs = tuple(
            DimensionRefV2(
                dimension_id=item.dimension_id,
                definition_version=item.definition_version,
            )
            for item in dimension_definitions
        )
        resolved_status_refs = tuple(
            StatusPolicyRefV1(
                status_policy_id=item.status_policy_id,
                definition_version=item.definition_version,
            )
            for item in status_policy_definitions
        )
        if tuple(item.metric_id for item in resolved_metric_refs) != catalog_item.metric_ids:
            raise ValueError("fixed catalog metrics do not match resolved definitions")
        if (
            tuple(item.dimension_id for item in resolved_dimension_refs)
            != catalog_item.dimension_ids
        ):
            raise ValueError("fixed catalog dimensions do not match resolved definitions")
        if time_role_definition.time_role_id != catalog_item.time_role_id:
            raise ValueError("fixed catalog time role does not match resolved definition")
        if (
            tuple(
                f"{item.status_policy_id}.{item.definition_version}"
                for item in resolved_status_refs
            )
            != catalog_item.status_policy_refs
        ):
            raise ValueError("fixed catalog status policies do not match resolved definitions")
        if tuple(item.logical_field_id for item in metric_definitions[0].dedupe_key_refs) != (
            catalog_item.dedupe_key_refs
        ):
            raise ValueError("fixed catalog dedupe keys do not match metric definition")
        if tuple(item.to_ref() for item in source_bindings) != (catalog_item.source_binding_ref,):
            raise ValueError("fixed catalog SourceBinding does not match resolved artifact")
        if tuple(item.artifact_id for item in row_policy_refs) != catalog_item.row_policy_refs:
            raise ValueError("resolved row policy refs do not match the fixed catalog")
        if tuple(item.artifact_id for item in field_policy_refs) != catalog_item.field_policy_refs:
            raise ValueError("resolved field policy refs do not match the fixed catalog")
        if (
            parameter_bindings.query_id != catalog_item.id
            or parameter_bindings.query_version != catalog_item.query_version
        ):
            raise ValueError("parameter bindings do not match the fixed catalog query")
        parameter_values = {
            getattr(item, "parameter_name", ""): getattr(item, "value", None)
            for item in parameter_bindings.parameters
        }
        if set(parameter_values) != {"period_start", "period_end_exclusive"}:
            raise ValueError("fixed analytics catalog requires exactly two period parameters")
        parameter_bindings_ref = parameter_bindings.to_ref()
        query_catalog_ref = _catalog_item_ref(catalog_item)

        values.pop("schema_version", None)
        values.pop("content_hash", None)
        values.pop("analysis_directive_ref", None)
        for derived in (
            "metric_definition_refs",
            "dimension_definition_refs",
            "time_role_definition_ref",
            "status_policy_definition_refs",
            "data_quality_gate_ref",
        ):
            values.pop(derived, None)
        payload = _GovernedAnalyticsQuerySpecPayloadV2.model_validate(
            {
                **values,
                "analysis_directive_ref": analysis_directive.to_ref(),
                "query_id": catalog_item.id,
                "query_version": catalog_item.query_version,
                "capability_id": catalog_item.capability_id,
                "query_template_hash": catalog_item.sql_template_hash,
                "source_id": catalog_item.authorized_source_id,
                "entity_id": catalog_item.fact_grain,
                "metric_ids": catalog_item.metric_ids,
                "dimension_ids": catalog_item.dimension_ids,
                "period_start": parameter_values["period_start"],
                "period_end_exclusive": parameter_values["period_end_exclusive"],
                "grouping": "month",
                "parameters_hash": parameter_bindings_ref.artifact_hash,
                "query_catalog_ref": query_catalog_ref,
                "metric_refs": resolved_metric_refs,
                "dimension_refs": resolved_dimension_refs,
                "time_role_ref": TimeRoleRefV2(
                    time_role_id=time_role_definition.time_role_id,
                    definition_version=time_role_definition.definition_version,
                ),
                "filter_policy_refs": resolved_status_refs,
                "metric_definition_refs": tuple(item.to_ref() for item in metric_definitions),
                "dimension_definition_refs": tuple(item.to_ref() for item in dimension_definitions),
                "time_role_definition_ref": time_role_definition.to_ref(),
                "status_policy_definition_refs": tuple(
                    item.to_ref() for item in status_policy_definitions
                ),
                "source_binding_refs": (catalog_item.source_binding_ref,),
                "data_profile_refs": (catalog_item.data_profile_ref,),
                "data_quality_gate_ref": data_quality_gate.to_ref(),
                "scope_grant_ref": catalog_item.scope_grant_ref,
                "row_policy_refs": row_policy_refs,
                "field_policy_refs": field_policy_refs,
                "expected_fact_grain": catalog_item.fact_grain,
                "dedupe_key_refs": metric_definitions[0].dedupe_key_refs,
                "parameter_bindings_ref": parameter_bindings_ref,
                "budget": catalog_item.budget,
                "cancellation_policy": QueryCancellationPolicyV1(),
            }
        )
        _require_directive_semantic_closure(payload, analysis_directive)
        _require_resolved_artifacts(
            payload,
            metric_definitions=metric_definitions,
            dimension_definitions=dimension_definitions,
            time_role_definition=time_role_definition,
            status_policy_definitions=status_policy_definitions,
            source_bindings=source_bindings,
            data_quality_gate=data_quality_gate,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "GovernedAnalyticsQuerySpecV2":
        payload = _GovernedAnalyticsQuerySpecPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("governed analytics QuerySpecV2 content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.spec_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

    def require_analysis_directive(self, directive: AnalysisDirectiveV2) -> None:
        _require_directive_semantic_closure(self, directive)


def _catalog_item_ref(item: FixedAnalyticsCatalogItem) -> VersionedArtifactRefV1:
    """Seal the server-resolved logical catalog entry without exposing its SQL."""

    payload = {
        "schema_version": GOVERNED_ANALYTICS_QUERY_CATALOG_ENTRY_SCHEMA_VERSION,
        "query_id": item.id,
        "query_version": item.query_version,
        "capability_id": item.capability_id,
        "authorized_source_id": item.authorized_source_id,
        "metric_ids": item.metric_ids,
        "dimension_ids": item.dimension_ids,
        "time_role_id": item.time_role_id,
        "status_policy_refs": item.status_policy_refs,
        "included_statuses": item.included_statuses,
        "separately_reported_statuses": item.separately_reported_statuses,
        "separate_status_result_fields": item.separate_status_result_fields,
        "fact_grain": item.fact_grain,
        "dedupe_key_refs": item.dedupe_key_refs,
        "parameters": tuple(
            {
                "name": getattr(parameter, "name", ""),
                "value_type": getattr(parameter, "value_type", ""),
                "required": getattr(parameter, "required", True),
            }
            for parameter in item.parameters
        ),
        "result_fields": item.result_fields,
        "source_binding_ref": item.source_binding_ref.model_dump(mode="json", round_trip=True),
        "data_profile_ref": item.data_profile_ref.model_dump(mode="json", round_trip=True),
        "scope_grant_ref": item.scope_grant_ref.model_dump(mode="json", round_trip=True),
        "row_policy_refs": item.row_policy_refs,
        "field_policy_refs": item.field_policy_refs,
        "budget": item.budget.model_dump(mode="json", round_trip=True),
        "limitation_codes": item.limitation_codes,
        "query_template_hash": item.sql_template_hash,
    }
    return VersionedArtifactRefV1(
        artifact_id=f"analytics-query-catalog-entry:{item.id}:{item.query_version}",
        artifact_schema_version=GOVERNED_ANALYTICS_QUERY_CATALOG_ENTRY_SCHEMA_VERSION,
        revision=1,
        artifact_hash=canonical_sha256(payload),
    )


def _require_directive_semantic_closure(
    spec: _GovernedAnalyticsQuerySpecPayloadV1,
    directive: AnalysisDirectiveV2,
) -> None:
    if spec.analysis_directive_ref != directive.to_ref():
        raise ValueError("query spec must bind the exact AnalysisDirectiveV2 artifact")
    if spec.metric_refs != directive.metric_refs:
        raise ValueError("query spec metric refs must exactly equal the Analysis directive")
    if spec.dimension_refs != directive.dimension_refs:
        raise ValueError("query spec dimension refs must exactly equal the Analysis directive")
    if spec.time_role_ref != directive.time_role_ref:
        raise ValueError("query spec time role must equal the Analysis directive")
    if spec.filter_policy_refs != directive.filter_policy_refs:
        raise ValueError("query spec filter policies must equal the Analysis directive")


def _require_semantic_artifact_metadata(spec: _GovernedAnalyticsQuerySpecPayloadV1) -> None:
    expected = (
        (
            spec.metric_definition_refs,
            "metric",
            tuple((x.metric_id, x.definition_version) for x in spec.metric_refs),
        ),
        (
            spec.dimension_definition_refs,
            "dimension",
            tuple((x.dimension_id, x.definition_version) for x in spec.dimension_refs),
        ),
        (
            spec.status_policy_definition_refs,
            "status_policy",
            tuple((x.status_policy_id, x.definition_version) for x in spec.filter_policy_refs),
        ),
    )
    for refs, kind, logical in expected:
        actual = tuple((x.semantic_id, x.definition_version) for x in refs)
        if actual != logical or any(x.definition_kind != kind for x in refs):
            raise ValueError(f"{kind} definition artifact refs do not match semantic refs")
    time_ref = spec.time_role_definition_ref
    if time_ref.definition_kind != "time_role" or (
        time_ref.semantic_id,
        time_ref.definition_version,
    ) != (spec.time_role_ref.time_role_id, spec.time_role_ref.definition_version):
        raise ValueError("time-role definition artifact ref does not match semantic ref")


def _require_resolved_artifacts(
    spec: _GovernedAnalyticsQuerySpecPayloadV1,
    *,
    metric_definitions: tuple[MetricDefinitionV2, ...],
    dimension_definitions: tuple[DimensionDefinitionV2, ...],
    time_role_definition: TimeRoleDefinitionV1,
    status_policy_definitions: tuple[StatusPolicyDefinitionV1, ...],
    source_bindings: tuple[SourceBindingV2, ...],
    data_quality_gate: SalesLogisticsDataQualityGateV1,
) -> None:
    if tuple(item.to_ref() for item in metric_definitions) != spec.metric_definition_refs:
        raise ValueError("resolved metric definitions mismatch QuerySpec")
    if tuple(item.to_ref() for item in dimension_definitions) != spec.dimension_definition_refs:
        raise ValueError("resolved dimension definitions mismatch QuerySpec")
    if time_role_definition.to_ref() != spec.time_role_definition_ref:
        raise ValueError("resolved time-role definition mismatch QuerySpec")
    if (
        tuple(item.to_ref() for item in status_policy_definitions)
        != spec.status_policy_definition_refs
    ):
        raise ValueError("resolved status policies mismatch QuerySpec")
    if tuple(item.to_ref() for item in source_bindings) != spec.source_binding_refs:
        raise ValueError("resolved SourceBindings mismatch QuerySpec")
    if any(item.status != "enabled" for item in source_bindings):
        raise ValueError("analytics QuerySpec requires enabled owner-confirmed SourceBindings")
    if {item.profile_ref for item in source_bindings} != set(spec.data_profile_refs):
        raise ValueError("SourceBinding DataProfile refs mismatch QuerySpec")
    if data_quality_gate.to_ref() != spec.data_quality_gate_ref:
        raise ValueError("resolved data quality gate mismatch QuerySpec")
    data_quality_gate.require_query_scope(
        data_profile_refs=spec.data_profile_refs,
        fact_grain=spec.expected_fact_grain,
        dedupe_key_ids=tuple(item.logical_field_id for item in spec.dedupe_key_refs),
    )


def _unique_by_id(refs: Iterable[tuple[str, str]], label: str) -> None:
    identifiers = tuple(identifier for identifier, _version in refs)
    if len(identifiers) != len(set(identifiers)):
        raise ValueError(f"query spec {label} must close each id to one version")


def _unique_scalars(values: Iterable[str], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"query spec {label} must be unique")


def _unique_artifacts(values: Iterable[VersionedArtifactRefV1], label: str) -> None:
    artifact_ids = tuple(value.artifact_id for value in values)
    if len(artifact_ids) != len(set(artifact_ids)):
        raise ValueError(f"query spec {label} must close each artifact id once")


def _is_subset(child: Iterable[object], parent: Iterable[object]) -> bool:
    return set(child) <= set(parent)


def _is_superset(child: Iterable[object], parent: Iterable[object]) -> bool:
    return set(child) >= set(parent)


def _is_same_or_narrower_retry(
    child: GovernedAnalyticsQuerySpecV1,
    parent: GovernedAnalyticsQuerySpecV1,
    *,
    expected_scope_grant_ref: ScopeGrantRef,
) -> bool:
    if child.revision != parent.revision + 1 or child.parent_spec_ref != parent.to_ref():
        return False
    invariant_pairs = (
        (child.spec_id, parent.spec_id),
        (child.analysis_directive_ref, parent.analysis_directive_ref),
        (child.query_id, parent.query_id),
        (child.query_version, parent.query_version),
        (child.capability_id, parent.capability_id),
        (child.metric_refs, parent.metric_refs),
        (child.dimension_refs, parent.dimension_refs),
        (child.time_role_ref, parent.time_role_ref),
        (child.filter_policy_refs, parent.filter_policy_refs),
        (child.metric_definition_refs, parent.metric_definition_refs),
        (child.dimension_definition_refs, parent.dimension_definition_refs),
        (child.time_role_definition_ref, parent.time_role_definition_ref),
        (child.status_policy_definition_refs, parent.status_policy_definition_refs),
        (child.data_quality_gate_ref, parent.data_quality_gate_ref),
        (child.scope_grant_ref, expected_scope_grant_ref),
        (child.expected_fact_grain, parent.expected_fact_grain),
        (child.dedupe_key_refs, parent.dedupe_key_refs),
        (child.result_schema_ref, parent.result_schema_ref),
        (child.parameter_bindings_ref, parent.parameter_bindings_ref),
        (child.cancellation_policy, parent.cancellation_policy),
    )
    if any(current != expected for current, expected in invariant_pairs):
        return False
    return (
        _is_subset(child.source_binding_refs, parent.source_binding_refs)
        and _is_subset(child.data_profile_refs, parent.data_profile_refs)
        and _is_superset(child.row_policy_refs, parent.row_policy_refs)
        and _is_superset(child.field_policy_refs, parent.field_policy_refs)
        and child.budget.is_same_or_narrower_than(parent.budget)
    )
