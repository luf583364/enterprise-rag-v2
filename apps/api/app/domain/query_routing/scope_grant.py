"""Immutable request-scoped authorization grant for Query Routing."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Literal

from pydantic import Field, field_validator, model_serializer, model_validator

from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    AuthorizedKnowledgeBaseCatalogSnapshot,
)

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
    AuthorizedScopeGrantRefV3,
)

if TYPE_CHECKING:
    from app.domain.agent_run.execution_result import ScopeGrantRef

AUTHORIZED_SCOPE_GRANT_SCHEMA_VERSION = "authorized-scope-grant.v1"
AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION = "authorized-scope-grant.v3"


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


KNOWLEDGE_RECORD_GOAL_TYPES = ("business.order.lookup", "knowledge.question_answer")


def has_knowledge_record_composite_binding(grant: AuthorizedScopeGrant | None) -> bool:
    """One approved pair of goals; its nodes must still narrow each invocation."""
    return (
        grant is not None
        and grant.scope_outcome in {"full", "partial"}
        and grant.workspace == "hybrid"
        and grant.authorized_goal_types == KNOWLEDGE_RECORD_GOAL_TYPES
        and grant.requested_goal_types == KNOWLEDGE_RECORD_GOAL_TYPES
        and set(grant.authorized_capability_ids) == {"business_lookup", "knowledge_search"}
        and bool(grant.knowledge_base_ids)
        and not grant.attachment_refs
    )


def has_structured_file_lookup_binding(grant: AuthorizedScopeGrant | None) -> bool:
    """Read the original grant's source binding, never infer it from client scope."""
    if isinstance(grant, AuthorizedScopeGrantV3):
        return grant.scope_outcome != "denied" and any(
            has_goal_file_record_binding(item.goal_type, item) for item in grant.goal_grants
        )
    return (
        grant is not None
        and grant.scope_outcome != "denied"
        and grant.authorized_goal_types == ("business.order.lookup",)
        and {"business_lookup", "knowledge_search"}.issubset(grant.authorized_capability_ids)
        and bool(grant.knowledge_base_ids or grant.document_ids or grant.attachment_refs)
    )


def has_goal_file_record_binding(goal_type: str, grant: "GoalScopeGrantV1") -> bool:
    """Read one instance's existing dual-capability file authorization."""
    return (
        goal_type == "business.order.lookup"
        and grant.goal_type == goal_type
        and grant.outcome == "authorized"
        and {"business_lookup", "knowledge_search"}.issubset(grant.authorized_capability_ids)
        and bool(grant.knowledge_base_ids)
        and not grant.attachment_refs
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


_GOAL_SCOPE_FIELDS = (
    "authorized_capability_ids",
    "authorized_source_ids",
    "authorized_entity_ids",
    "knowledge_base_ids",
    "document_ids",
    "attachment_refs",
    "row_policy_refs",
    "field_policy_refs",
)


class GoalScopeGrantV1(ContractModel):
    """One goal instance's authorized subset, never inferred from type alone."""

    goal_id: ContractId
    goal_type: NonEmptyStr
    outcome: Literal["authorized", "denied"]
    authorized_capability_ids: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    authorized_source_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    authorized_entity_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)
    knowledge_base_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    document_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)
    attachment_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    row_policy_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    field_policy_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)

    @field_validator(*_GOAL_SCOPE_FIELDS)
    @classmethod
    def _sets_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if tuple(sorted(set(value))) != value:
            raise ValueError("goal scope set fields must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _denied_has_no_resources(self) -> "GoalScopeGrantV1":
        if self.outcome == "denied" and any(getattr(self, field) for field in _GOAL_SCOPE_FIELDS):
            raise ValueError("denied goal cannot carry authorized scope")
        return self


class GoalDocumentScopePairV1(ContractModel):
    """One exact, server-selected document in an authorized source/KB pair."""

    goal_id: ContractId
    candidate_id: ContractId
    subject_id: ContractId | None = None
    source_id: ContractId
    identity: AuthorizedDocumentIdentityV1
    matched_name_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    selection_origin: Literal["query", "clarification"]


class GoalDocumentScopeDerivationV1(ContractModel):
    """Request-only child authority; never a mutation of the source registry."""

    schema_version: Literal["goal-document-scope-derivation.v1"] = (
        "goal-document-scope-derivation.v1"
    )
    parent_grant: AuthorizedScopeGrant
    catalog_snapshot: AuthorizedKnowledgeBaseCatalogSnapshot
    pairs: tuple[GoalDocumentScopePairV1, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def _bind_parent_and_catalog(self) -> "GoalDocumentScopeDerivationV1":
        import hashlib

        parent, catalog = self.parent_grant, self.catalog_snapshot
        if (
            type(parent) is not AuthorizedScopeGrant
            or parent.scope_outcome != "full"
            or not parent.knowledge_query_capability_granted
            or catalog.request_id != parent.request_id
            or catalog.trace_id != parent.trace_id
            or catalog.scope_grant_id != parent.grant_id
            or catalog.scope_grant_hash != parent.grant_hash
            or not parent.issued_at <= catalog.captured_at < parent.expires_at
            or catalog.expires_at > parent.expires_at
        ):
            raise ValueError("document derivation requires its original QUERY authority")
        refs = {ref.kb_id: ref for ref in catalog.knowledge_bases}
        seen = set()
        for pair in self.pairs:
            doc = pair.identity
            key = (pair.goal_id, pair.subject_id)
            if (
                key in seen
                or pair.source_id not in parent.authorized_source_ids
                or doc.kb_id not in parent.knowledge_base_ids
                or (parent.document_ids and doc.document_id not in parent.document_ids)
                or doc.kb_id not in refs
                or refs[doc.kb_id].release_id != doc.release_id
                or hashlib.sha256(doc.display_name.encode("utf-8")).hexdigest()
                != pair.matched_name_sha256
            ):
                raise ValueError("document derivation pair is outside its parent/catalog")
            seen.add(key)
        return self

    def require_grant(self, grant: "AuthorizedScopeGrantV3") -> None:
        parent = self.parent_grant
        for field in (*_IDENTITY_FIELDS, "issued_at", "expires_at", "authorization_revalidate_at"):
            if getattr(grant, field) != getattr(parent, field):
                raise ValueError("document derivation changed parent authority")
        for field in _SET_FIELDS:
            if field != "document_ids" and not set(getattr(grant, field)) <= set(
                getattr(parent, field)
            ):
                raise ValueError("document derivation broadened non-document authority")
        if grant.parent_grant_hash != parent.grant_hash or grant.scope_outcome != "full":
            raise ValueError("document derivation parent mismatch")
        goals = {item.goal_id: item for item in grant.goal_grants}
        for field in ("knowledge_base_ids", "authorized_source_ids"):
            if set(getattr(grant, field)) != {
                value for goal in grant.goal_grants for value in getattr(goal, field)
            }:
                raise ValueError("document derivation request scope is not exact")
        if set(grant.document_ids) != {pair.identity.document_id for pair in self.pairs}:
            raise ValueError("document derivation does not cover the exact child scope")
        for goal_id in {pair.goal_id for pair in self.pairs}:
            pairs = [pair for pair in self.pairs if pair.goal_id == goal_id]
            goal = goals.get(goal_id)
            if (
                goal is None
                or goal.goal_type != "knowledge.question_answer"
                or set(goal.document_ids) != {pair.identity.document_id for pair in pairs}
                or set(goal.knowledge_base_ids) != {pair.identity.kb_id for pair in pairs}
                or set(goal.authorized_source_ids) != {pair.source_id for pair in pairs}
            ):
                raise ValueError("document derivation does not match goal scope")
        if any(
            goal.document_ids and not any(pair.goal_id == goal.goal_id for pair in self.pairs)
            for goal in grant.goal_grants
        ):
            raise ValueError("document derivation is missing a goal")

    def require_current(
        self,
        grant: "AuthorizedScopeGrantV3",
        snapshot: AuthorizedKnowledgeBaseCatalogSnapshot,
        identities: tuple[AuthorizedDocumentIdentityV1, ...],
        *,
        at: datetime,
    ) -> None:
        """Execution/Evidence independently recheck exact lineage, never rematch names."""
        self.require_grant(grant)
        parent = self.parent_grant
        if (
            not self.catalog_snapshot.captured_at <= snapshot.captured_at <= at
            or not grant.issued_at <= at < min(grant.expires_at, snapshot.expires_at)
            or (
                parent.authorization_revalidate_at is not None
                and at >= parent.authorization_revalidate_at
            )
            or snapshot.request_id != grant.request_id
            or snapshot.trace_id != grant.trace_id
            or snapshot.scope_grant_id != grant.grant_id
            or snapshot.scope_grant_hash != grant.grant_hash
        ):
            raise ValueError("document derivation expired or changed request")
        original_refs = {ref.kb_id: ref for ref in self.catalog_snapshot.knowledge_bases}
        current_refs = {ref.kb_id: ref for ref in snapshot.knowledge_bases}
        by_pair = {(item.kb_id, item.document_id): item for item in identities}
        if len(by_pair) != len(identities) or any(
            current_refs.get(pair.identity.kb_id) != original_refs.get(pair.identity.kb_id)
            or by_pair.get((pair.identity.kb_id, pair.identity.document_id)) != pair.identity
            for pair in self.pairs
            if pair.identity.kb_id in current_refs
        ):
            raise ValueError("document derivation release/revision changed")
        # A capability may consume only some goals; every consumed document must be proved.
        selected = {(pair.identity.kb_id, pair.identity.document_id) for pair in self.pairs}
        if any((item.kb_id, item.document_id) not in selected for item in identities):
            raise ValueError("document derivation contains an unselected document")


class AuthorizedScopeGrantV3(AuthorizedScopeGrant):
    """Dormant per-instance grant contract; issuance requires P4 authorization."""

    schema_version: Literal[AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION] = (
        AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION
    )
    grant_version: Literal[AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION] = (
        AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION
    )
    query_envelope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    release_id: ContractId
    goal_registry_version: NonEmptyStr
    goal_grants: tuple[GoalScopeGrantV1, ...] = Field(min_length=1, max_length=32)
    document_scope_derivation: GoalDocumentScopeDerivationV1 | None = None

    @model_serializer(mode="wrap")
    def _legacy_shape_without_derivation(self, handler):
        payload = handler(self)
        if self.document_scope_derivation is None:
            payload.pop("document_scope_derivation", None)
        return payload

    @model_validator(mode="after")
    def _bind_instances_to_request_upper_bound(self) -> "AuthorizedScopeGrantV3":
        ids = [item.goal_id for item in self.goal_grants]
        if len(ids) != len(set(ids)):
            raise ValueError("goal grant ids must be unique")
        if {item.goal_type for item in self.goal_grants} != set(self.requested_goal_types):
            raise ValueError("goal grant types must match requested goal types")
        authorized = [item for item in self.goal_grants if item.outcome == "authorized"]
        if {item.goal_type for item in authorized} != set(self.authorized_goal_types):
            raise ValueError("authorized goal instances must match authorized goal types")
        if self.scope_outcome == "denied":
            if authorized:
                raise ValueError("denied request cannot authorize goal instances")
        elif len(authorized) != len(self.goal_grants):
            # Owner policy: any authorization denial terminates the request.
            raise ValueError("mixed authorized and denied goals cannot proceed")
        for item in self.goal_grants:
            for field in _GOAL_SCOPE_FIELDS:
                if not set(getattr(item, field)).issubset(getattr(self, field)):
                    raise ValueError(f"goal scope broadens request {field}")
        if self.document_scope_derivation is not None:
            self.document_scope_derivation.require_grant(self)
        return self

    def to_execution_ref(self) -> "ScopeGrantRef":
        raise ValueError("v3 execution binding unavailable until per-goal validation is wired")

    def to_route_ref_v3(self) -> AuthorizedScopeGrantRefV3:
        """Only the explicit v3 route validator may consume this reference."""

        if self.scope_outcome != "full":
            raise ValueError("non-full v3 Grant cannot bind a proceeding route")
        return AuthorizedScopeGrantRefV3(
            grant_id=self.grant_id,
            grant_hash=self.grant_hash,
            expires_at=self.expires_at,
            authorization_revision=self.authorization_revision,
            authorization_revalidate_at=self.authorization_revalidate_at,
        )

    def to_ref(self) -> AuthorizedScopeGrantRef:
        raise ValueError("v3 RoutePlan binding unavailable until per-goal validation is wired")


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


class AuthorizationScopeSealV1(ContractModel):
    """Non-executable fingerprint of the original full request authorization.

    Equality is deliberately stricter than subset comparison: any later
    authorization change ends this clarification chain until a new request.
    Resource IDs are not persisted in this seal.
    """

    schema_version: Literal["authorization-scope-seal.v1"] = "authorization-scope-seal.v1"
    original_grant_ref: AuthorizedScopeGrantRef
    stable_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _only_legacy_request_ceiling(self) -> "AuthorizationScopeSealV1":
        if self.original_grant_ref.grant_version != AUTHORIZED_SCOPE_GRANT_SCHEMA_VERSION:
            raise ValueError("scope seal requires a legacy full request grant")
        return self

    @classmethod
    def from_grant(cls, grant: AuthorizedScopeGrant) -> "AuthorizationScopeSealV1":
        if type(grant) is not AuthorizedScopeGrant or grant.scope_outcome != "full":
            raise ValueError("scope seal requires a legacy full request grant")
        return cls(
            original_grant_ref=grant.to_ref(),
            stable_scope_hash=_stable_scope_projection_hash(grant),
        )

    def require_same_fresh_scope(self, current: AuthorizedScopeGrant, *, now: datetime) -> None:
        """Fail closed before a clarified answer can use a newer authorization."""

        ceiling = self.original_grant_ref
        if now.tzinfo is None or now.utcoffset() is None:
            raise ScopeBroadeningError("authorization comparison time must be aware")
        if now >= ceiling.expires_at or (
            ceiling.authorization_revalidate_at is not None
            and now >= ceiling.authorization_revalidate_at
        ):
            raise ScopeBroadeningError("original authorization ceiling expired")
        if (
            type(current) is not AuthorizedScopeGrant
            or current.scope_outcome != "full"
            or current.grant_version != ceiling.grant_version
            or current.grant_id == ceiling.grant_id
            or not current.issued_at <= now < current.expires_at
            or (
                current.authorization_revalidate_at is not None
                and now >= current.authorization_revalidate_at
            )
        ):
            raise ScopeBroadeningError("clarification requires a fresh grant")
        if (
            current.authorization_revision != ceiling.authorization_revision
            or _stable_scope_projection_hash(current) != self.stable_scope_hash
        ):
            raise ScopeBroadeningError("authorization scope changed")


def _stable_scope_projection_hash(grant: AuthorizedScopeGrant) -> str:
    """Hash only scope-stable fields; request/trace/grant IDs rotate per turn."""

    return canonical_sha256(
        {
            "grant_version": grant.grant_version,
            "scope_outcome": grant.scope_outcome,
            "identity": {
                field: getattr(grant, field)
                for field in _IDENTITY_FIELDS
                if field not in {"request_id", "trace_id"}
            },
            "resources": {field: getattr(grant, field) for field in _SET_FIELDS},
        }
    )


def assert_scope_not_broadened(
    previous: AuthorizedScopeGrant,
    current: AuthorizedScopeGrant,
) -> None:
    """Fail unless ``current`` is the same or a strict subset of ``previous``."""

    if type(previous) is not type(current):
        raise ScopeBroadeningError("retry cannot change scope grant contract version")
    if isinstance(previous, AuthorizedScopeGrantV2) and isinstance(current, AuthorizedScopeGrantV2):
        if current.resolved_analysis_output_ref != previous.resolved_analysis_output_ref:
            raise ScopeBroadeningError("retry changed resolved_analysis_output_ref")
        if current.authorized_analysis_output_ref is not None and (
            current.authorized_analysis_output_ref != previous.authorized_analysis_output_ref
        ):
            raise ScopeBroadeningError("retry broadened authorized_analysis_output_ref")
    if isinstance(previous, AuthorizedScopeGrantV3) and isinstance(current, AuthorizedScopeGrantV3):
        if current.document_scope_derivation != previous.document_scope_derivation:
            raise ScopeBroadeningError("retry changed document derivation")
        for field in ("query_envelope_hash", "release_id", "goal_registry_version"):
            if getattr(current, field) != getattr(previous, field):
                raise ScopeBroadeningError(f"retry changed immutable field: {field}")
        previous_by_id = {item.goal_id: item for item in previous.goal_grants}
        current_by_id = {item.goal_id: item for item in current.goal_grants}
        if previous_by_id.keys() != current_by_id.keys():
            raise ScopeBroadeningError("retry changed goal grant instances")
        for goal_id, item in current_by_id.items():
            old = previous_by_id[goal_id]
            if item.goal_type != old.goal_type:
                raise ScopeBroadeningError("retry changed goal grant type")
            if item.outcome == "authorized" and old.outcome == "denied":
                raise ScopeBroadeningError("retry authorized a denied goal")
            for field in _GOAL_SCOPE_FIELDS:
                if not set(getattr(item, field)).issubset(getattr(old, field)):
                    raise ScopeBroadeningError(f"retry broadened goal {goal_id} {field}")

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
