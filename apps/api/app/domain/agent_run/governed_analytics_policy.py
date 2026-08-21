"""Sealed logical row/field policies for governed P0 sales analytics.

The artifacts in this module are control-plane descriptions only.  They carry
logical identifiers and predicates; executable SQL, provider details, physical
schema names, and unrestricted projections have no place in the contract.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

ROW_POLICY_ARTIFACT_SCHEMA_VERSION = "row-policy.v1"
FIELD_POLICY_ARTIFACT_SCHEMA_VERSION = "field-policy.v1"

P0_SALES_ROW_POLICY_ID = "row-policy:p0-sales.v1"
P0_SALES_FIELD_POLICY_ID = "field-policy:p0-sales.v1"
P0_SALES_POLICY_VERSION = "p0-sales.v1"
P0_SALES_SOURCE_IDS = ("or-sales-operational",)
P0_SALES_METRIC_IDS = (
    "sales_order_count",
    "sales_amount_total",
    "sales_actual_payable_total",
    "locked_sales_order_count",
    "locked_sales_amount_total",
    "locked_sales_actual_payable_total",
)
P0_SALES_DIMENSION_IDS = ("sales_month",)
P0_SALES_ALLOWED_LOGICAL_FIELDS = (
    "actual_payable_amount",
    "order_date",
    "sales_order_status",
    "source_order_id",
    "total_amount",
    "sales_month",
    *P0_SALES_METRIC_IDS,
)

_SHA256_PATTERN = r"^[0-9a-f]{64}$"

__all__ = [
    "FIELD_POLICY_ARTIFACT_SCHEMA_VERSION",
    "P0_SALES_ALLOWED_LOGICAL_FIELDS",
    "P0_SALES_DIMENSION_IDS",
    "P0_SALES_FIELD_POLICY_ID",
    "P0_SALES_METRIC_IDS",
    "P0_SALES_POLICY_VERSION",
    "P0_SALES_ROW_POLICY_ID",
    "P0_SALES_SOURCE_IDS",
    "ROW_POLICY_ARTIFACT_SCHEMA_VERSION",
    "FieldPolicyArtifactV1",
    "GovernedAnalyticsPolicyResolutionError",
    "GovernedAnalyticsPolicyScopeV1",
    "ResolvedGovernedAnalyticsPoliciesV1",
    "RowPolicyArtifactV1",
    "SalesStatusBucketPredicateV1",
    "resolve_governed_analytics_policies",
]


def _require_sorted_unique(values: tuple[str, ...], label: str) -> tuple[str, ...]:
    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{label} must be sorted and unique")
    return values


def _require_unique(values: tuple[str, ...], label: str) -> tuple[str, ...]:
    if len(values) != len(set(values)):
        raise ValueError(f"{label} must be unique")
    return values


class GovernedAnalyticsPolicyScopeV1(ContractModel):
    """The logical scope a policy is allowed to govern."""

    authorized_source_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    authorized_entity_ids: tuple[ContractId, ...] = Field(default=(), max_length=128)
    allowed_metric_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    allowed_dimension_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)

    @field_validator("authorized_source_ids", "authorized_entity_ids")
    @classmethod
    def _scope_sets_are_canonical(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_sorted_unique(value, "policy scope sets")

    @field_validator("allowed_metric_ids", "allowed_dimension_ids")
    @classmethod
    def _semantic_sets_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_unique(value, "policy semantic scope sets")


class SalesStatusBucketPredicateV1(ContractModel):
    """P0 logical status selection without a physical field or SQL fragment."""

    predicate_id: Literal["p0-sales-order-status-buckets"] = "p0-sales-order-status-buckets"
    logical_field_id: Literal["sales_order_status"] = "sales_order_status"
    operator: Literal["status_bucket"] = "status_bucket"
    default_included_statuses: tuple[Literal[4], Literal[5]] = (4, 5)
    separately_reported_statuses: tuple[Literal[7]] = (7,)


class _PolicyIdentityV1(ContractModel):
    policy_id: ContractId
    revision: int = Field(default=1, ge=1)
    policy_version: NonEmptyStr
    scope: GovernedAnalyticsPolicyScopeV1

    @model_validator(mode="after")
    def _p0_semantic_scope_is_closed(self) -> "_PolicyIdentityV1":
        if self.policy_version != P0_SALES_POLICY_VERSION:
            raise ValueError("P0 governed sales policies require the approved policy version")
        if self.scope.authorized_source_ids != P0_SALES_SOURCE_IDS:
            raise ValueError("P0 governed sales policies are restricted to the OR sales source")
        if self.scope.allowed_metric_ids != P0_SALES_METRIC_IDS:
            raise ValueError("P0 governed sales metric scope must match the owner decision")
        if self.scope.allowed_dimension_ids != P0_SALES_DIMENSION_IDS:
            raise ValueError("P0 governed sales dimension scope must match the owner decision")
        return self


class _RowPolicyPayloadV1(_PolicyIdentityV1):
    policy_id: Literal[P0_SALES_ROW_POLICY_ID] = P0_SALES_ROW_POLICY_ID
    logical_predicates: tuple[SalesStatusBucketPredicateV1] = Field(min_length=1, max_length=1)


class RowPolicyArtifactV1(_RowPolicyPayloadV1):
    """Self-verifying P0 row policy referenced by an authorized grant."""

    schema_version: Literal[ROW_POLICY_ARTIFACT_SCHEMA_VERSION] = ROW_POLICY_ARTIFACT_SCHEMA_VERSION
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def create(cls, **values: object) -> "RowPolicyArtifactV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _RowPolicyPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_is_untampered(self) -> "RowPolicyArtifactV1":
        payload = _RowPolicyPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("row policy content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.policy_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class _FieldPolicyPayloadV1(_PolicyIdentityV1):
    policy_id: Literal[P0_SALES_FIELD_POLICY_ID] = P0_SALES_FIELD_POLICY_ID
    allowlisted_logical_fields: tuple[ContractId, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _projection_is_exactly_the_p0_allowlist(self) -> "_FieldPolicyPayloadV1":
        if self.allowlisted_logical_fields != P0_SALES_ALLOWED_LOGICAL_FIELDS:
            raise ValueError("field policy projection must equal the P0 logical allowlist")
        return self


class FieldPolicyArtifactV1(_FieldPolicyPayloadV1):
    """Self-verifying output projection containing logical fields only."""

    schema_version: Literal[FIELD_POLICY_ARTIFACT_SCHEMA_VERSION] = (
        FIELD_POLICY_ARTIFACT_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def create(cls, **values: object) -> "FieldPolicyArtifactV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _FieldPolicyPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_is_untampered(self) -> "FieldPolicyArtifactV1":
        payload = _FieldPolicyPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("field policy content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.policy_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class ResolvedGovernedAnalyticsPoliciesV1(ContractModel):
    """Exact policy closure selected for one authorized request execution."""

    request_id: ContractId
    trace_id: ContractId
    source_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    entity_ids: tuple[ContractId, ...] = Field(default=(), max_length=128)
    metric_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    dimension_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    row_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    field_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(
        min_length=1,
        max_length=32,
    )

    @field_validator("source_ids", "entity_ids")
    @classmethod
    def _requested_sets_are_canonical(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_sorted_unique(value, "resolved policy scope sets")

    @field_validator("metric_ids", "dimension_ids")
    @classmethod
    def _requested_semantics_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_unique(value, "resolved policy semantic scope")


class _PolicyResolutionRequestV1(ContractModel):
    request_id: ContractId
    trace_id: ContractId
    source_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    entity_ids: tuple[ContractId, ...] = Field(default=(), max_length=128)
    metric_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    dimension_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)

    @field_validator("source_ids", "entity_ids")
    @classmethod
    def _requested_sets_are_canonical(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_sorted_unique(value, "requested policy scope sets")

    @field_validator("metric_ids", "dimension_ids")
    @classmethod
    def _requested_semantics_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_unique(value, "requested policy semantic scope")


class GovernedAnalyticsPolicyResolutionError(ValueError):
    """A grant and the published logical policy closure do not agree."""


def resolve_governed_analytics_policies(
    *,
    grant: AuthorizedScopeGrant,
    row_policies: Iterable[RowPolicyArtifactV1],
    field_policies: Iterable[FieldPolicyArtifactV1],
    request_id: str,
    trace_id: str,
    source_ids: tuple[str, ...],
    entity_ids: tuple[str, ...],
    metric_ids: tuple[str, ...],
    dimension_ids: tuple[str, ...],
) -> ResolvedGovernedAnalyticsPoliciesV1:
    """Resolve every exact grant ref and fail on any scope widening or ambiguity."""

    try:
        grant = AuthorizedScopeGrant.model_validate(grant.model_dump(mode="json", round_trip=True))
        request_scope = _PolicyResolutionRequestV1(
            request_id=request_id,
            trace_id=trace_id,
            source_ids=source_ids,
            entity_ids=entity_ids,
            metric_ids=metric_ids,
            dimension_ids=dimension_ids,
        )
    except (AttributeError, TypeError, ValueError) as exc:
        raise GovernedAnalyticsPolicyResolutionError("requested policy scope is invalid") from exc

    if grant.scope_outcome == "denied":
        raise GovernedAnalyticsPolicyResolutionError("denied grant cannot resolve policies")
    if request_scope.request_id != grant.request_id or request_scope.trace_id != grant.trace_id:
        raise GovernedAnalyticsPolicyResolutionError("policy request scope does not match grant")

    try:
        rows = tuple(
            RowPolicyArtifactV1.model_validate(policy.model_dump(mode="json", round_trip=True))
            for policy in row_policies
        )
        fields = tuple(
            FieldPolicyArtifactV1.model_validate(policy.model_dump(mode="json", round_trip=True))
            for policy in field_policies
        )
    except (AttributeError, TypeError, ValueError) as exc:
        raise GovernedAnalyticsPolicyResolutionError(
            "published policy artifact is invalid or unsealed"
        ) from exc
    row_by_id = _index_policies(rows, "row")
    field_by_id = _index_policies(fields, "field")
    if tuple(row_by_id) != grant.row_policy_refs:
        raise GovernedAnalyticsPolicyResolutionError(
            "published row policy IDs must exactly match the grant refs"
        )
    if tuple(field_by_id) != grant.field_policy_refs:
        raise GovernedAnalyticsPolicyResolutionError(
            "published field policy IDs must exactly match the grant refs"
        )

    grant_sources = set(grant.authorized_source_ids)
    grant_entities = set(grant.authorized_entity_ids)
    requested_sources = set(request_scope.source_ids)
    requested_entities = set(request_scope.entity_ids)
    if not requested_sources.issubset(grant_sources):
        raise GovernedAnalyticsPolicyResolutionError("requested sources exceed the grant")
    if not requested_entities.issubset(grant_entities):
        raise GovernedAnalyticsPolicyResolutionError("requested entities exceed the grant")

    for policy in (*rows, *fields):
        _verify_policy_scope(
            policy.scope,
            grant_sources=grant_sources,
            grant_entities=grant_entities,
            requested_sources=requested_sources,
            requested_entities=requested_entities,
            requested_metrics=set(request_scope.metric_ids),
            requested_dimensions=set(request_scope.dimension_ids),
        )

    return ResolvedGovernedAnalyticsPoliciesV1(
        **request_scope.model_dump(),
        row_policy_refs=tuple(policy.to_ref() for policy in rows),
        field_policy_refs=tuple(policy.to_ref() for policy in fields),
    )


def _index_policies(
    policies: tuple[RowPolicyArtifactV1, ...] | tuple[FieldPolicyArtifactV1, ...],
    label: str,
) -> dict[str, RowPolicyArtifactV1 | FieldPolicyArtifactV1]:
    indexed = {policy.policy_id: policy for policy in policies}
    if len(indexed) != len(policies):
        raise GovernedAnalyticsPolicyResolutionError(f"published {label} policy IDs must be unique")
    return indexed


def _verify_policy_scope(
    scope: GovernedAnalyticsPolicyScopeV1,
    *,
    grant_sources: set[str],
    grant_entities: set[str],
    requested_sources: set[str],
    requested_entities: set[str],
    requested_metrics: set[str],
    requested_dimensions: set[str],
) -> None:
    policy_sources = set(scope.authorized_source_ids)
    policy_entities = set(scope.authorized_entity_ids)
    if not policy_sources.issubset(grant_sources) or not requested_sources.issubset(policy_sources):
        raise GovernedAnalyticsPolicyResolutionError("row/field policy source scope mismatch")
    if not policy_entities.issubset(grant_entities) or not requested_entities.issubset(
        policy_entities
    ):
        raise GovernedAnalyticsPolicyResolutionError("row/field policy entity scope mismatch")
    if not requested_metrics.issubset(scope.allowed_metric_ids):
        raise GovernedAnalyticsPolicyResolutionError("requested metrics exceed policy scope")
    if not requested_dimensions.issubset(scope.allowed_dimension_ids):
        raise GovernedAnalyticsPolicyResolutionError("requested dimensions exceed policy scope")
