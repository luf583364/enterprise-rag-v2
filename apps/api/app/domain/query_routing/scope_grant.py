"""Immutable request-scoped authorization grant for Query Routing."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    AnalysisOutputArtifactRefV2,
    ContractId,
    ContractModel,
    NonEmptyStr,
)
from app.domain.query_routing.route_plan import (
    AUTHORIZED_SCOPE_GRANT_V2_SCHEMA_VERSION,
    REPORT_REQUEST_GOAL_TYPE,
    AuthorizedScopeGrantRef,
    AuthorizedScopeGrantRefV2,
)

if TYPE_CHECKING:
    from app.domain.agent_run.execution_result import ScopeGrantRef

AUTHORIZED_SCOPE_GRANT_SCHEMA_VERSION = "authorized-scope-grant.v1"


class AuthorizedScopeGrant(ContractModel):
    """Server-only authorization snapshot; RoutePlan carries only ``to_ref()``."""

    schema_version: Literal[AUTHORIZED_SCOPE_GRANT_SCHEMA_VERSION] = (
        AUTHORIZED_SCOPE_GRANT_SCHEMA_VERSION
    )
    grant_id: ContractId
    grant_version: Literal[AUTHORIZED_SCOPE_GRANT_SCHEMA_VERSION] = (
        AUTHORIZED_SCOPE_GRANT_SCHEMA_VERSION
    )
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    role: NonEmptyStr
    authorization_mode: Literal["legacy", "shadow", "enforce"] = "legacy"
    authorization_revision: int = Field(default=0, ge=0)
    knowledge_query_capability_granted: bool = False
    authorization_source_kinds: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple, max_length=16
    )
    authorized_resource_types: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=8)
    authorized_resource_actions: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple, max_length=16
    )
    workspace: Literal["knowledge", "business", "hybrid", "conversation"]
    capability_registry_version: NonEmptyStr
    data_profile_version: NonEmptyStr
    source_binding_version: NonEmptyStr
    requested_goal_types: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    authorized_goal_types: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    authorized_capability_ids: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple,
        max_length=64,
    )
    authorized_source_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    authorized_entity_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)
    knowledge_base_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    document_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)
    attachment_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    row_policy_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    field_policy_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    scope_outcome: Literal["full", "partial", "denied"]
    limitation_codes: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    denied_reason_codes: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    issued_at: datetime
    expires_at: datetime
    authorization_revalidate_at: datetime | None = None
    parent_grant_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator(
        "requested_goal_types",
        "authorized_goal_types",
        "authorized_capability_ids",
        "authorized_source_ids",
        "authorized_entity_ids",
        "knowledge_base_ids",
        "document_ids",
        "attachment_refs",
        "row_policy_refs",
        "field_policy_refs",
        "limitation_codes",
        "denied_reason_codes",
        "authorization_source_kinds",
        "authorized_resource_types",
        "authorized_resource_actions",
    )
    @classmethod
    def _sets_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if tuple(sorted(set(value))) != value:
            raise ValueError("scope set fields must be sorted and unique")
        return value

    @field_validator("issued_at", "expires_at", "authorization_revalidate_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return value
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("grant timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _validate_grant_shape(self) -> "AuthorizedScopeGrant":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id during compatibility rollout")
        if self.expires_at <= self.issued_at:
            raise ValueError("expires_at must be after issued_at")
        if (
            self.authorization_revalidate_at is not None
            and not self.issued_at < self.authorization_revalidate_at <= self.expires_at
        ):
            raise ValueError("authorization_revalidate_at must be inside grant lifetime")
        if not set(self.authorized_goal_types).issubset(self.requested_goal_types):
            raise ValueError("authorized goals must be a subset of requested goals")
        if self.scope_outcome == "full":
            if self.authorized_goal_types != self.requested_goal_types:
                raise ValueError("full scope must authorize every requested goal")
            if self.limitation_codes or self.denied_reason_codes:
                raise ValueError("full scope cannot contain limitation or denial codes")
        elif self.scope_outcome == "partial":
            if not self.authorized_goal_types:
                raise ValueError("partial scope must authorize at least one goal")
            if not self.limitation_codes:
                raise ValueError("partial scope requires limitation codes")
            if self.denied_reason_codes:
                raise ValueError("partial scope cannot expose denial reason codes")
        else:
            authorized_resources = (
                self.authorized_goal_types,
                self.authorized_capability_ids,
                self.authorized_source_ids,
                self.authorized_entity_ids,
                self.knowledge_base_ids,
                self.document_ids,
                self.attachment_refs,
                self.row_policy_refs,
                self.field_policy_refs,
            )
            if any(authorized_resources):
                raise ValueError("denied scope cannot authorize goals or resources")
            if not self.denied_reason_codes:
                raise ValueError("denied scope requires a safe denial reason code")
            if self.limitation_codes:
                raise ValueError("denied scope cannot contain limitation codes")
        return self

    @property
    def grant_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> AuthorizedScopeGrantRef:
        return AuthorizedScopeGrantRef(
            grant_id=self.grant_id,
            grant_version=self.grant_version,
            grant_hash=self.grant_hash,
            expires_at=self.expires_at,
            authorization_revision=self.authorization_revision,
            authorization_revalidate_at=self.authorization_revalidate_at,
        )

    def to_execution_ref(self) -> "ScopeGrantRef":
        """Return the richer neutral ref used at the Execution boundary."""

        from app.domain.agent_run.execution_result import ScopeGrantRef

        if self.scope_outcome == "denied":
            raise ValueError("denied ScopeGrant cannot bind an execution plan")
        return ScopeGrantRef(
            grant_id=self.grant_id,
            grant_version=self.grant_version,
            grant_hash=self.grant_hash,
            scope_outcome=self.scope_outcome,
            issued_at=self.issued_at,
            expires_at=self.expires_at,
            authorization_revision=self.authorization_revision,
            authorization_revalidate_at=self.authorization_revalidate_at,
        )


class AuthorizedScopeGrantV2(AuthorizedScopeGrant):
    """V1 grant plus exact authorization for one resolved AnalysisOutput."""

    schema_version: Literal[AUTHORIZED_SCOPE_GRANT_V2_SCHEMA_VERSION] = (
        AUTHORIZED_SCOPE_GRANT_V2_SCHEMA_VERSION
    )
    grant_version: Literal[AUTHORIZED_SCOPE_GRANT_V2_SCHEMA_VERSION] = (
        AUTHORIZED_SCOPE_GRANT_V2_SCHEMA_VERSION
    )
    resolved_analysis_output_ref: AnalysisOutputArtifactRefV2
    authorized_analysis_output_ref: AnalysisOutputArtifactRefV2 | None = None

    @model_validator(mode="after")
    def _bind_exact_analysis_output_authorization(self) -> "AuthorizedScopeGrantV2":
        if REPORT_REQUEST_GOAL_TYPE not in self.requested_goal_types:
            raise ValueError("historical AnalysisOutput scope requires a report goal")
        report_authorized = REPORT_REQUEST_GOAL_TYPE in self.authorized_goal_types
        if report_authorized:
            if self.authorized_analysis_output_ref != self.resolved_analysis_output_ref:
                raise ValueError("authorized AnalysisOutput ref must exactly match resolved ref")
        elif self.authorized_analysis_output_ref is not None:
            raise ValueError("unauthorized report goal cannot carry an AnalysisOutput ref")
        return self

    def to_ref(self) -> AuthorizedScopeGrantRefV2:
        return AuthorizedScopeGrantRefV2(
            grant_id=self.grant_id,
            grant_hash=self.grant_hash,
            expires_at=self.expires_at,
            authorization_revision=self.authorization_revision,
            authorization_revalidate_at=self.authorization_revalidate_at,
        )


class ScopeBroadeningError(ValueError):
    """A retry or replan attempted to broaden a previously issued grant."""


_IDENTITY_FIELDS = (
    "request_id",
    "trace_id",
    "actor_id",
    "role",
    "authorization_mode",
    "authorization_revision",
    "knowledge_query_capability_granted",
    "authorization_source_kinds",
    "authorized_resource_types",
    "authorized_resource_actions",
    "workspace",
    "capability_registry_version",
    "data_profile_version",
    "source_binding_version",
    "requested_goal_types",
)
_SET_FIELDS = (
    "authorized_goal_types",
    "authorized_capability_ids",
    "authorized_source_ids",
    "authorized_entity_ids",
    "knowledge_base_ids",
    "document_ids",
    "attachment_refs",
    "row_policy_refs",
    "field_policy_refs",
)
_OUTCOME_RANK = {"denied": 0, "partial": 1, "full": 2}


def assert_scope_not_broadened(
    previous: AuthorizedScopeGrant,
    current: AuthorizedScopeGrant,
) -> None:
    """Fail unless ``current`` is the same or a strict subset of ``previous``."""

    previous_is_v2 = isinstance(previous, AuthorizedScopeGrantV2)
    current_is_v2 = isinstance(current, AuthorizedScopeGrantV2)
    if previous_is_v2 != current_is_v2:
        raise ScopeBroadeningError("retry cannot change scope grant contract version")
    if previous_is_v2 and current_is_v2:
        if current.resolved_analysis_output_ref != previous.resolved_analysis_output_ref:
            raise ScopeBroadeningError("retry changed resolved_analysis_output_ref")
        if current.authorized_analysis_output_ref is not None and (
            current.authorized_analysis_output_ref != previous.authorized_analysis_output_ref
        ):
            raise ScopeBroadeningError("retry broadened authorized_analysis_output_ref")

    for field in _IDENTITY_FIELDS:
        if getattr(current, field) != getattr(previous, field):
            raise ScopeBroadeningError(f"retry changed immutable field: {field}")
    if current.grant_id == previous.grant_id:
        raise ScopeBroadeningError("retry must issue a new grant_id")
    if current.parent_grant_hash != previous.grant_hash:
        raise ScopeBroadeningError("retry parent_grant_hash must reference previous grant")
    if current.issued_at < previous.issued_at:
        raise ScopeBroadeningError("retry cannot move issued_at backwards")
    if current.expires_at > previous.expires_at:
        raise ScopeBroadeningError("retry cannot extend expires_at")
    if _OUTCOME_RANK[current.scope_outcome] > _OUTCOME_RANK[previous.scope_outcome]:
        raise ScopeBroadeningError("retry cannot improve scope_outcome")
    for field in _SET_FIELDS:
        if not set(getattr(current, field)).issubset(getattr(previous, field)):
            raise ScopeBroadeningError(f"retry broadened {field}")
