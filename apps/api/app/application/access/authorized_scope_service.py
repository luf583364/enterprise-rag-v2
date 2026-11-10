"""Request-scoped authorization intersection for semantic Goals."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import Field, ValidationError, model_validator

from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
    TemporaryAttachmentScopeResolver,
)
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotCapture,
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.policy import GOAL_CAPABILITY_REQUIREMENTS
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.agent_run.resolver import (
    EntityReference,
    GoalDocumentBindingV1,
    GoalDocumentMatchV1,
    GoalDocumentMatchV2,
    GoalDocumentSubjectBindingV1,
    ResolvedGoalV1,
    ResolvedGoalsV1,
    ResolvedUnderstanding,
    SourceBindingReference,
    resolve_goal_document_identities,
    resolve_goal_document_reply,
    resolve_goal_document_subjects,
    resolve_goal_document_subjects_partial,
    validate_requirement_spans,
)
from app.domain.agent_run.understanding import MultiGoalUnderstandingError
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.knowledge_base.snapshots import AuthorizedDocumentIdentityV1
from app.domain.query_routing.query_envelope import (
    ContractId,
    ContractModel,
    QueryEnvelope,
    RequestedResources,
    has_historical_analysis_ref,
)
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.original_goal_context import (
    GoalSlotRoutingContextV2,
    OriginalContextPacketProjectionV1,
)
from app.domain.query_routing.pending_state import (
    PendingDocumentIdentityDigestV1,
    PendingDocumentSubjectStateV1,
    PendingRouteStateV4,
    PendingRouteStateV5,
    hash_authorized_document_id,
)
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRef
from app.domain.query_routing.scope_grant import (
    AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION,
    AuthorizationScopeSealV1,
    AuthorizedScopeGrant,
    AuthorizedScopeGrantV3,
    GoalDocumentScopeDerivationV1,
    GoalDocumentScopePairV1,
    GoalScopeGrantV1,
    KNOWLEDGE_RECORD_GOAL_TYPES,
    ScopeBroadeningError,
)
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
    SourceBindingVersionedScopeRegistryProvider,
)
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    StaticScopeRegistryProvider,
)
from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID, LF_SALES_SOURCE_ID
from app.domain.db.slots import DbQueryType
from app.domain.skill_runtime.office import (
    OFFICE_CAPABILITY_ID,
    OFFICE_GOAL_TYPE,
    OfficeSkillInvocationV1,
)


def lf_authorization_source(subject_ref: str | None) -> str | None:
    """Existing governed source binding for an approved semantic subject."""
    if subject_ref is None:
        return None
    return {
        "sales_order": LF_SALES_SOURCE_ID,
        "logistics_shipment": LF_LOGISTICS_SOURCE_ID,
    }[subject_ref]


_BUSINESS_DATA_GOALS = frozenset(
    {
        "business.order.lookup",
        "business.descriptive_analysis",
        "business.comparison",
    }
)
_EXPLICIT_FILE_SCOPE_GOALS = frozenset({"knowledge.question_answer", "business.order.lookup"})


def needs_goal_document_binding(
    envelope: QueryEnvelope,
    resolved: ResolvedGoalsV1,
    *,
    require_selected_document_proof: bool = False,
    full_text_enabled: bool = False,
) -> bool:
    """One predicate for the request-wide resource ambiguity boundary."""

    requested = envelope.requested_resources
    file_goal_count = sum(
        goal.goal_type in _EXPLICIT_FILE_SCOPE_GOALS for goal in resolved.candidate.goal_candidates
    )
    return bool(
        full_text_enabled
        and any(
            goal.goal_type == "knowledge.question_answer"
            and goal.output_intent in {"summary", "comparison"}
            for goal in resolved.candidate.goal_candidates
        )
        or require_selected_document_proof
        and file_goal_count
        and requested.document_ids
        or file_goal_count > 1
        and (
            requested.document_ids
            or requested.attachment_refs
            or len(requested.knowledge_base_ids) > 1
        )
    )


def needs_goal_document_subject_binding(
    resolved: ResolvedGoalsV1, *, full_text_enabled: bool
) -> bool:
    """Full-document synthesis binds documents as subjects, including a single file."""
    return any(
        goal.goal_type == "knowledge.question_answer"
        and (
            len(goal.subject_mentions) > 1
            or full_text_enabled
            and bool(goal.subject_mentions)
            and goal.output_intent in {"summary", "comparison"}
        )
        for goal in resolved.candidate.goal_candidates
    )


@dataclass(frozen=True, slots=True)
class _ScopeBindings:
    entity_refs: tuple[EntityReference, ...]
    source_binding: SourceBindingReference | None


class MultiGoalAuthorizationUnavailable(ValueError):
    """Safe code for a composite scope that cannot be bound without guessing."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class GoalDocumentClarificationProofV1(ContractModel):
    """Non-executable authorization ceiling proof for an unresolved document."""

    schema_version: Literal["goal-document-clarification-proof.v1"] = (
        "goal-document-clarification-proof.v1"
    )
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    conversation_session_id: ContractId
    query_envelope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    release_id: ContractId
    request_upper_grant_ref: AuthorizedScopeGrantRef
    knowledge_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    unresolved_candidate_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    unresolved_goal_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _not_an_instance_grant(self) -> "GoalDocumentClarificationProofV1":
        if (
            self.request_id != self.trace_id
            or self.request_upper_grant_ref.grant_version
            == AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION
            or len(self.unresolved_candidate_ids) != len(self.unresolved_goal_ids)
            or len(set(self.unresolved_candidate_ids)) != len(self.unresolved_candidate_ids)
            or len(set(self.unresolved_goal_ids)) != len(self.unresolved_goal_ids)
        ):
            raise ValueError("invalid non-executable document clarification proof")
        return self

    @property
    def proof_hash(self) -> str:
        return canonical_sha256(self)


class GoalDocumentClarificationProofV2(GoalDocumentClarificationProofV1):
    """Same safe gap, plus a sealed upper scope and already-bound Goal IDs."""

    schema_version: Literal["goal-document-clarification-proof.v2"] = (
        "goal-document-clarification-proof.v2"
    )
    authorization_scope_seal: AuthorizationScopeSealV1
    confirmed_document_identities: tuple[PendingDocumentIdentityDigestV1, ...] = Field(
        default_factory=tuple, max_length=32
    )

    @model_validator(mode="after")
    def _seal_and_confirmed_goals_are_disjoint(self) -> "GoalDocumentClarificationProofV2":
        confirmed = self.confirmed_document_identities
        if self.authorization_scope_seal.original_grant_ref != self.request_upper_grant_ref:
            raise ValueError("document clarification scope seal mismatch")
        if (
            len({item.goal_id for item in confirmed}) != len(confirmed)
            or len({item.candidate_id for item in confirmed}) != len(confirmed)
            or set(item.goal_id for item in confirmed) & set(self.unresolved_goal_ids)
            or set(item.candidate_id for item in confirmed) & set(self.unresolved_candidate_ids)
        ):
            raise ValueError("confirmed document identities overlap unresolved goals")
        return self


class GoalDocumentSubjectClarificationProofV1(GoalDocumentClarificationProofV1):
    """Non-executable upper scope and per-subject identities for V5 only."""

    schema_version: Literal["goal-document-subject-clarification-proof.v1"] = (
        "goal-document-subject-clarification-proof.v1"
    )
    authorization_scope_seal: AuthorizationScopeSealV1
    document_subject_states: tuple[PendingDocumentSubjectStateV1, ...] = Field(
        min_length=1,
        max_length=128,
    )

    @model_validator(mode="after")
    def _matches_unresolved_subjects(self) -> "GoalDocumentSubjectClarificationProofV1":
        if self.authorization_scope_seal.original_grant_ref != self.request_upper_grant_ref:
            raise ValueError("document subject clarification scope seal mismatch")
        missing = tuple(
            dict.fromkeys(
                item.candidate_id
                for item in self.document_subject_states
                if item.confirmed_identity is None
            )
        )
        if missing != self.unresolved_candidate_ids:
            raise ValueError("document subject proof missing set mismatch")
        return self


class MultiGoalDocumentClarificationRequired(MultiGoalAuthorizationUnavailable):
    """Safe per-instance missing-document signal; no partial Grant is issued."""

    def __init__(self, proof: GoalDocumentClarificationProofV1) -> None:
        self.proof = proof
        self.candidate_ids = proof.unresolved_candidate_ids
        super().__init__("PER_GOAL_DOCUMENT_IDENTITY_UNRESOLVED")


class MultiGoalDocumentClarificationRequiredV2(MultiGoalAuthorizationUnavailable):
    """Opt-in v2 proof; old v3 state callers cannot catch this by accident."""

    def __init__(self, proof: GoalDocumentClarificationProofV2) -> None:
        self.proof = proof
        super().__init__("PER_GOAL_DOCUMENT_IDENTITY_UNRESOLVED")


class MultiGoalDocumentSubjectClarificationRequiredV1(MultiGoalAuthorizationUnavailable):
    """V5-only safe gap proof; never an instance Grant."""

    def __init__(self, proof: GoalDocumentSubjectClarificationProofV1) -> None:
        self.proof = proof
        super().__init__("PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED")


@dataclass(frozen=True, slots=True)
class AuthorizedGoalDocumentBindingV1:
    goal_id: str
    binding: GoalDocumentBindingV1


@dataclass(frozen=True, slots=True)
class GoalDocumentAuthorizationDecisionV1:
    """Internal Grant plus exact Release lineage; not a RoutePlan/Execution ref."""

    grant: AuthorizedScopeGrantV3
    request_upper_grant_hash: str | None = None
    knowledge_snapshot_hash: str | None = None
    document_bindings: tuple[AuthorizedGoalDocumentBindingV1, ...] = ()
    reply_match: GoalDocumentMatchV1 | None = None

    def __post_init__(self) -> None:
        require_document_scope_derivation(self)
        if not self.document_bindings:
            return
        if (
            self.grant.scope_outcome != "full"
            or self.request_upper_grant_hash is None
            or self.knowledge_snapshot_hash is None
        ):
            raise ValueError("document bindings require a full lineage-bound Grant")
        by_id = {item.goal_id: item for item in self.grant.goal_grants}
        ids = [item.goal_id for item in self.document_bindings]
        if len(ids) != len(set(ids)) or any(
            item.goal_id not in by_id
            or item.binding.kb_id not in by_id[item.goal_id].knowledge_base_ids
            or item.binding.document_id not in by_id[item.goal_id].document_ids
            for item in self.document_bindings
        ):
            raise ValueError("document binding must match one authorized Goal subset")
        if self.reply_match is not None and (
            self.reply_match.binding is None
            or self.reply_match.binding
            not in tuple(item.binding for item in self.document_bindings)
        ):
            raise ValueError("reply match must resolve to an authorized binding")


@dataclass(frozen=True, slots=True)
class AuthorizedGoalDocumentSubjectBindingV1:
    goal_id: str
    subject_binding: GoalDocumentSubjectBindingV1


@dataclass(frozen=True, slots=True)
class GoalDocumentAuthorizationDecisionV2:
    """Exact per-subject document pairs; a V3 Grant alone is not executable."""

    grant: AuthorizedScopeGrantV3
    request_upper_grant_hash: str | None = None
    knowledge_snapshot_hash: str | None = None
    subject_bindings: tuple[AuthorizedGoalDocumentSubjectBindingV1, ...] = ()

    def __post_init__(self) -> None:
        require_document_scope_derivation(self)
        if self.grant.scope_outcome == "denied":
            if self.subject_bindings:
                raise ValueError("denied request cannot bind document subjects")
            return
        if (
            self.grant.scope_outcome != "full"
            or not self.subject_bindings
            or self.request_upper_grant_hash is None
            or self.knowledge_snapshot_hash is None
        ):
            raise ValueError("document subjects require a full lineage-bound Grant")
        by_goal = {item.goal_id: item for item in self.grant.goal_grants}
        grouped: dict[str, list[GoalDocumentSubjectBindingV1]] = {}
        seen: set[tuple[str, str]] = set()
        for item in self.subject_bindings:
            key = (item.goal_id, item.subject_binding.subject_id)
            if key in seen or item.goal_id not in by_goal:
                raise ValueError("document subject binding identity is invalid")
            seen.add(key)
            grouped.setdefault(item.goal_id, []).append(item.subject_binding)
        for goal_id, bindings in grouped.items():
            scope = by_goal[goal_id]
            if (
                scope.goal_type != "knowledge.question_answer"
                or scope.knowledge_base_ids
                != tuple(sorted({item.binding.kb_id for item in bindings}))
                or scope.document_ids
                != tuple(sorted({item.binding.document_id for item in bindings}))
                or len({(item.binding.kb_id, item.binding.document_id) for item in bindings})
                != len(bindings)
            ):
                raise ValueError("document subject pairs must equal the authorized Goal subset")

    @property
    def decision_hash(self) -> str:
        """Bind the pair mapping to the Grant and active-Release snapshot."""

        return canonical_sha256(
            {
                "schema_version": "goal-document-authorization-decision.v2",
                "grant_hash": self.grant.grant_hash,
                "request_upper_grant_hash": self.request_upper_grant_hash,
                "knowledge_snapshot_hash": self.knowledge_snapshot_hash,
                "subject_bindings": [
                    {
                        "goal_id": item.goal_id,
                        "subject_id": item.subject_binding.subject_id,
                        "document": item.subject_binding.binding.model_dump(mode="json"),
                    }
                    for item in self.subject_bindings
                ],
            }
        )


def require_document_scope_derivation(
    decision: GoalDocumentAuthorizationDecisionV1 | GoalDocumentAuthorizationDecisionV2,
) -> None:
    proof = decision.grant.document_scope_derivation
    if proof is None:
        return
    proof.require_grant(decision.grant)
    if (
        decision.request_upper_grant_hash != proof.parent_grant.grant_hash
        or decision.knowledge_snapshot_hash != proof.catalog_snapshot.snapshot_hash
    ):
        raise ValueError("document derivation decision lineage mismatch")
    actual = (
        tuple(
            (item.goal_id, item.subject_binding.subject_id, item.subject_binding.binding)
            for item in decision.subject_bindings
        )
        if isinstance(decision, GoalDocumentAuthorizationDecisionV2)
        else tuple((item.goal_id, None, item.binding) for item in decision.document_bindings)
    )
    expected = tuple(
        (
            pair.goal_id,
            pair.subject_id,
            GoalDocumentBindingV1(
                candidate_id=pair.candidate_id,
                kb_id=pair.identity.kb_id,
                release_id=pair.identity.release_id,
                document_id=pair.identity.document_id,
                revision_id=pair.identity.revision_id,
                content_hash=pair.identity.content_hash,
                matched_name_sha256=pair.matched_name_sha256,
            ),
        )
        for pair in proof.pairs
    )
    if actual != expected:
        raise ValueError("document derivation decision pairs mismatch")


class MultiGoalDocumentSubjectsUnresolved(MultiGoalAuthorizationUnavailable):
    """Non-executable local missing-identity result; V4 cannot consume it yet."""

    def __init__(self, candidate_ids: tuple[str, ...]) -> None:
        self.candidate_ids = candidate_ids
        super().__init__("PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED")


@dataclass(frozen=True, slots=True)
class GoalDocumentReplyPreflightV1:
    """Fresh ACL/Release-bound reply candidate, never an executable Grant."""

    target_goal_id: str
    match: GoalDocumentMatchV1
    request_upper_grant_ref: AuthorizedScopeGrantRef
    knowledge_snapshot_hash: str

    def __post_init__(self) -> None:
        if self.request_upper_grant_ref.grant_version == AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION:
            raise ValueError("reply preflight cannot carry an instance Grant")


@dataclass(frozen=True, slots=True)
class GoalDocumentRevalidationV1:
    """Non-executable proof that stored identities survived one fresh ACL/Release read."""

    pending_state_hash: str
    current_upper_grant_ref: AuthorizedScopeGrantRef
    knowledge_snapshot_hash: str
    confirmed_goal_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GoalDocumentSubjectRevalidationV1:
    """Fresh non-executable proof for every stored V5 subject identity."""

    pending_state_hash: str
    current_upper_grant_ref: AuthorizedScopeGrantRef
    knowledge_snapshot_hash: str
    confirmed_subject_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GoalDocumentSubjectReplyPreflightV1:
    """One pinned V5 reply, matched under fresh scope; never executable."""

    pending_state_hash: str
    current_request_id: str
    current_query_envelope_hash: str
    target_goal_id: str
    target_subject_id: str
    reply_query_hash: str
    match: GoalDocumentMatchV1
    current_upper_grant_ref: AuthorizedScopeGrantRef
    knowledge_snapshot_hash: str

    def __post_init__(self) -> None:
        if self.current_upper_grant_ref.grant_version == AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION:
            raise ValueError("reply preflight cannot carry an instance Grant")


@dataclass(frozen=True, slots=True)
class GoalDocumentSubjectVerifiedNameV1:
    goal_id: str
    subject_id: str
    display_name: str


@dataclass(frozen=True, slots=True)
class GoalDocumentSubjectFinalAuthorizationV1:
    """Current-request V2 instance Grant plus ephemeral authorized document names."""

    decision: GoalDocumentAuthorizationDecisionV2
    pending_state_hash: str
    current_query_envelope_hash: str
    reply_query_hash: str
    verified_names: tuple[GoalDocumentSubjectVerifiedNameV1, ...]

    def __post_init__(self) -> None:
        pairs = tuple(
            (
                item.goal_id,
                item.subject_binding.subject_id,
                item.subject_binding.binding.matched_name_sha256,
            )
            for item in self.decision.subject_bindings
        )
        names = tuple(
            (
                item.goal_id,
                item.subject_id,
                hashlib.sha256(item.display_name.encode("utf-8")).hexdigest(),
            )
            for item in self.verified_names
        )
        if (
            self.decision.grant.scope_outcome != "full"
            or not names
            or pairs != names
            or self.decision.grant.query_envelope_hash != self.current_query_envelope_hash
        ):
            raise ValueError("final subject names must match the current authorized pairs")


def _require_narrowed_upper_grant(
    original: AuthorizedScopeGrant,
    decorated: AuthorizedScopeGrant,
) -> None:
    """Runtime resource authorization may add metadata or remove scope only."""

    if (
        not isinstance(decorated, AuthorizedScopeGrant)
        or any(
            getattr(original, field) != getattr(decorated, field)
            for field in (
                "grant_id",
                "request_id",
                "trace_id",
                "actor_id",
                "role",
                "workspace",
                "capability_registry_version",
                "data_profile_version",
                "source_binding_version",
                "requested_goal_types",
                "issued_at",
            )
        )
        or decorated.expires_at > original.expires_at
    ):
        raise MultiGoalAuthorizationUnavailable("AUTHORIZATION_SCOPE_CHANGED")
    for field in (
        "authorized_goal_types",
        "authorized_capability_ids",
        "authorized_source_ids",
        "authorized_entity_ids",
        "knowledge_base_ids",
        "document_ids",
        "attachment_refs",
        "row_policy_refs",
        "field_policy_refs",
    ):
        if not set(getattr(decorated, field)).issubset(getattr(original, field)):
            raise MultiGoalAuthorizationUnavailable("AUTHORIZATION_SCOPE_CHANGED")
    rank = {"denied": 0, "partial": 1, "full": 2}
    if rank[decorated.scope_outcome] > rank[original.scope_outcome]:
        raise MultiGoalAuthorizationUnavailable("AUTHORIZATION_SCOPE_CHANGED")


class AuthorizedScopeService:
    """Intersect trusted identity, registries, resolved bindings and user requests."""

    def __init__(
        self,
        registry: AgentRunRegistry,
        *,
        registry_provider: ScopeRegistryProvider | None = None,
        temporary_attachment_scope_resolver: TemporaryAttachmentScopeResolver | None = None,
        attachment_full_text_analysis_enabled: bool = False,
        attachment_targeted_retrieval_enabled: bool = False,
        automatic_record_source_binding_enabled: bool = False,
        registered_record_query_types: frozenset[DbQueryType] = frozenset(),
        record_query_source_bindings: Mapping[DbQueryType, str] | None = None,
        governed_order_range_lookup_enabled: bool = False,
        lf_detail_rule_access=None,
        product_linkage_enabled: bool = False,
        knowledge_record_enabled: bool = False,
        document_catalog_goal_enabled: bool = False,
        document_full_text_goal_enabled: bool = False,
        upper_grant_decorator: Callable[
            [QueryEnvelope, AuthorizedScopeGrant, datetime], AuthorizedScopeGrant
        ]
        | None = None,
        ttl_seconds: int = 300,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("scope grant ttl must be positive")
        self._registry_provider = registry_provider or StaticScopeRegistryProvider(registry)
        self._temporary_attachment_scope_resolver = temporary_attachment_scope_resolver
        self._attachment_full_text_analysis_enabled = attachment_full_text_analysis_enabled
        self._attachment_targeted_retrieval_enabled = attachment_targeted_retrieval_enabled
        self._automatic_record_source_binding_enabled = automatic_record_source_binding_enabled
        self._knowledge_record_enabled = knowledge_record_enabled
        self._governed_order_range_lookup_enabled = governed_order_range_lookup_enabled
        self._document_catalog_goal_enabled = document_catalog_goal_enabled
        self._document_full_text_goal_enabled = document_full_text_goal_enabled
        self._registered_record_query_types = frozenset(registered_record_query_types)
        self._record_query_source_bindings = (
            dict(record_query_source_bindings) if record_query_source_bindings is not None else None
        )
        self._ttl_seconds = ttl_seconds
        self._lf_detail_rule_access = lf_detail_rule_access
        self._product_linkage_enabled = product_linkage_enabled
        self._upper_grant_decorator = upper_grant_decorator

    @property
    def document_full_text_goal_enabled(self) -> bool:
        return self._document_full_text_goal_enabled

    def _registry_for_envelope(self, envelope: QueryEnvelope) -> AgentRunRegistry:
        context = ScopeRegistryContext(
            actor_id=envelope.actor_context.actor_id,
            role=envelope.actor_context.role,
            workspace_preference=envelope.workspace_preference,
            authorization_revision=envelope.actor_context.authorization_revision,
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
            primary_department_id=envelope.actor_context.primary_department_id,
        )
        if isinstance(self._registry_provider, SourceBindingVersionedScopeRegistryProvider):
            return self._registry_provider.snapshot_for_source_binding_version(
                envelope.runtime_snapshot.source_binding_version, context
            )
        return self._registry_provider.snapshot(context)

    def authorize(
        self,
        *,
        envelope: QueryEnvelope,
        goal_types: tuple[str, ...],
        resolved: ResolvedUnderstanding | ResolvedGoalV1 | _ScopeBindings,
        grant_id: str,
        issued_at: datetime,
        data_profile_version: str | None = None,
        source_binding_version: str | None = None,
        lf_subject_ref: str | None = None,
        record_query_type: DbQueryType = "unknown",
        _registry_snapshot: AgentRunRegistry | None = None,
    ) -> AuthorizedScopeGrant:
        if lf_subject_ref is not None:
            from app.application.data_services.lf_runtime_closure import (
                lf_runtime_versions_for_source,
            )

            source_id = lf_authorization_source(lf_subject_ref)
            assert source_id is not None
            versions = lf_runtime_versions_for_source(source_id)
            if data_profile_version is not None or source_binding_version is not None:
                raise ValueError("LF subject binding cannot override explicit versions")
            data_profile_version, source_binding_version = versions
        requested_goals = tuple(sorted(set(goal_types)))
        if not requested_goals:
            raise ValueError("authorization requires at least one requested goal")

        registry = _registry_snapshot or self._registry_for_envelope(envelope)
        role_policy = registry.role_policy(envelope.actor_context.role)
        resource_scope = self._knowledge_resource_scope(
            envelope.requested_resources,
            registry=registry,
        )
        authorized_goals: set[str] = set()
        authorized_capabilities: set[str] = set()
        authorized_sources: set[str] = set()
        authorized_entities: set[str] = set()
        entity_limited = False
        uses_policy_refs = False
        from app.domain.db.lf_order_detail import (
            DETAIL_GOAL_RULES,
            DETAIL_SOURCES,
            DETAIL_ROW_POLICY,
            detail_field_policy,
        )

        detail_fields = set()
        structured_file_lookup_authorized = False
        temporary_attachment_scope = None
        requested_resource_scope = bool(
            envelope.requested_resources.knowledge_base_ids
            or envelope.requested_resources.document_ids
            or envelope.requested_resources.attachment_refs
        )
        automatic_file_scope = (
            self._automatic_record_source_binding_enabled
            and requested_goals == ("business.order.lookup",)
            and envelope.requested_resources.selection_mode in {"auto", "all_authorized"}
            and record_query_type != "unknown"
            and record_query_type not in self._registered_record_query_types
            and bool(resource_scope.knowledge_base_ids)
        )
        knowledge_goal_requested = "knowledge.question_answer" in requested_goals

        for goal_type in requested_goals:
            # Office requires a pinned publication and owned input materialization.
            # The ordinary semantic authorizer cannot issue that authority.
            if goal_type == OFFICE_GOAL_TYPE:
                continue
            required_capabilities = GOAL_CAPABILITY_REQUIREMENTS.get(goal_type)
            if required_capabilities is None or role_policy is None:
                continue
            if not required_capabilities.issubset(role_policy.capabilities):
                continue

            goal_sources: set[str] = set()
            goal_entities: set[str] = set()
            if goal_type in {
                TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                TEMPORARY_ATTACHMENT_TARGETED_GOAL,
            }:
                expected_capability = (
                    TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID
                    if goal_type == TEMPORARY_ATTACHMENT_TARGETED_GOAL
                    else TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID
                )
                enabled = (
                    self._attachment_targeted_retrieval_enabled
                    if goal_type == TEMPORARY_ATTACHMENT_TARGETED_GOAL
                    else self._attachment_full_text_analysis_enabled
                )
                if (
                    required_capabilities != frozenset({expected_capability})
                    or not enabled
                    or self._temporary_attachment_scope_resolver is None
                    or requested_goals != (goal_type,)
                    or envelope.requested_resources.knowledge_base_ids
                    or envelope.requested_resources.document_ids
                ):
                    continue
                try:
                    resolved_attachment_scope = self._temporary_attachment_scope_resolver.resolve(
                        actor_id=envelope.actor_context.actor_id,
                        session_id=envelope.conversation_context.conversation_session_id,
                        attachment_refs=envelope.requested_resources.attachment_refs,
                    )
                except TemporaryAttachmentScopeResolutionError:
                    # Ownership, absence, and malformed manifests intentionally
                    # collapse to the ordinary authorization-denial shape.
                    continue
                requested_attachment_refs = tuple(
                    sorted(envelope.requested_resources.attachment_refs)
                )
                resolved_attachment_refs = tuple(
                    binding.attachment_ref
                    for binding in resolved_attachment_scope.manifest_bindings
                )
                if resolved_attachment_refs != requested_attachment_refs:
                    continue
                temporary_attachment_scope = resolved_attachment_scope
                goal_sources.add(TEMPORARY_ATTACHMENT_SOURCE_ID)
            elif goal_type == "web.search":
                public_web_sources = registry.enabled_sources("public_web")
                if (
                    requested_goals != ("web.search",)
                    or envelope.requested_resources != RequestedResources()
                    or has_historical_analysis_ref(envelope)
                    or len(public_web_sources) != 1
                    or "web_search" not in public_web_sources[0].capability_ids()
                ):
                    continue
                goal_sources.add(public_web_sources[0].source_id)
            elif goal_type == "knowledge.question_answer":
                if not resource_scope.goal_available:
                    continue
                goal_sources.update(resource_scope.source_ids)
            elif (
                goal_type == "business.order.lookup"
                and (requested_resource_scope or automatic_file_scope)
                and not (
                    self._knowledge_record_enabled
                    and requested_goals == KNOWLEDGE_RECORD_GOAL_TYPES
                )
                and resource_scope.goal_available
                and "knowledge_search" in role_policy.capabilities
            ):
                # Bind once, before execution. Publication readiness is checked
                # by the existing eligible-resource/snapshot gate; failure there
                # cannot fall back to a different source or broaden this grant.
                goal_sources.update(resource_scope.source_ids)
                authorized_capabilities.add("knowledge_search")
                structured_file_lookup_authorized = True
            elif (
                goal_type == "business.order.lookup"
                and self._record_query_source_bindings is not None
            ):
                source_id = self._record_query_source_bindings.get(record_query_type)
                source = registry.enabled_source(source_id) if source_id else None
                if source is None or "governed_database_lookup" not in source.capability_ids():
                    continue
                # The SQL catalog owns row/field filtering on this path. Do not
                # attach unrelated analytical dataset policy references.
                goal_sources.add(source.source_id)
                if (
                    self._governed_order_range_lookup_enabled
                    and record_query_type == "order_by_brand"
                ):
                    from app.domain.db.order_range_query import ORDER_RANGE_CAPABILITY

                    authorized_capabilities.add(ORDER_RANGE_CAPABILITY)
            elif goal_type in DETAIL_GOAL_RULES:
                if (
                    not self._lf_detail_rule_access
                    or requested_resource_scope
                    or not set(requested_goals).issubset(
                        set(DETAIL_GOAL_RULES)
                        | (
                            {"knowledge.question_answer"}
                            if self._product_linkage_enabled
                            else set()
                        )
                    )
                ):
                    continue
                rule_id = DETAIL_GOAL_RULES[goal_type]
                try:
                    receipt = self._lf_detail_rule_access(envelope, rule_id, stage="detail_routing")
                except PermissionError:
                    continue
                if receipt.source_id != DETAIL_SOURCES[rule_id]:
                    continue
                goal_sources.add(receipt.source_id)
                authorized_capabilities.add(rule_id)
                detail_fields.add(detail_field_policy(rule_id))
                if goal_type == "business.customer_orders":
                    goal_entities.update(entity.entity_id for entity in resolved.entity_refs)
            elif goal_type in _BUSINESS_DATA_GOALS:
                business_scope = self._business_scope(
                    resolved,
                    role_policy,
                    registry=registry,
                )
                if not business_scope.goal_available:
                    continue
                goal_sources.update(business_scope.source_ids)
                goal_entities.update(business_scope.entity_ids)
                entity_limited = entity_limited or business_scope.limited
                uses_policy_refs = True

            authorized_goals.add(goal_type)
            authorized_capabilities.update(required_capabilities)
            if goal_type == "knowledge.question_answer" and self._document_catalog_goal_enabled:
                authorized_capabilities.add("knowledge_catalog")
            if goal_type == "knowledge.question_answer" and self._document_full_text_goal_enabled:
                authorized_capabilities.add("knowledge_document_full_text")
            authorized_sources.update(goal_sources)
            authorized_entities.update(goal_entities)

        limitations: set[str] = set()
        if authorized_goals != set(requested_goals):
            limitations.add("AUTHORIZED_GOALS_LIMITED")
        if (
            (knowledge_goal_requested or structured_file_lookup_authorized)
            and resource_scope.limited
        ) or entity_limited:
            limitations.add("REQUESTED_RESOURCES_LIMITED")

        if not authorized_goals:
            outcome = "denied"
            authorized_capabilities.clear()
            authorized_sources.clear()
            authorized_entities.clear()
            knowledge_base_ids: tuple[str, ...] = ()
            document_ids: tuple[str, ...] = ()
            attachment_refs: tuple[str, ...] = ()
            row_policy_refs: tuple[str, ...] = ()
            field_policy_refs: tuple[str, ...] = ()
            limitation_codes: tuple[str, ...] = ()
            denied_reason_codes = ("SCOPE_NOT_AVAILABLE",)
        else:
            outcome = "partial" if limitations else "full"
            knowledge_goal_authorized = "knowledge.question_answer" in authorized_goals
            knowledge_base_ids = (
                resource_scope.knowledge_base_ids if knowledge_goal_authorized else ()
            )
            document_ids = resource_scope.document_ids if knowledge_goal_authorized else ()
            attachment_refs = resource_scope.attachment_refs if knowledge_goal_authorized else ()
            if structured_file_lookup_authorized:
                knowledge_base_ids = resource_scope.knowledge_base_ids
                document_ids = resource_scope.document_ids
                attachment_refs = resource_scope.attachment_refs
            if {
                TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                TEMPORARY_ATTACHMENT_TARGETED_GOAL,
            } & authorized_goals:
                if temporary_attachment_scope is None:
                    raise ValueError("authorized temporary attachment scope is unavailable")
                attachment_refs = tuple(
                    binding.attachment_ref
                    for binding in temporary_attachment_scope.manifest_bindings
                )
            row_policy_refs = (
                tuple(sorted(role_policy.row_policy_refs))
                if uses_policy_refs and role_policy is not None
                else ()
            )
            field_policy_refs = (
                tuple(sorted(role_policy.field_policy_refs))
                if uses_policy_refs and role_policy is not None
                else ()
            )
            if detail_fields:
                row_policy_refs, field_policy_refs = (
                    (DETAIL_ROW_POLICY,),
                    tuple(sorted(detail_fields)),
                )
            limitation_codes = tuple(sorted(limitations))
            denied_reason_codes = ()

        runtime = envelope.runtime_snapshot
        return AuthorizedScopeGrant(
            grant_id=grant_id,
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            actor_id=envelope.actor_context.actor_id,
            role=envelope.actor_context.role,
            workspace=_workspace(requested_goals),
            capability_registry_version=runtime.capability_registry_version,
            data_profile_version=data_profile_version or runtime.data_profile_version,
            source_binding_version=source_binding_version or runtime.source_binding_version,
            requested_goal_types=requested_goals,
            authorized_goal_types=tuple(sorted(authorized_goals)),
            authorized_capability_ids=tuple(sorted(authorized_capabilities)),
            authorized_source_ids=tuple(sorted(authorized_sources)),
            authorized_entity_ids=tuple(sorted(authorized_entities)),
            knowledge_base_ids=knowledge_base_ids,
            document_ids=document_ids,
            attachment_refs=attachment_refs,
            row_policy_refs=row_policy_refs,
            field_policy_refs=field_policy_refs,
            scope_outcome=outcome,
            limitation_codes=limitation_codes,
            denied_reason_codes=denied_reason_codes,
            issued_at=issued_at,
            expires_at=issued_at + timedelta(seconds=self._ttl_seconds),
        )

    def authorize_office(
        self,
        *,
        envelope: QueryEnvelope,
        invocation: OfficeSkillInvocationV1,
        require_authorized_inputs: Callable[[QueryEnvelope, OfficeSkillInvocationV1], None],
        grant_id: str,
        issued_at: datetime,
        enabled: bool = False,
    ) -> AuthorizedScopeGrant:
        """Issue only the server-materialized sources of an explicit Office selection.

        The required callback rechecks the current managed publication/grants and
        materialized inputs (including verified AnalysisOutput identity). Merely
        placing source ownership claims in a DTO never authorizes those sources.
        The caller must apply the ordinary ResourceAuthorizationRuntimeService
        enforce decoration before entering Execution.
        """
        from app.application.orchestration.office_skill_primary import OfficeSkillError
        from app.domain.query_routing.scope_registry_provider import (
            capability_registry_version,
            source_binding_version,
        )

        if not enabled:
            raise OfficeSkillError("OFFICE_SKILL_DISABLED")
        from app.domain.skill_runtime.workbook_preparation import OfficeWorkbookPreparationV1

        invocation_type = (
            OfficeWorkbookPreparationV1
            if isinstance(invocation, OfficeWorkbookPreparationV1)
            else OfficeSkillInvocationV1
        )
        invocation = invocation_type.model_validate(invocation.model_dump())
        requested = envelope.requested_resources
        if requested.knowledge_base_ids or requested.document_ids:
            raise OfficeSkillError("OFFICE_DIRECT_DATA_SCOPE_UNSUPPORTED")
        registry = self._registry_for_envelope(envelope)
        runtime = envelope.runtime_snapshot
        version = (
            self._registry_provider.source_binding_version(registry)
            if isinstance(self._registry_provider, SourceBindingVersionedScopeRegistryProvider)
            else source_binding_version(registry)
        )
        if (
            capability_registry_version(registry) != runtime.capability_registry_version
            or version != runtime.source_binding_version
        ):
            raise OfficeSkillError("OFFICE_REGISTRY_SNAPSHOT_MISMATCH")
        policy = registry.role_policy(envelope.actor_context.role)
        if policy is None or OFFICE_CAPABILITY_ID not in policy.capabilities:
            raise OfficeSkillError("OFFICE_CAPABILITY_UNREGISTERED")
        if any(
            source.actor_id != envelope.actor_context.actor_id
            or source.session_id != envelope.conversation_context.conversation_session_id
            for source in invocation.sources
        ):
            raise OfficeSkillError("OFFICE_SOURCE_OWNER_MISMATCH")
        attachments = tuple(
            sorted(source.attachment_ref for source in invocation.sources if source.attachment_ref)
        )
        if attachments != tuple(sorted(set(requested.attachment_refs))):
            raise OfficeSkillError("OFFICE_ATTACHMENT_SCOPE_MISMATCH")
        if attachments:
            if self._temporary_attachment_scope_resolver is None:
                raise OfficeSkillError("OFFICE_ATTACHMENT_SCOPE_UNAVAILABLE")
            scope = self._temporary_attachment_scope_resolver.resolve(
                actor_id=envelope.actor_context.actor_id,
                session_id=envelope.conversation_context.conversation_session_id,
                attachment_refs=attachments,
            )
            by_ref = {item.attachment_ref: item for item in scope.manifest_bindings}
            if set(by_ref) != set(attachments) or any(
                (
                    invocation.workbook_plan is None
                    and by_ref[source.attachment_ref].content_hash != source.text_sha256
                )
                or by_ref[source.attachment_ref].source_truncated
                for source in invocation.sources
                if source.attachment_ref
            ):
                raise OfficeSkillError("OFFICE_ATTACHMENT_VERSION_MISMATCH")
        if invocation.workbook_plan is not None:
            import json
            from app.domain.skill_runtime.workbook import (
                OfficeWorkbookInputBindingV1,
                WorkbookProjectionV1,
            )

            # A selected table JSON is not the full attachment manifest. Retain
            # manifest ownership above and bind the projection to its original;
            # the mandatory callback below rereads authorized original bytes.
            plan_inputs = {item.source_id: item for item in invocation.workbook_plan.inputs}
            bound_inputs = {item.source_id: item for item in invocation.workbook_binding.inputs}
            if (
                set(plan_inputs) != set(attachments)
                or set(bound_inputs) != set(attachments)
                or len(bound_inputs) != len(invocation.workbook_binding.inputs)
            ):
                raise OfficeSkillError("OFFICE_ATTACHMENT_SCOPE_MISMATCH")
            for source in invocation.sources:
                if source.attachment_ref is None:
                    continue
                try:
                    selection = plan_inputs[source.source_id]
                    projection_data = json.loads(source.text)
                    if (
                        source.source_id != source.attachment_ref
                        or set(projection_data) != {"selection_sha256", "table"}
                        or projection_data["selection_sha256"] != selection.selection_sha256
                    ):
                        raise ValueError("projection_binding_changed")
                    projection = WorkbookProjectionV1(
                        source_id=source.source_id,
                        source_ref=source.attachment_ref,
                        source_version=source.source_version,
                        content_sha256=source.content_sha256,
                        selection_sha256=selection.selection_sha256,
                        table=projection_data["table"],
                    )
                    expected = OfficeWorkbookInputBindingV1(
                        **projection.model_dump(exclude={"table"}),
                        projection_sha256=projection.projection_sha256,
                    )
                    if expected != bound_inputs[source.source_id]:
                        raise ValueError("projection_binding_changed")
                except (ValueError, TypeError, KeyError) as exc:
                    raise OfficeSkillError("OFFICE_ATTACHMENT_VERSION_MISMATCH") from exc
        # Required even for text-only input: active session, exact publication,
        # current assignment and source content are independent authorization gates.
        require_authorized_inputs(envelope, invocation)
        return AuthorizedScopeGrant(
            grant_id=grant_id,
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            actor_id=envelope.actor_context.actor_id,
            role=envelope.actor_context.role,
            workspace="conversation",
            capability_registry_version=runtime.capability_registry_version,
            data_profile_version=runtime.data_profile_version,
            source_binding_version=runtime.source_binding_version,
            requested_goal_types=(OFFICE_GOAL_TYPE,),
            authorized_goal_types=(OFFICE_GOAL_TYPE,),
            authorized_capability_ids=(OFFICE_CAPABILITY_ID,),
            authorized_source_ids=tuple(sorted(source.source_id for source in invocation.sources)),
            attachment_refs=attachments,
            scope_outcome="full",
            issued_at=issued_at,
            expires_at=issued_at + timedelta(seconds=self._ttl_seconds),
        )

    def authorize_goal_instances(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
    ) -> AuthorizedScopeGrantV3:
        """Preserve the existing fail-closed instance issuer."""

        return self._authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
        ).grant

    def authorize_goal_document_instances(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        confirmed_context: GoalSlotRoutingContextV2 | None = None,
    ) -> GoalDocumentAuthorizationDecisionV1:
        """Opt-in exact document binding using this request's authorized Release."""

        return self._authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            confirmed_context=confirmed_context,
        )

    def authorize_goal_document_subjects_v2(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
    ) -> GoalDocumentAuthorizationDecisionV2:
        """Opt-in initial-request authorization; no V4 continuation or execution."""

        result = self._authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            document_subjects_mode=True,
        )
        if isinstance(result, GoalDocumentAuthorizationDecisionV2):
            return result
        if (
            isinstance(result, GoalDocumentAuthorizationDecisionV1)
            and result.grant.scope_outcome == "denied"
        ):
            return GoalDocumentAuthorizationDecisionV2(grant=result.grant)
        raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")

    def authorize_goal_document_subject_clarification_v1(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
    ) -> GoalDocumentAuthorizationDecisionV2:
        """Initial V5 proof path; a missing subject raises, never issues an instance Grant."""

        candidate_ids = {item.candidate_id for item in resolved.candidate.goal_candidates}
        if (
            set(requirement_ids) != candidate_ids
            or len(set(requirement_ids.values())) != len(candidate_ids)
            or sum(
                len(item.subject_mentions)
                for item in resolved.candidate.goal_candidates
                if item.goal_type == "knowledge.question_answer"
            )
            > 128
            or not needs_goal_document_subject_binding(
                resolved, full_text_enabled=self._document_full_text_goal_enabled
            )
            or any(
                item.goal_type == "knowledge.question_answer" and not item.subject_mentions
                for item in resolved.candidate.goal_candidates
            )
        ):
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
        result = self._authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            document_subjects_mode=True,
            document_subject_proof_requirement_ids=requirement_ids,
        )
        if isinstance(result, GoalDocumentAuthorizationDecisionV2):
            return result
        if (
            isinstance(result, GoalDocumentAuthorizationDecisionV1)
            and result.grant.scope_outcome == "denied"
        ):
            return GoalDocumentAuthorizationDecisionV2(grant=result.grant)
        raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")

    def authorize_goal_document_clarification_v2(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
    ) -> GoalDocumentAuthorizationDecisionV1:
        """Opt in to an initial v4-compatible non-executable gap proof."""

        result = self._authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            document_proof_requirement_ids=requirement_ids,
        )
        if isinstance(result, GoalDocumentAuthorizationDecisionV1):
            return result
        raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")

    def revalidate_goal_document_subject_state_v5(
        self,
        *,
        state: PendingRouteStateV5,
        envelope: QueryEnvelope,
        packet: ContextPacket | OriginalContextPacketProjectionV1,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        reply_target_subject_id: str | None = None,
        reply_text: str | None = None,
    ) -> GoalDocumentSubjectRevalidationV1 | GoalDocumentSubjectReplyPreflightV1:
        """Recheck V5 source ceiling and every confirmed pair; no reply or Grant."""

        if (
            type(state) is not PendingRouteStateV5
            or issued_at.tzinfo is None
            or issued_at.utcoffset() is None
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_CONTEXT_CHANGED")
        state = PendingRouteStateV5.model_validate(state.model_dump(mode="json"))
        if (reply_target_subject_id is None) != (reply_text is None):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_TARGET_CHANGED")
        if (
            reply_target_subject_id is not None
            and reply_target_subject_id != state.clarification_target_subject_id
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_TARGET_CHANGED")
        if (
            state.status != "open"
            or issued_at < state.created_at
            or state.is_expired(issued_at)
            or state.original_request_id != envelope.request_context.request_id
            or state.original_trace_id != envelope.request_context.trace_id
            or state.query_envelope_hash != canonical_sha256(envelope)
            or state.actor_id != envelope.actor_context.actor_id
            or state.conversation_session_id
            != envelope.conversation_context.conversation_session_id
            or state.auth_session_id != envelope.actor_context.auth_session_id
            or state.identity_version != envelope.actor_context.identity_version
            or state.actor_role != envelope.actor_context.role
            or state.authorization_revision != envelope.actor_context.authorization_revision
            or state.release_id != envelope.runtime_snapshot.release_id
            or state.configuration_version != envelope.runtime_snapshot.configuration_version
            or state.goal_registry_version != goal_registry.registry_version
            or state.capability_registry_version
            != envelope.runtime_snapshot.capability_registry_version
            or state.standard_business_model_version
            != envelope.runtime_snapshot.standard_business_model_version
            or state.source_binding_version != envelope.runtime_snapshot.source_binding_version
            or state.data_profile_version != envelope.runtime_snapshot.data_profile_version
            or state.scope_intent.requested_resource_refs != envelope.requested_resources
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_CONTEXT_CHANGED")
        candidates = resolved.candidate.goal_candidates
        if (
            set(goal_ids) != {item.candidate_id for item in candidates}
            or set(requirement_ids) != set(goal_ids)
            or tuple(
                (
                    item.candidate_id,
                    item.ordinal,
                    item.goal_type,
                    item.requirement_span.text_sha256,
                    goal_ids[item.candidate_id],
                    requirement_ids[item.candidate_id],
                    tuple(sorted(goal_ids.get(dep, "") for dep in item.depends_on_candidate_ids)),
                )
                for item in candidates
            )
            != tuple(
                (
                    item.candidate_id,
                    item.ordinal,
                    item.goal_type,
                    item.requirement_text_sha256,
                    item.goal_id,
                    item.requirement_id,
                    item.depends_on_goal_ids,
                )
                for item in state.goal_states
            )
            or tuple(
                (goal_ids[goal.candidate_id], subject.subject_id, ordinal)
                for goal in candidates
                if goal.goal_type == "knowledge.question_answer"
                for ordinal, subject in enumerate(goal.subject_mentions, start=1)
            )
            != tuple(
                (item.goal_id, item.subject_id, item.subject_ordinal)
                for item in state.document_subject_states
            )
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_GOALS_CHANGED")
        result = self._authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            document_subjects_mode=True,
            document_subject_revalidation_state=state,
            reply_target_subject_id=reply_target_subject_id,
            reply_text=reply_text,
        )
        if (
            isinstance(result, GoalDocumentSubjectRevalidationV1)
            and reply_target_subject_id is None
            or isinstance(result, GoalDocumentSubjectReplyPreflightV1)
            and reply_target_subject_id is not None
        ):
            return result
        raise MultiGoalAuthorizationUnavailable("SCOPE_NOT_AVAILABLE")

    def authorize_goal_document_subject_continuation_v1(
        self,
        *,
        state: PendingRouteStateV5,
        current_envelope: QueryEnvelope,
        original_envelope: QueryEnvelope,
        original_packet: OriginalContextPacketProjectionV1,
        original_resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        finalize: bool = False,
    ) -> GoalDocumentSubjectReplyPreflightV1 | GoalDocumentSubjectFinalAuthorizationV1:
        """Recheck old V5 source, then bind one reply to a fresh current upper scope."""

        self.revalidate_goal_document_subject_state_v5(
            state=state,
            envelope=original_envelope,
            packet=original_packet,
            resolved=original_resolved,
            goal_ids=goal_ids,
            requirement_ids=requirement_ids,
            goal_registry=goal_registry,
            grant_id=f"grant-source:{canonical_sha256(grant_id)[:32]}",
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
        )
        result = self._authorize_goal_instances(
            envelope=current_envelope,
            semantic_envelope=original_envelope,
            packet=original_packet,
            resolved=original_resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            document_subjects_mode=True,
            document_subject_revalidation_state=state,
            reply_target_subject_id=state.clarification_target_subject_id,
            reply_text=current_envelope.query_input.raw_query,
            continuation_grant_allowed=True,
            finalize_document_subjects_v5=finalize,
        )
        if (
            finalize
            and isinstance(result, GoalDocumentSubjectFinalAuthorizationV1)
            and result.decision.grant.request_id == current_envelope.request_context.request_id
        ):
            return result
        if (
            isinstance(result, GoalDocumentSubjectReplyPreflightV1)
            and not finalize
            and result.current_request_id == current_envelope.request_context.request_id
        ):
            return result
        raise MultiGoalAuthorizationUnavailable("SCOPE_NOT_AVAILABLE")

    def revalidate_goal_document_state_v4(
        self,
        *,
        state: PendingRouteStateV4,
        envelope: QueryEnvelope,
        packet: ContextPacket | OriginalContextPacketProjectionV1,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        reply_target_candidate_id: str | None = None,
        reply_text: str | None = None,
    ) -> (
        GoalDocumentRevalidationV1
        | GoalDocumentReplyPreflightV1
        | GoalDocumentAuthorizationDecisionV1
    ):
        """Recheck trusted original context; optionally match one pinned reply."""

        if (
            type(state) is not PendingRouteStateV4
            or issued_at.tzinfo is None
            or issued_at.utcoffset() is None
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_CONTEXT_CHANGED")
        state = PendingRouteStateV4.model_validate(state.model_dump(mode="json"))
        if (
            state.status != "open"
            or issued_at < state.created_at
            or state.is_expired(issued_at)
            or state.original_request_id != envelope.request_context.request_id
            or state.original_trace_id != envelope.request_context.trace_id
            or state.query_envelope_hash != canonical_sha256(envelope)
            or state.actor_id != envelope.actor_context.actor_id
            or state.conversation_session_id
            != envelope.conversation_context.conversation_session_id
            or state.auth_session_id != envelope.actor_context.auth_session_id
            or state.identity_version != envelope.actor_context.identity_version
            or state.actor_role != envelope.actor_context.role
            or state.authorization_revision != envelope.actor_context.authorization_revision
            or state.release_id != envelope.runtime_snapshot.release_id
            or state.configuration_version != envelope.runtime_snapshot.configuration_version
            or state.goal_registry_version != goal_registry.registry_version
            or state.capability_registry_version
            != envelope.runtime_snapshot.capability_registry_version
            or state.standard_business_model_version
            != envelope.runtime_snapshot.standard_business_model_version
            or state.source_binding_version != envelope.runtime_snapshot.source_binding_version
            or state.data_profile_version != envelope.runtime_snapshot.data_profile_version
            or state.scope_intent.requested_resource_refs != envelope.requested_resources
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_CONTEXT_CHANGED")
        candidates = resolved.candidate.goal_candidates
        candidate_ids = {item.candidate_id for item in candidates}
        if (
            set(goal_ids) != candidate_ids
            or set(requirement_ids) != candidate_ids
            or len(candidates) != len(state.goal_states)
            or any(
                item.candidate_id != goal.candidate_id
                or item.ordinal != goal.ordinal
                or item.goal_type != goal.goal_type
                or item.requirement_span.text_sha256 != goal.requirement_text_sha256
                or goal_ids.get(item.candidate_id) != goal.goal_id
                or requirement_ids.get(item.candidate_id) != goal.requirement_id
                or tuple(sorted(goal_ids.get(dep, "") for dep in item.depends_on_candidate_ids))
                != goal.depends_on_goal_ids
                for item, goal in zip(candidates, state.goal_states)
            )
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_GOALS_CHANGED")
        result = self._authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            document_revalidation_state=state,
            reply_target_candidate_id=reply_target_candidate_id,
            reply_text=reply_text,
        )
        if isinstance(result, GoalDocumentRevalidationV1) and reply_target_candidate_id is None:
            return result
        if reply_target_candidate_id is not None and (
            isinstance(result, GoalDocumentReplyPreflightV1)
            or isinstance(result, GoalDocumentAuthorizationDecisionV1)
            and result.grant.scope_outcome == "full"
            and result.reply_match is not None
        ):
            return result
        raise MultiGoalAuthorizationUnavailable("SCOPE_NOT_AVAILABLE")

    def preflight_goal_document_reply(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        target_candidate_id: str,
        reply_text: str,
    ) -> GoalDocumentReplyPreflightV1:
        """Run the existing full ACL path before matching one reply target."""

        result = self._authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            reply_target_candidate_id=target_candidate_id,
            reply_text=reply_text,
        )
        if isinstance(result, GoalDocumentReplyPreflightV1):
            return result
        raise MultiGoalAuthorizationUnavailable("SCOPE_NOT_AVAILABLE")

    def preflight_goal_document_reply_v4(
        self,
        *,
        state: PendingRouteStateV4,
        envelope: QueryEnvelope,
        packet: ContextPacket | OriginalContextPacketProjectionV1,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        target_candidate_id: str,
        reply_text: str,
    ) -> GoalDocumentReplyPreflightV1:
        """Match one V4 reply after the same fresh ACL/Release/confirmed-digest read.

        The returned old-request ceiling is non-executable for the follow-up
        request. In particular, this method does not sign a current-request
        instance Grant or advance pending state.
        """

        result = self.revalidate_goal_document_state_v4(
            state=state,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            requirement_ids=requirement_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            reply_target_candidate_id=target_candidate_id,
            reply_text=reply_text,
        )
        if isinstance(result, GoalDocumentReplyPreflightV1):
            return result
        raise MultiGoalAuthorizationUnavailable("SCOPE_NOT_AVAILABLE")

    def authorize_goal_document_continuation_v1(
        self,
        *,
        state: PendingRouteStateV4,
        current_envelope: QueryEnvelope,
        original_envelope: QueryEnvelope,
        original_packet: OriginalContextPacketProjectionV1,
        original_resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        target_candidate_id: str,
    ) -> GoalDocumentReplyPreflightV1 | GoalDocumentAuthorizationDecisionV1:
        """Recheck old semantics, then authorize only the current request identity.

        The second ACL/Release read is authoritative. This method never
        mutates pending state or creates a RoutePlan; a returned Grant needs a
        separately validated continuation lineage before Execution.
        """

        self.revalidate_goal_document_state_v4(
            state=state,
            envelope=original_envelope,
            packet=original_packet,
            resolved=original_resolved,
            goal_ids=goal_ids,
            requirement_ids=requirement_ids,
            goal_registry=goal_registry,
            grant_id=f"grant-source:{canonical_sha256(grant_id)[:32]}",
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
        )
        result = self._authorize_goal_instances(
            envelope=current_envelope,
            semantic_envelope=original_envelope,
            packet=original_packet,
            resolved=original_resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=issued_at,
            snapshot_service=snapshot_service,
            document_available=document_available,
            reply_target_candidate_id=target_candidate_id,
            reply_text=current_envelope.query_input.raw_query,
            document_revalidation_state=state,
            continuation_grant_allowed=True,
        )
        if isinstance(result, GoalDocumentReplyPreflightV1):
            return result
        if (
            isinstance(result, GoalDocumentAuthorizationDecisionV1)
            and result.grant.scope_outcome == "full"
            and result.reply_match is not None
            and result.grant.request_id == current_envelope.request_context.request_id
            and result.grant.query_envelope_hash == canonical_sha256(current_envelope)
        ):
            return result
        raise MultiGoalAuthorizationUnavailable("SCOPE_NOT_AVAILABLE")

    def _authorize_goal_instances(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket | OriginalContextPacketProjectionV1,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        grant_id: str,
        issued_at: datetime,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None = None,
        document_available: Callable[[str, str], bool] | None = None,
        reply_target_candidate_id: str | None = None,
        reply_text: str | None = None,
        document_proof_requirement_ids: Mapping[str, str] | None = None,
        document_revalidation_state: PendingRouteStateV4 | None = None,
        semantic_envelope: QueryEnvelope | None = None,
        continuation_grant_allowed: bool = False,
        confirmed_context: GoalSlotRoutingContextV2 | None = None,
        document_subjects_mode: bool = False,
        document_subject_proof_requirement_ids: Mapping[str, str] | None = None,
        document_subject_revalidation_state: PendingRouteStateV5 | None = None,
        reply_target_subject_id: str | None = None,
        finalize_document_subjects_v5: bool = False,
    ) -> (
        GoalDocumentAuthorizationDecisionV1
        | GoalDocumentAuthorizationDecisionV2
        | GoalDocumentReplyPreflightV1
        | GoalDocumentRevalidationV1
        | GoalDocumentSubjectRevalidationV1
        | GoalDocumentSubjectReplyPreflightV1
        | GoalDocumentSubjectFinalAuthorizationV1
    ):
        """Use one registry snapshot for the request ceiling and every Goal.

        This is an explicit internal seam. V3 cannot be bound to an old
        RoutePlan/ExecutionPlan until those instance-aware validators exist.
        """

        resolved = ResolvedGoalsV1.model_validate(resolved.model_dump(mode="json"))
        semantic_source = semantic_envelope or envelope
        if (
            packet.envelope.request_id != semantic_source.request_context.request_id
            or packet.envelope.raw_query != semantic_source.query_input.raw_query
            or packet.envelope.release_id != semantic_source.runtime_snapshot.release_id
            or semantic_envelope is not None
            and (
                not continuation_grant_allowed
                or document_revalidation_state is None
                and document_subject_revalidation_state is None
                or (
                    document_revalidation_state or document_subject_revalidation_state
                ).query_envelope_hash
                != canonical_sha256(semantic_envelope)
                or envelope.request_context.request_id
                == semantic_envelope.request_context.request_id
                or envelope.actor_context != semantic_envelope.actor_context
                or envelope.conversation_context.conversation_session_id
                != semantic_envelope.conversation_context.conversation_session_id
                or envelope.requested_resources != semantic_envelope.requested_resources
                or envelope.runtime_snapshot != semantic_envelope.runtime_snapshot
            )
        ):
            raise MultiGoalAuthorizationUnavailable("REQUEST_CONTEXT_MISMATCH")
        try:
            validate_requirement_spans(resolved.candidate, packet.effective_query)
        except MultiGoalUnderstandingError as exc:
            raise MultiGoalAuthorizationUnavailable(str(exc)) from exc
        goals = resolved.candidate.goal_candidates
        candidate_ids = {item.candidate_id for item in goals}
        if not goals or set(goal_ids) != candidate_ids or len(set(goal_ids.values())) != len(goals):
            raise ValueError("goal id mapping must cover each registered instance exactly once")
        needs_document_binding = document_subjects_mode or needs_goal_document_binding(
            envelope,
            resolved,
            require_selected_document_proof=document_proof_requirement_ids is not None,
            full_text_enabled=self._document_full_text_goal_enabled,
        )
        if document_subjects_mode and (
            confirmed_context is not None
            or document_revalidation_state is not None
            or reply_target_candidate_id is not None
            or document_proof_requirement_ids is not None
            or (semantic_envelope is not None or continuation_grant_allowed)
            and not (
                semantic_envelope is not None
                and continuation_grant_allowed
                and document_subject_revalidation_state is not None
                and reply_target_subject_id is not None
            )
        ):
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
        if document_subject_proof_requirement_ids is not None and (
            not document_subjects_mode
            or set(document_subject_proof_requirement_ids) != candidate_ids
        ):
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
        if document_subject_revalidation_state is not None and (
            not document_subjects_mode or document_subject_proof_requirement_ids is not None
        ):
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
        if reply_target_subject_id is not None and (
            document_subject_revalidation_state is None or reply_text is None
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_TARGET_CHANGED")
        if finalize_document_subjects_v5 and (
            document_subject_revalidation_state is None
            or reply_target_subject_id is None
            or semantic_envelope is None
            or not continuation_grant_allowed
        ):
            raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_FINAL_UNAVAILABLE")
        if confirmed_context is not None:
            original = confirmed_context.original.query_envelope
            if (
                not needs_document_binding
                or document_revalidation_state is not None
                or semantic_envelope is not None
                or reply_target_candidate_id is not None
                or document_proof_requirement_ids is not None
                or original.actor_context != envelope.actor_context
                or original.runtime_snapshot != envelope.runtime_snapshot
                or original.requested_resources != envelope.requested_resources
                or original.conversation_context.conversation_session_id
                != envelope.conversation_context.conversation_session_id
                or confirmed_context.original.goal_ids != dict(goal_ids)
            ):
                raise MultiGoalAuthorizationUnavailable("CONTINUATION_SCOPE_CHANGED")
        if (
            reply_target_candidate_id is not None
            and reply_target_subject_id is not None
            or (reply_target_candidate_id is not None or reply_target_subject_id is not None)
            != (reply_text is not None)
        ):
            raise ValueError("reply target and text must be supplied together")
        if document_proof_requirement_ids is not None and (
            not needs_document_binding
            or set(document_proof_requirement_ids) != candidate_ids
            or len(set(document_proof_requirement_ids.values())) != len(candidate_ids)
            or reply_target_candidate_id is not None
        ):
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
        if document_revalidation_state is not None and (
            not needs_document_binding
            or document_proof_requirement_ids is not None
            or reply_target_candidate_id is not None
            and goal_ids.get(reply_target_candidate_id)
            != document_revalidation_state.clarification_target_goal_id
        ):
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
        if reply_target_candidate_id is not None and (
            not needs_document_binding
            or not any(
                goal.candidate_id == reply_target_candidate_id
                and goal.goal_type == "knowledge.question_answer"
                for goal in goals
            )
        ):
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_DOCUMENT_TARGET_UNAVAILABLE")
        if needs_document_binding and (
            snapshot_service is None
            or document_available is None
            or envelope.requested_resources.attachment_refs
            or any(
                goal.goal_type != "knowledge.question_answer"
                for goal in goals
                if goal.goal_type in _EXPLICIT_FILE_SCOPE_GOALS
            )
        ):
            # QueryEnvelope selections are request-wide. Until a governed
            # document match exists, never copy that set to multiple Goals.
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
        for goal in goals:
            goal_registry.require(goal.goal_type)

        by_id = {item.candidate_id: item for item in resolved.goal_resolutions}
        bindings = {
            item.source_binding
            for item in resolved.goal_resolutions
            if item.source_binding is not None
        }
        from app.domain.db.lf_order_detail import DETAIL_GOAL_RULES, DETAIL_SOURCES

        detail_pair = bool(self._lf_detail_rule_access) and all(
            (
                self._product_linkage_enabled
                and goal.goal_type == "knowledge.question_answer"
                and by_id[goal.candidate_id].source_binding is None
            )
            or (
                goal.goal_type in DETAIL_GOAL_RULES
                and by_id[goal.candidate_id].source_binding is not None
                and by_id[goal.candidate_id].source_binding.binding_id
                == DETAIL_SOURCES[DETAIL_GOAL_RULES[goal.goal_type]]
            )
            for goal in goals
        )
        if len(bindings) > 1 and not detail_pair:
            raise MultiGoalAuthorizationUnavailable("COMPOSITE_BINDING_UNAVAILABLE")
        entities = {
            entity.entity_id: entity
            for item in resolved.goal_resolutions
            for entity in item.entity_refs
        }
        request_bindings = _ScopeBindings(
            entity_refs=tuple(entities[key] for key in sorted(entities)),
            source_binding=next(iter(bindings), None) if len(bindings) == 1 else None,
        )
        registry = self._registry_for_envelope(envelope)
        record_types = {
            by_id[goal.candidate_id].record_query_type
            for goal in goals
            if goal.goal_type == "business.order.lookup"
        }
        if len(record_types) > 1:
            raise MultiGoalAuthorizationUnavailable("COMPOSITE_BINDING_UNAVAILABLE")
        upper = self.authorize(
            envelope=envelope,
            goal_types=tuple(goal.goal_type for goal in goals),
            resolved=request_bindings,
            grant_id=grant_id,
            issued_at=issued_at,
            record_query_type=next(iter(record_types), "unknown"),
            _registry_snapshot=registry,
        )
        registry_upper = upper
        if self._upper_grant_decorator is not None:
            decorated = self._upper_grant_decorator(envelope, upper, issued_at)
            _require_narrowed_upper_grant(upper, decorated)
            upper = decorated
        identity = {
            "schema_version": "authorized-scope-grant.v3",
            "grant_version": "authorized-scope-grant.v3",
            "query_envelope_hash": canonical_sha256(envelope),
            "release_id": envelope.runtime_snapshot.release_id,
            "goal_registry_version": goal_registry.registry_version,
        }

        def denied() -> AuthorizedScopeGrantV3:
            payload = (
                upper.model_dump(mode="json")
                | identity
                | {
                    "knowledge_query_capability_granted": False,
                    "authorized_goal_types": (),
                    "authorized_capability_ids": (),
                    "authorized_source_ids": (),
                    "authorized_entity_ids": (),
                    "knowledge_base_ids": (),
                    "document_ids": (),
                    "attachment_refs": (),
                    "row_policy_refs": (),
                    "field_policy_refs": (),
                    "scope_outcome": "denied",
                    "limitation_codes": (),
                    "denied_reason_codes": ("SCOPE_NOT_AVAILABLE",),
                    "goal_grants": [
                        GoalScopeGrantV1(
                            goal_id=goal_ids[goal.candidate_id],
                            goal_type=goal.goal_type,
                            outcome="denied",
                        ).model_dump(mode="json")
                        for goal in goals
                    ],
                }
            )
            return AuthorizedScopeGrantV3.model_validate(payload)

        if upper.scope_outcome != "full":
            return GoalDocumentAuthorizationDecisionV1(grant=denied())

        scoped_by_candidate: dict[str, AuthorizedScopeGrant] = {}
        for goal in goals:
            local = by_id[goal.candidate_id]
            scoped = self.authorize(
                envelope=envelope,
                goal_types=(goal.goal_type,),
                resolved=local,
                grant_id=grant_id,
                issued_at=issued_at,
                record_query_type=local.record_query_type,
                _registry_snapshot=registry,
            )
            if scoped.scope_outcome != "full" or (
                scoped.data_profile_version != upper.data_profile_version
                or scoped.source_binding_version != upper.source_binding_version
                or scoped.authorization_revision != registry_upper.authorization_revision
            ):
                return GoalDocumentAuthorizationDecisionV1(grant=denied())
            scoped = type(scoped).model_validate(
                scoped.model_dump(mode="json")
                | {
                    field: tuple(
                        value for value in getattr(scoped, field) if value in getattr(upper, field)
                    )
                    for field in (
                        "authorized_capability_ids",
                        "authorized_source_ids",
                        "authorized_entity_ids",
                        "knowledge_base_ids",
                        "document_ids",
                        "attachment_refs",
                        "row_policy_refs",
                        "field_policy_refs",
                    )
                }
            )
            scoped_by_candidate[goal.candidate_id] = scoped

        scope_seal = (
            document_subject_revalidation_state.authorization_scope_seal
            if document_subject_revalidation_state is not None
            else document_revalidation_state.authorization_scope_seal
            if document_revalidation_state is not None
            else confirmed_context.authorization_scope_seal
            if confirmed_context is not None
            else None
        )
        if scope_seal is not None:
            try:
                scope_seal.require_same_fresh_scope(upper, now=issued_at)
            except ScopeBroadeningError as exc:
                raise MultiGoalAuthorizationUnavailable("AUTHORIZATION_SCOPE_CHANGED") from exc

        document_bindings: dict[str, GoalDocumentBindingV1] = {}
        snapshot_hash: str | None = None
        reply_match_for_decision: GoalDocumentMatchV1 | None = None
        derived_pairs: frozenset[tuple[str, str]] = frozenset()
        derive_documents = self._document_full_text_goal_enabled and not upper.document_ids
        if needs_document_binding:
            if not upper.knowledge_base_ids or (not upper.document_ids and not derive_documents):
                raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
            if derive_documents and not upper.knowledge_query_capability_granted:
                raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
            assert snapshot_service is not None and document_available is not None
            try:
                capture = snapshot_service.capture(
                    request_id=upper.request_id,
                    trace_id=upper.trace_id,
                    grant=upper,
                    retrieval_target_ids=upper.knowledge_base_ids,
                    include_document_identities=True,
                )
                refs = {item.kb_id: item.release_id for item in capture.snapshot.knowledge_bases}
                if (
                    capture.snapshot.request_id != upper.request_id
                    or capture.snapshot.trace_id != upper.trace_id
                    or capture.snapshot.scope_grant_id != upper.grant_id
                    or capture.snapshot.scope_grant_hash != upper.grant_hash
                    or set(refs) != set(upper.knowledge_base_ids)
                    or any(
                        item.kb_id not in upper.knowledge_base_ids
                        or (upper.document_ids and item.document_id not in upper.document_ids)
                        or refs.get(item.kb_id) != item.release_id
                        for item in capture.document_identities
                    )
                ):
                    raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
                if derive_documents:
                    derived_pairs = frozenset(
                        (item.kb_id, item.document_id) for item in capture.document_identities
                    )
                if document_subjects_mode:
                    final_subject_names: tuple[GoalDocumentSubjectVerifiedNameV1, ...] | None = None
                    final_subject_matches: tuple[GoalDocumentMatchV2, ...] | None = None
                    if document_subject_revalidation_state is not None:
                        if len(
                            {(item.kb_id, item.document_id) for item in capture.document_identities}
                        ) != len(capture.document_identities):
                            raise MultiGoalAuthorizationUnavailable(
                                "PENDING_DOCUMENT_IDENTITY_CHANGED"
                            )
                        confirmed = tuple(
                            item
                            for item in document_subject_revalidation_state.document_subject_states
                            if item.confirmed_identity is not None
                        )
                        confirmed_bindings: dict[tuple[str, str], GoalDocumentBindingV1] = {}
                        for subject in confirmed:
                            assert subject.confirmed_identity is not None
                            confirmed_bindings[(subject.goal_id, subject.subject_id)] = (
                                _confirmed_document_binding(
                                    subject.confirmed_identity,
                                    capture.document_identities,
                                    scoped_by_candidate,
                                    registry.enabled_sources("knowledge"),
                                    document_available,
                                    derived_pairs,
                                )
                            )
                        if reply_target_subject_id is not None:
                            target = next(
                                (
                                    item
                                    for item in document_subject_revalidation_state.document_subject_states
                                    if item.subject_id == reply_target_subject_id
                                    and item.goal_id
                                    == document_subject_revalidation_state.clarification_target_goal_id
                                    and item.confirmed_identity is None
                                ),
                                None,
                            )
                            if target is None:
                                raise MultiGoalAuthorizationUnavailable(
                                    "PENDING_DOCUMENT_TARGET_CHANGED"
                                )
                            assert reply_text is not None
                            try:
                                match = resolve_goal_document_reply(
                                    resolved.candidate,
                                    packet.effective_query,
                                    target.candidate_id,
                                    reply_text,
                                    capture.document_identities,
                                    document_available=document_available,
                                )
                            except MultiGoalUnderstandingError as exc:
                                raise MultiGoalAuthorizationUnavailable(
                                    "PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
                                ) from exc
                            binding = match.binding
                            if binding is not None:
                                scoped = scoped_by_candidate[target.candidate_id]
                                if not _document_sources(
                                    binding,
                                    scoped,
                                    registry.enabled_sources("knowledge"),
                                    derived_pairs,
                                ) or any(
                                    item.goal_id == target.goal_id
                                    and confirmed_digest.kb_id_sha256
                                    == hash_authorized_document_id(
                                        "kb_id",
                                        binding.kb_id,
                                    )
                                    and confirmed_digest.document_id_sha256
                                    == hash_authorized_document_id(
                                        "document_id",
                                        binding.document_id,
                                    )
                                    for item in confirmed
                                    if (confirmed_digest := item.confirmed_identity) is not None
                                ):
                                    raise MultiGoalAuthorizationUnavailable(
                                        "PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
                                    )
                            if finalize_document_subjects_v5:
                                pending = (
                                    document_subject_revalidation_state.document_subject_states
                                )
                                if (
                                    binding is None
                                    or sum(item.confirmed_identity is None for item in pending) != 1
                                    or any(
                                        set(item.missing_requirements) - {"document_identity"}
                                        for item in document_subject_revalidation_state.goal_states
                                    )
                                ):
                                    raise MultiGoalAuthorizationUnavailable(
                                        "PENDING_DOCUMENT_FINAL_UNAVAILABLE"
                                    )
                                bound = confirmed_bindings | {
                                    (target.goal_id, target.subject_id): binding
                                }
                                final_subject_matches = tuple(
                                    GoalDocumentMatchV2(
                                        candidate_id=goal.candidate_id,
                                        subject_bindings=tuple(
                                            GoalDocumentSubjectBindingV1(
                                                subject_id=item.subject_id,
                                                binding=bound[(item.goal_id, item.subject_id)],
                                            )
                                            for item in pending
                                            if item.goal_id == goal_ids[goal.candidate_id]
                                        ),
                                    )
                                    for goal in goals
                                    if goal.goal_type == "knowledge.question_answer"
                                )
                                names = []
                                for item in pending:
                                    verified = bound[(item.goal_id, item.subject_id)]
                                    matched_names = [
                                        identity.display_name
                                        for identity in capture.document_identities
                                        if (
                                            identity.kb_id,
                                            identity.release_id,
                                            identity.document_id,
                                            identity.revision_id,
                                            identity.content_hash,
                                        )
                                        == (
                                            verified.kb_id,
                                            verified.release_id,
                                            verified.document_id,
                                            verified.revision_id,
                                            verified.content_hash,
                                        )
                                        and hashlib.sha256(
                                            identity.display_name.encode("utf-8")
                                        ).hexdigest()
                                        == verified.matched_name_sha256
                                    ]
                                    if len(matched_names) != 1:
                                        raise MultiGoalAuthorizationUnavailable(
                                            "PENDING_DOCUMENT_IDENTITY_CHANGED"
                                        )
                                    names.append(
                                        GoalDocumentSubjectVerifiedNameV1(
                                            goal_id=item.goal_id,
                                            subject_id=item.subject_id,
                                            display_name=matched_names[0],
                                        )
                                    )
                                final_subject_names = tuple(names)
                            else:
                                return GoalDocumentSubjectReplyPreflightV1(
                                    pending_state_hash=document_subject_revalidation_state.state_hash,
                                    current_request_id=upper.request_id,
                                    current_query_envelope_hash=canonical_sha256(envelope),
                                    target_goal_id=target.goal_id,
                                    target_subject_id=target.subject_id,
                                    reply_query_hash=canonical_sha256(reply_text),
                                    match=match,
                                    current_upper_grant_ref=upper.to_ref(),
                                    knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                                )
                        else:
                            return GoalDocumentSubjectRevalidationV1(
                                pending_state_hash=document_subject_revalidation_state.state_hash,
                                current_upper_grant_ref=upper.to_ref(),
                                knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                                confirmed_subject_ids=tuple(item.subject_id for item in confirmed),
                            )
                    if final_subject_matches is not None:
                        subject_matches = final_subject_matches
                    elif document_subject_proof_requirement_ids is not None:
                        partial = resolve_goal_document_subjects_partial(
                            resolved.candidate,
                            packet.effective_query,
                            capture.document_identities,
                            document_available=document_available,
                        )
                        unresolved = tuple(
                            goal.candidate_id
                            for goal in goals
                            if goal.goal_type == "knowledge.question_answer"
                            and any(item is None for item in partial[goal.candidate_id])
                        )
                        if unresolved:
                            subject_states: list[PendingDocumentSubjectStateV1] = []
                            sources = registry.enabled_sources("knowledge")
                            for goal in goals:
                                if goal.goal_type != "knowledge.question_answer":
                                    continue
                                scoped = scoped_by_candidate[goal.candidate_id]
                                for ordinal, (subject, matched) in enumerate(
                                    zip(
                                        goal.subject_mentions,
                                        partial[goal.candidate_id],
                                    ),
                                    start=1,
                                ):
                                    confirmed = None
                                    if matched is not None:
                                        binding = matched.binding
                                        if (
                                            not _document_sources(
                                                binding, scoped, sources, derived_pairs
                                            )
                                            or refs.get(binding.kb_id) != binding.release_id
                                        ):
                                            return GoalDocumentAuthorizationDecisionV1(
                                                grant=denied()
                                            )
                                        confirmed = PendingDocumentIdentityDigestV1(
                                            goal_id=goal_ids[goal.candidate_id],
                                            requirement_id=document_subject_proof_requirement_ids[
                                                goal.candidate_id
                                            ],
                                            candidate_id=goal.candidate_id,
                                            kb_id_sha256=hash_authorized_document_id(
                                                "kb_id",
                                                binding.kb_id,
                                            ),
                                            document_id_sha256=hash_authorized_document_id(
                                                "document_id",
                                                binding.document_id,
                                            ),
                                            release_id_sha256=hash_authorized_document_id(
                                                "release_id",
                                                binding.release_id,
                                            ),
                                            revision_id_sha256=hash_authorized_document_id(
                                                "revision_id",
                                                binding.revision_id,
                                            ),
                                            content_hash=binding.content_hash,
                                            matched_name_sha256=binding.matched_name_sha256,
                                        )
                                    subject_states.append(
                                        PendingDocumentSubjectStateV1(
                                            goal_id=goal_ids[goal.candidate_id],
                                            requirement_id=document_subject_proof_requirement_ids[
                                                goal.candidate_id
                                            ],
                                            candidate_id=goal.candidate_id,
                                            subject_id=subject.subject_id,
                                            subject_ordinal=ordinal,
                                            confirmed_identity=confirmed,
                                        )
                                    )
                            raise MultiGoalDocumentSubjectClarificationRequiredV1(
                                GoalDocumentSubjectClarificationProofV1(
                                    request_id=upper.request_id,
                                    trace_id=upper.trace_id,
                                    actor_id=upper.actor_id,
                                    conversation_session_id=(
                                        envelope.conversation_context.conversation_session_id
                                    ),
                                    query_envelope_hash=canonical_sha256(envelope),
                                    release_id=envelope.runtime_snapshot.release_id,
                                    request_upper_grant_ref=upper.to_ref(),
                                    knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                                    unresolved_candidate_ids=unresolved,
                                    unresolved_goal_ids=tuple(
                                        goal_ids[item] for item in unresolved
                                    ),
                                    authorization_scope_seal=AuthorizationScopeSealV1.from_grant(
                                        upper,
                                    ),
                                    document_subject_states=tuple(subject_states),
                                )
                            )
                        subject_matches = tuple(
                            GoalDocumentMatchV2(
                                candidate_id=goal.candidate_id,
                                subject_bindings=tuple(partial[goal.candidate_id]),
                            )
                            for goal in goals
                            if goal.goal_type == "knowledge.question_answer"
                        )
                    else:
                        subject_matches = resolve_goal_document_subjects(
                            resolved.candidate,
                            packet.effective_query,
                            capture.document_identities,
                            document_available=document_available,
                        )
                    unresolved = tuple(
                        item.candidate_id for item in subject_matches if item.missing_requirements
                    )
                    if unresolved:
                        raise MultiGoalDocumentSubjectsUnresolved(unresolved)
                    by_candidate = {item.candidate_id: item for item in subject_matches}
                    if set(by_candidate) != {
                        goal.candidate_id
                        for goal in goals
                        if goal.goal_type == "knowledge.question_answer"
                    }:
                        raise MultiGoalAuthorizationUnavailable(
                            "PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
                        )
                    goal_grants_v2: list[GoalScopeGrantV1] = []
                    authorized_subjects: list[AuthorizedGoalDocumentSubjectBindingV1] = []
                    sources = registry.enabled_sources("knowledge")
                    for goal in goals:
                        scoped = scoped_by_candidate[goal.candidate_id]
                        resource_fields = {
                            field: getattr(scoped, field)
                            for field in (
                                "authorized_capability_ids",
                                "authorized_source_ids",
                                "authorized_entity_ids",
                                "knowledge_base_ids",
                                "document_ids",
                                "attachment_refs",
                                "row_policy_refs",
                                "field_policy_refs",
                            )
                        }
                        match = by_candidate.get(goal.candidate_id)
                        if match is not None:
                            source_ids: set[str] = set()
                            for item in match.subject_bindings:
                                binding = item.binding
                                pair_sources = _document_sources(
                                    binding, scoped, sources, derived_pairs
                                )
                                if (
                                    refs.get(binding.kb_id) != binding.release_id
                                    or not pair_sources
                                ):
                                    return GoalDocumentAuthorizationDecisionV2(grant=denied())
                                source_ids.update(pair_sources)
                                authorized_subjects.append(
                                    AuthorizedGoalDocumentSubjectBindingV1(
                                        goal_id=goal_ids[goal.candidate_id],
                                        subject_binding=item,
                                    )
                                )
                            resource_fields.update(
                                authorized_source_ids=tuple(sorted(source_ids)),
                                knowledge_base_ids=tuple(
                                    sorted({item.binding.kb_id for item in match.subject_bindings})
                                ),
                                document_ids=tuple(
                                    sorted(
                                        {
                                            item.binding.document_id
                                            for item in match.subject_bindings
                                        }
                                    )
                                ),
                                attachment_refs=(),
                            )
                        goal_grants_v2.append(
                            GoalScopeGrantV1(
                                goal_id=goal_ids[goal.candidate_id],
                                goal_type=goal.goal_type,
                                outcome="authorized",
                                **resource_fields,
                            )
                        )
                    derivation_fields = _derived_document_fields(
                        upper,
                        capture,
                        goal_grants_v2,
                        registry.enabled_sources("knowledge"),
                        tuple(
                            (
                                item.goal_id,
                                item.subject_binding.subject_id,
                                item.subject_binding.binding,
                            )
                            for item in authorized_subjects
                        ),
                        derived=derive_documents,
                        clarified=document_subject_revalidation_state is not None,
                    )
                    try:
                        grant_v2 = AuthorizedScopeGrantV3.model_validate(
                            upper.model_dump(mode="json")
                            | identity
                            | derivation_fields
                            | {
                                "goal_grants": [
                                    item.model_dump(mode="json") for item in goal_grants_v2
                                ],
                            }
                        )
                    except ValidationError as exc:
                        raise MultiGoalAuthorizationUnavailable(
                            "COMPOSITE_BINDING_UNAVAILABLE"
                        ) from exc
                    decision_v2 = GoalDocumentAuthorizationDecisionV2(
                        grant=grant_v2,
                        request_upper_grant_hash=upper.grant_hash,
                        knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                        subject_bindings=tuple(authorized_subjects),
                    )
                    if final_subject_names is not None:
                        assert document_subject_revalidation_state is not None
                        assert reply_text is not None
                        return GoalDocumentSubjectFinalAuthorizationV1(
                            decision=decision_v2,
                            pending_state_hash=document_subject_revalidation_state.state_hash,
                            current_query_envelope_hash=canonical_sha256(envelope),
                            reply_query_hash=canonical_sha256(reply_text),
                            verified_names=final_subject_names,
                        )
                    return decision_v2
                if confirmed_context is not None:
                    document_bindings = _revalidate_confirmed_documents(
                        confirmed_context.confirmed_document_identities,
                        capture.document_identities,
                        scoped_by_candidate,
                        registry.enabled_sources("knowledge"),
                        document_available,
                        derived_pairs,
                    )
                    matches = tuple(
                        GoalDocumentMatchV1(
                            candidate_id=goal.candidate_id,
                            binding=document_bindings.get(goal.candidate_id),
                        )
                        for goal in goals
                        if goal.goal_type == "knowledge.question_answer"
                    )
                elif document_revalidation_state is not None:
                    confirmed_bindings = _revalidate_confirmed_documents(
                        document_revalidation_state.confirmed_document_identities,
                        capture.document_identities,
                        scoped_by_candidate,
                        registry.enabled_sources("knowledge"),
                        document_available,
                        derived_pairs,
                    )
                    if continuation_grant_allowed:
                        document_bindings.update(confirmed_bindings)
                    if reply_target_candidate_id is None:
                        return GoalDocumentRevalidationV1(
                            pending_state_hash=document_revalidation_state.state_hash,
                            current_upper_grant_ref=upper.to_ref(),
                            knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                            confirmed_goal_ids=tuple(
                                item.goal_id
                                for item in document_revalidation_state.confirmed_document_identities
                            ),
                        )
                    assert reply_text is not None
                    try:
                        reply_match = resolve_goal_document_reply(
                            resolved.candidate,
                            packet.effective_query,
                            reply_target_candidate_id,
                            reply_text,
                            capture.document_identities,
                            document_available=document_available,
                        )
                    except MultiGoalUnderstandingError as exc:
                        raise MultiGoalAuthorizationUnavailable(
                            "PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
                        ) from exc
                    binding = reply_match.binding
                    if binding is not None:
                        scoped = scoped_by_candidate[reply_target_candidate_id]
                        if not _document_sources(
                            binding, scoped, registry.enabled_sources("knowledge"), derived_pairs
                        ):
                            raise MultiGoalAuthorizationUnavailable(
                                "PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
                            )
                    if continuation_grant_allowed and binding is not None:
                        document_bindings[reply_target_candidate_id] = binding
                        expected = {
                            goal.candidate_id
                            for goal in goals
                            if goal.goal_type == "knowledge.question_answer"
                        }
                        if set(document_bindings) == expected:
                            reply_match_for_decision = reply_match
                            matches = tuple(
                                GoalDocumentMatchV1(
                                    candidate_id=goal.candidate_id,
                                    binding=document_bindings[goal.candidate_id],
                                )
                                for goal in goals
                                if goal.candidate_id in expected
                            )
                        else:
                            return GoalDocumentReplyPreflightV1(
                                target_goal_id=goal_ids[reply_target_candidate_id],
                                match=reply_match,
                                request_upper_grant_ref=upper.to_ref(),
                                knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                            )
                    else:
                        return GoalDocumentReplyPreflightV1(
                            target_goal_id=goal_ids[reply_target_candidate_id],
                            match=reply_match,
                            request_upper_grant_ref=upper.to_ref(),
                            knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                        )
                else:
                    matches = resolve_goal_document_identities(
                        resolved.candidate,
                        packet.effective_query,
                        capture.document_identities,
                        document_available=document_available,
                    )
            except (KnowledgeBaseSnapshotError, MultiGoalUnderstandingError) as exc:
                raise MultiGoalAuthorizationUnavailable(
                    "PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
                ) from exc
            unresolved = tuple(item.candidate_id for item in matches if item.binding is None)
            if reply_target_candidate_id is not None and document_revalidation_state is None:
                if reply_target_candidate_id not in unresolved:
                    raise MultiGoalAuthorizationUnavailable("PER_GOAL_DOCUMENT_TARGET_UNAVAILABLE")
                try:
                    reply_match = resolve_goal_document_reply(
                        resolved.candidate,
                        packet.effective_query,
                        reply_target_candidate_id,
                        reply_text,
                        capture.document_identities,
                        document_available=document_available,
                    )
                except MultiGoalUnderstandingError as exc:
                    raise MultiGoalAuthorizationUnavailable(
                        "PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
                    ) from exc
                binding = reply_match.binding
                if binding is not None:
                    scoped = scoped_by_candidate[reply_target_candidate_id]
                    sources = registry.enabled_sources("knowledge")
                    if not _document_sources(binding, scoped, sources, derived_pairs):
                        raise MultiGoalAuthorizationUnavailable(
                            "PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
                        )
                return GoalDocumentReplyPreflightV1(
                    target_goal_id=goal_ids[reply_target_candidate_id],
                    match=reply_match,
                    request_upper_grant_ref=upper.to_ref(),
                    knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                )
            if unresolved:
                proof_fields = dict(
                    request_id=upper.request_id,
                    trace_id=upper.trace_id,
                    actor_id=upper.actor_id,
                    conversation_session_id=envelope.conversation_context.conversation_session_id,
                    query_envelope_hash=canonical_sha256(envelope),
                    release_id=envelope.runtime_snapshot.release_id,
                    request_upper_grant_ref=upper.to_ref(),
                    knowledge_snapshot_hash=capture.snapshot.snapshot_hash,
                    unresolved_candidate_ids=unresolved,
                    unresolved_goal_ids=tuple(goal_ids[item] for item in unresolved),
                )
                if document_proof_requirement_ids is not None:
                    confirmed: list[PendingDocumentIdentityDigestV1] = []
                    for item in matches:
                        binding = item.binding
                        if binding is None:
                            continue
                        scoped = scoped_by_candidate[item.candidate_id]
                        if not _document_sources(
                            binding, scoped, registry.enabled_sources("knowledge"), derived_pairs
                        ):
                            return GoalDocumentAuthorizationDecisionV1(grant=denied())
                        confirmed.append(
                            PendingDocumentIdentityDigestV1(
                                goal_id=goal_ids[item.candidate_id],
                                requirement_id=document_proof_requirement_ids[item.candidate_id],
                                candidate_id=item.candidate_id,
                                kb_id_sha256=hash_authorized_document_id("kb_id", binding.kb_id),
                                document_id_sha256=hash_authorized_document_id(
                                    "document_id", binding.document_id
                                ),
                                release_id_sha256=hash_authorized_document_id(
                                    "release_id", binding.release_id
                                ),
                                revision_id_sha256=hash_authorized_document_id(
                                    "revision_id", binding.revision_id
                                ),
                                content_hash=binding.content_hash,
                                matched_name_sha256=binding.matched_name_sha256,
                            )
                        )
                    raise MultiGoalDocumentClarificationRequiredV2(
                        GoalDocumentClarificationProofV2(
                            **proof_fields,
                            authorization_scope_seal=AuthorizationScopeSealV1.from_grant(upper),
                            confirmed_document_identities=tuple(confirmed),
                        )
                    )
                raise MultiGoalDocumentClarificationRequired(
                    GoalDocumentClarificationProofV1(**proof_fields)
                )
            document_bindings = {
                item.candidate_id: item.binding for item in matches if item.binding is not None
            }
            if set(document_bindings) != {
                goal.candidate_id for goal in goals if goal.goal_type == "knowledge.question_answer"
            } or any(
                not _document_sources(
                    binding, upper, registry.enabled_sources("knowledge"), derived_pairs
                )
                or refs.get(binding.kb_id) != binding.release_id
                for binding in document_bindings.values()
            ):
                raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
            snapshot_hash = capture.snapshot.snapshot_hash

        goal_grants: list[GoalScopeGrantV1] = []
        for goal in goals:
            scoped = scoped_by_candidate[goal.candidate_id]
            resource_fields = {
                field: getattr(scoped, field)
                for field in (
                    "authorized_capability_ids",
                    "authorized_source_ids",
                    "authorized_entity_ids",
                    "knowledge_base_ids",
                    "document_ids",
                    "attachment_refs",
                    "row_policy_refs",
                    "field_policy_refs",
                )
            }
            binding = document_bindings.get(goal.candidate_id)
            if binding is not None:
                matching_sources = tuple(
                    sorted(
                        _document_sources(
                            binding, scoped, registry.enabled_sources("knowledge"), derived_pairs
                        )
                    )
                )
                if not matching_sources:
                    return GoalDocumentAuthorizationDecisionV1(grant=denied())
                resource_fields.update(
                    authorized_source_ids=matching_sources,
                    knowledge_base_ids=(binding.kb_id,),
                    document_ids=(binding.document_id,),
                    attachment_refs=(),
                )
            goal_grants.append(
                GoalScopeGrantV1(
                    goal_id=goal_ids[goal.candidate_id],
                    goal_type=goal.goal_type,
                    outcome="authorized",
                    **resource_fields,
                )
            )
        derivation_fields = (
            _derived_document_fields(
                upper,
                capture,
                goal_grants,
                registry.enabled_sources("knowledge"),
                tuple((goal_ids[key], None, binding) for key, binding in document_bindings.items()),
                derived=derive_documents,
                clarified=confirmed_context is not None or document_revalidation_state is not None,
            )
            if needs_document_binding
            else {}
        )
        try:
            grant = AuthorizedScopeGrantV3.model_validate(
                upper.model_dump(mode="json")
                | identity
                | derivation_fields
                | {"goal_grants": [item.model_dump(mode="json") for item in goal_grants]}
            )
        except ValidationError as exc:
            raise MultiGoalAuthorizationUnavailable("COMPOSITE_BINDING_UNAVAILABLE") from exc
        return GoalDocumentAuthorizationDecisionV1(
            grant=grant,
            request_upper_grant_hash=upper.grant_hash if needs_document_binding else None,
            knowledge_snapshot_hash=snapshot_hash,
            reply_match=reply_match_for_decision,
            document_bindings=tuple(
                AuthorizedGoalDocumentBindingV1(
                    goal_id=goal_ids[goal.candidate_id],
                    binding=document_bindings[goal.candidate_id],
                )
                for goal in goals
                if goal.candidate_id in document_bindings
            ),
        )

    def bind_execution_plan(
        self,
        plan: ExecutionPlan,
        *,
        grant: AuthorizedScopeGrant,
        request_ref: RequestRef,
        runtime_ref: RuntimeRef,
        route_plan_id: str,
        route_plan_revision: int,
        route_plan_hash: str,
    ) -> ExecutionPlan:
        """Bind an approved plan to this exact request grant; never re-authorize by role."""

        from app.application.execution.execution_control_context import bind_execution_plan

        return bind_execution_plan(
            plan,
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
            route_plan_id=route_plan_id,
            route_plan_revision=route_plan_revision,
            route_plan_hash=route_plan_hash,
        )

    def _knowledge_resource_scope(
        self,
        requested: RequestedResources,
        *,
        registry: AgentRunRegistry,
    ) -> "_KnowledgeResourceScope":
        sources = registry.enabled_sources("knowledge")
        allowed_kbs = set().union(*(source.knowledge_base_ids for source in sources))
        allowed_documents = set().union(*(source.document_ids for source in sources))
        allowed_attachments = set().union(*(source.attachment_refs for source in sources))
        requested_any = bool(
            requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
        )
        knowledge_base_ids = tuple(
            sorted(
                set(requested.knowledge_base_ids) & allowed_kbs if requested_any else allowed_kbs
            )
        )
        document_ids = tuple(
            sorted(
                set(requested.document_ids) & allowed_documents
                if requested_any
                else allowed_documents
            )
        )
        attachment_refs = tuple(
            sorted(
                set(requested.attachment_refs) & allowed_attachments
                if requested_any
                else allowed_attachments
            )
        )
        authorized_any = bool(knowledge_base_ids or document_ids or attachment_refs)
        limited = requested_any and (
            len(knowledge_base_ids) != len(requested.knowledge_base_ids)
            or len(document_ids) != len(requested.document_ids)
            or len(attachment_refs) != len(requested.attachment_refs)
        )
        source_ids = {
            source.source_id
            for source in sources
            if _source_contains_any(
                source,
                knowledge_base_ids=knowledge_base_ids,
                document_ids=document_ids,
                attachment_refs=attachment_refs,
            )
        }
        return _KnowledgeResourceScope(
            # A capability registration may remain enabled after its actor-
            # specific resource projection becomes empty. The registration is
            # not authority to execute an otherwise ungranted knowledge Goal.
            goal_available=bool(source_ids) and authorized_any,
            source_ids=source_ids,
            knowledge_base_ids=knowledge_base_ids,
            document_ids=document_ids,
            attachment_refs=attachment_refs,
            limited=limited,
        )

    def _business_scope(
        self,
        resolved: ResolvedUnderstanding | ResolvedGoalV1 | _ScopeBindings,
        role_policy: RolePolicy,
        *,
        registry: AgentRunRegistry,
    ) -> "_BusinessScope":
        binding = resolved.source_binding
        if (
            binding is None
            or binding.status != "enabled"
            or registry.enabled_source(binding.binding_id) is None
            or not role_policy.row_policy_refs
            or not role_policy.field_policy_refs
        ):
            return _BusinessScope(goal_available=False)
        if not resolved.entity_refs:
            return _BusinessScope(
                goal_available=True,
                source_ids={binding.binding_id},
            )
        entity_ids = {
            entity.entity_id
            for entity in resolved.entity_refs
            if registry.entity_is_bound_to_source(entity.entity_id, binding.binding_id)
        }
        return _BusinessScope(
            goal_available=bool(entity_ids),
            source_ids={binding.binding_id} if entity_ids else set(),
            entity_ids=entity_ids,
            limited=len(entity_ids) != len(resolved.entity_refs),
        )


class _KnowledgeResourceScope:
    def __init__(
        self,
        *,
        goal_available: bool,
        source_ids: set[str],
        knowledge_base_ids: tuple[str, ...],
        document_ids: tuple[str, ...],
        attachment_refs: tuple[str, ...],
        limited: bool,
    ) -> None:
        self.goal_available = goal_available
        self.source_ids = source_ids
        self.knowledge_base_ids = knowledge_base_ids
        self.document_ids = document_ids
        self.attachment_refs = attachment_refs
        self.limited = limited


class _BusinessScope:
    def __init__(
        self,
        *,
        goal_available: bool,
        source_ids: set[str] | None = None,
        entity_ids: set[str] | None = None,
        limited: bool = False,
    ) -> None:
        self.goal_available = goal_available
        self.source_ids = source_ids or set()
        self.entity_ids = entity_ids or set()
        self.limited = limited


def _source_contains_any(
    source: SourceRegistration,
    *,
    knowledge_base_ids: tuple[str, ...],
    document_ids: tuple[str, ...],
    attachment_refs: tuple[str, ...],
) -> bool:
    return bool(
        set(knowledge_base_ids) & source.knowledge_base_ids
        or set(document_ids) & source.document_ids
        or set(attachment_refs) & source.attachment_refs
    )


def _revalidate_confirmed_documents(
    confirmed: tuple[PendingDocumentIdentityDigestV1, ...],
    identities: tuple[AuthorizedDocumentIdentityV1, ...],
    scoped_by_candidate: Mapping[str, AuthorizedScopeGrant],
    sources: tuple[SourceRegistration, ...],
    document_available: Callable[[str, str], bool],
    derived_pairs: frozenset[tuple[str, str]] = frozenset(),
) -> dict[str, GoalDocumentBindingV1]:
    """One ACL/Release identity check shared by document and later slot replies."""
    if len({(item.kb_id, item.document_id) for item in identities}) != len(identities):
        raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_IDENTITY_CHANGED")
    bindings: dict[str, GoalDocumentBindingV1] = {}
    for stored in confirmed:
        bindings[stored.candidate_id] = _confirmed_document_binding(
            stored,
            identities,
            scoped_by_candidate,
            sources,
            document_available,
            derived_pairs,
        )
    return bindings


def _confirmed_document_binding(
    stored: PendingDocumentIdentityDigestV1,
    identities: tuple[AuthorizedDocumentIdentityV1, ...],
    scoped_by_candidate: Mapping[str, AuthorizedScopeGrant],
    sources: tuple[SourceRegistration, ...],
    document_available: Callable[[str, str], bool],
    derived_pairs: frozenset[tuple[str, str]] = frozenset(),
) -> GoalDocumentBindingV1:
    matches = [
        item
        for item in identities
        if (
            hash_authorized_document_id("kb_id", item.kb_id) == stored.kb_id_sha256
            and hash_authorized_document_id("document_id", item.document_id)
            == stored.document_id_sha256
            and hash_authorized_document_id("release_id", item.release_id)
            == stored.release_id_sha256
            and hash_authorized_document_id("revision_id", item.revision_id)
            == stored.revision_id_sha256
            and item.content_hash == stored.content_hash
            and hashlib.sha256(item.display_name.encode("utf-8")).hexdigest()
            == stored.matched_name_sha256
        )
    ]
    if len(matches) != 1 or stored.candidate_id not in scoped_by_candidate:
        raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_IDENTITY_CHANGED")
    item, scoped = matches[0], scoped_by_candidate[stored.candidate_id]
    if not _document_sources(item, scoped, sources, derived_pairs):
        raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_IDENTITY_CHANGED")
    try:
        available = document_available(item.kb_id, item.document_id)
    except Exception as exc:
        raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_IDENTITY_CHANGED") from exc
    if not available:
        raise MultiGoalAuthorizationUnavailable("PENDING_DOCUMENT_IDENTITY_CHANGED")
    return GoalDocumentBindingV1(
        candidate_id=stored.candidate_id,
        kb_id=item.kb_id,
        release_id=item.release_id,
        document_id=item.document_id,
        revision_id=item.revision_id,
        content_hash=item.content_hash,
        matched_name_sha256=stored.matched_name_sha256,
    )


def _document_sources(
    document: GoalDocumentBindingV1 | AuthorizedDocumentIdentityV1,
    scope: AuthorizedScopeGrant | GoalScopeGrantV1,
    sources: tuple[SourceRegistration, ...],
    derived_pairs: frozenset[tuple[str, str]],
) -> set[str]:
    # Empty filters are usable only with this request's authorized catalog proof.
    catalog_bound = (document.kb_id, document.document_id) in derived_pairs
    if document.kb_id not in scope.knowledge_base_ids or not (
        document.document_id in scope.document_ids or (not scope.document_ids and catalog_bound)
    ):
        return set()
    return {
        source.source_id
        for source in sources
        if source.source_id in scope.authorized_source_ids
        and document.kb_id in source.knowledge_base_ids
        and "knowledge_text_search" in source.capability_ids()
        and (
            document.document_id in source.document_ids
            or (not source.document_ids and catalog_bound)
        )
    }


def _derived_document_fields(
    parent: AuthorizedScopeGrant,
    capture: AuthorizedKnowledgeBaseSnapshotCapture,
    goals: list[GoalScopeGrantV1],
    sources: tuple[SourceRegistration, ...],
    bindings: tuple[tuple[str, str | None, GoalDocumentBindingV1], ...],
    *,
    derived: bool,
    clarified: bool,
) -> dict:
    if not derived:
        return {}
    by_pair = {(item.kb_id, item.document_id): item for item in capture.document_identities}
    by_goal = {goal.goal_id: goal for goal in goals}
    pairs = []
    for goal_id, subject_id, binding in bindings:
        matching = sorted(_document_sources(binding, by_goal[goal_id], sources, frozenset(by_pair)))
        if len(matching) != 1:
            raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE")
        pairs.append(
            GoalDocumentScopePairV1(
                goal_id=goal_id,
                candidate_id=binding.candidate_id,
                subject_id=subject_id,
                source_id=matching[0],
                identity=by_pair[(binding.kb_id, binding.document_id)],
                matched_name_sha256=binding.matched_name_sha256,
                selection_origin="clarification" if clarified else "query",
            )
        )
    try:
        proof = GoalDocumentScopeDerivationV1(
            parent_grant=parent, catalog_snapshot=capture.snapshot, pairs=tuple(pairs)
        )
    except ValueError as exc:
        raise MultiGoalAuthorizationUnavailable("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE") from exc
    return {
        "document_ids": tuple(sorted({item.identity.document_id for item in pairs})),
        "knowledge_base_ids": tuple(
            sorted({kb for goal in goals for kb in goal.knowledge_base_ids})
        ),
        "authorized_source_ids": tuple(
            sorted({source for goal in goals for source in goal.authorized_source_ids})
        ),
        "parent_grant_hash": parent.grant_hash,
        "document_scope_derivation": proof,
    }


def _workspace(goal_types: tuple[str, ...]) -> str:
    has_knowledge = any(
        item.startswith("knowledge.") or item == "web.search" for item in goal_types
    )
    has_business = any(
        item.startswith("business.") or item.startswith("delivery.") for item in goal_types
    )
    if has_knowledge and has_business:
        return "hybrid"
    if has_business:
        return "business"
    if has_knowledge:
        return "knowledge"
    return "conversation"
