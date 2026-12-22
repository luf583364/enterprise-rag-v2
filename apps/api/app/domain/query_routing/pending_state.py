"""Actor/session-bound state for bounded RoutePlan clarification.

The persisted contract deliberately excludes raw queries, conversation turns,
credentials and executable inputs.  A bearer resume token is returned once to
the caller; only its SHA-256 digest is stored.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRef, ScopeIntent
from app.domain.query_routing.scope_grant import (
    AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION,
    AuthorizationScopeSealV1,
)

PENDING_ROUTE_STATE_SCHEMA_VERSION = "pending-route-state.v1"
PENDING_ROUTE_STATE_V2_SCHEMA_VERSION = "pending-route-state.v2"
PENDING_ROUTE_STATE_V3_SCHEMA_VERSION = "pending-route-state.v3"
PENDING_ROUTE_STATE_V4_SCHEMA_VERSION = "pending-route-state.v4"
PENDING_ROUTE_STATE_V5_SCHEMA_VERSION = "pending-route-state.v5"


class DisplayedProposal(ContractModel):
    ref: str = Field(pattern=r"^[0-9a-f]{64}$")
    question: str = Field(min_length=1, max_length=512)


class PendingRouteResume(ContractModel):
    """One-time client credential for resuming a specific pending snapshot."""

    pending_route_state_id: ContractId
    resume_token: str = Field(min_length=24, max_length=512)
    selected_option_id: ContractId | None = None
    displayed_proposal: DisplayedProposal | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    displayed_metric_choice: DisplayedProposal | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    @model_validator(mode="after")
    def _one_reply(self):
        if self.displayed_metric_choice and (self.displayed_proposal or self.selected_option_id):
            raise ValueError("conflicting clarification receipts")
        return self


class PendingRouteState(ContractModel):
    """Immutable safe snapshot used to resume one clarification chain."""

    schema_version: Literal[PENDING_ROUTE_STATE_SCHEMA_VERSION] = PENDING_ROUTE_STATE_SCHEMA_VERSION
    pending_state_id: ContractId
    actor_id: ContractId
    conversation_session_id: ContractId
    original_request_id: ContractId
    original_trace_id: ContractId
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    previous_pending_state_id: ContractId | None = None
    current_request_id: ContractId | None = None
    current_trace_id: ContractId | None = None
    unresolved_goal_types: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    resolved_slot_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    missing_requirements: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    scope_intent: ScopeIntent
    authorized_scope_grant_ref: AuthorizedScopeGrantRef | None = None
    attempt: int = Field(ge=1)
    max_attempts: int = Field(ge=1, le=5)
    resume_token_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: Literal["open", "resumed", "closed", "expired"] = "open"
    close_reason: NonEmptyStr | None = None
    created_at: datetime
    expires_at: datetime

    @field_validator("created_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("pending-state timestamps must be timezone-aware")
        return value

    @field_validator(
        "unresolved_goal_types",
        "resolved_slot_refs",
        "missing_requirements",
    )
    @classmethod
    def _sets_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if tuple(sorted(set(value))) != value:
            raise ValueError("pending-state set fields must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _validate_shape(self) -> "PendingRouteState":
        if self.original_request_id != self.original_trace_id:
            raise ValueError("original request_id must equal trace_id")
        has_current_request = self.current_request_id is not None
        has_current_trace = self.current_trace_id is not None
        if has_current_request != has_current_trace:
            raise ValueError("current request_id and trace_id must be provided together")
        if has_current_request and self.current_request_id != self.current_trace_id:
            raise ValueError("current request_id must equal trace_id")
        if self.expires_at <= self.created_at:
            raise ValueError("pending state must expire after creation")
        if self.attempt > self.max_attempts:
            raise ValueError("pending-state attempt exceeds max_attempts")
        if self.status in {"closed", "expired"} and not self.close_reason:
            raise ValueError("terminal pending state requires a close reason")
        if self.status in {"open", "resumed"} and self.close_reason is not None:
            raise ValueError("non-terminal pending state cannot have a close reason")
        return self

    @property
    def state_hash(self) -> str:
        return canonical_sha256(self)

    def token_matches(self, token: str) -> bool:
        return hmac.compare_digest(self.resume_token_hash, hash_resume_token(token))

    def is_expired(self, now: datetime) -> bool:
        return now >= self.expires_at

    @property
    def causality_trace_id(self) -> str:
        """Trace of this exact revision, with compatibility for pre-fix rows."""

        return self.current_trace_id or self.original_trace_id


class PendingAttachmentShipmentV7(PendingRouteState):
    """Completed attachment proof and the one outstanding shipment requirement; no document text."""

    schema_version: Literal["pending-route-state.v7"] = "pending-route-state.v7"
    root_query_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    attachment_requirement_id: ContractId
    shipment_requirement_id: ContractId
    attachment_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    attachment_delivery_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    runtime_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorization_revision: int = Field(ge=0)

    @model_validator(mode="after")
    def _only_one_missing_order(self):
        if (
            self.attachment_requirement_id == self.shipment_requirement_id
            or self.unresolved_goal_types != ("business.order_shipments",)
            or self.missing_requirements != ("business_identifier",)
            or not self.scope_intent.requested_resource_refs.attachment_refs
            or self.authorized_scope_grant_ref is not None
        ):
            raise ValueError("MIXED_TASK_PENDING_INVALID")
        return self


class PendingGoalStateV1(ContractModel):
    """One Goal's safe clarification state; no raw query or result payload."""

    goal_id: ContractId
    requirement_id: ContractId
    candidate_id: ContractId
    ordinal: int = Field(ge=1, le=32)
    requirement_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    analysis_version: Literal["analysis-binding.v1"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    goal_type: NonEmptyStr
    status: Literal["ready", "needs_clarification", "blocked"]
    missing_requirements: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    resolved_slot_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    inherited_constraint_origins: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple, max_length=32
    )
    depends_on_goal_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)

    @field_validator(
        "missing_requirements",
        "resolved_slot_refs",
        "inherited_constraint_origins",
        "depends_on_goal_ids",
    )
    @classmethod
    def _sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if tuple(sorted(set(value))) != value:
            raise ValueError("pending goal set fields must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _status_matches_missing(self) -> "PendingGoalStateV1":
        if (self.status == "needs_clarification") != bool(self.missing_requirements):
            raise ValueError("only a goal needing clarification may carry missing requirements")
        return self


class PendingUnmappedRequirementV1(ContractModel):
    """Non-executable requirement identity retained across clarification."""

    candidate_id: ContractId
    ordinal: int = Field(ge=1, le=32)
    requirement_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    safe_reason_code: Literal[
        "UNREGISTERED_GOAL",
        "CAPABILITY_NOT_AVAILABLE",
        "CANCELLED_BY_USER",
        "SEMANTIC_UNCERTAIN",
    ]
    depends_on_candidate_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=16)


class PendingRouteStateV2(PendingRouteState):
    """Versioned instance state in the same actor/session-bound JSON store."""

    schema_version: Literal[PENDING_ROUTE_STATE_V2_SCHEMA_VERSION] = (
        PENDING_ROUTE_STATE_V2_SCHEMA_VERSION
    )
    query_envelope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    auth_session_id: ContractId
    identity_version: NonEmptyStr
    actor_role: NonEmptyStr
    release_id: ContractId
    configuration_version: NonEmptyStr
    goal_registry_version: NonEmptyStr
    capability_registry_version: NonEmptyStr
    standard_business_model_version: NonEmptyStr
    source_binding_version: NonEmptyStr
    data_profile_version: NonEmptyStr
    authorization_revision: int = Field(ge=0)
    authorization_grant_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    metric_choice_hash: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda v: v is None
    )
    proposal_binding_hash: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda v: v is None
    )
    goal_states: tuple[PendingGoalStateV1, ...] = Field(min_length=1, max_length=32)
    unmapped_requirements: tuple[PendingUnmappedRequirementV1, ...] = Field(
        default_factory=tuple, max_length=32
    )

    @model_validator(mode="after")
    def _instance_state_is_not_a_type_projection(self) -> "PendingRouteStateV2":
        if self.metric_choice_hash and (
            self.proposal_binding_hash or self.missing_requirements != ("objective",)
        ):
            raise ValueError("LF_METRIC_CHOICE_INVALID")
        if (self.proposal_binding_hash or self.metric_choice_hash) and (
            type(self) is not PendingRouteStateV2
            or len(self.goal_states) != 1
            or self.goal_states[0].analysis_version is None
            or self.goal_states[0].goal_type != "business.descriptive_analysis"
            or self.goal_states[0].status != "needs_clarification"
            or self.unmapped_requirements
            or self.attempt != 1
            or self.route_plan_revision != 1
        ):
            raise ValueError("LF_ANALYTICS_PROPOSAL_INVALID")
        if self.unresolved_goal_types or self.resolved_slot_refs or self.authorized_scope_grant_ref:
            raise ValueError("v2 cannot reuse v1 type-level pending projections")
        ids = [item.goal_id for item in self.goal_states]
        requirements = [item.requirement_id for item in self.goal_states]
        candidates = [
            item.candidate_id for item in (*self.goal_states, *self.unmapped_requirements)
        ]
        if (
            len(ids) != len(set(ids))
            or len(requirements) != len(set(requirements))
            or len(candidates) != len(set(candidates))
        ):
            raise ValueError("pending goal, requirement and candidate ids must be unique")
        combined = sorted(
            (*self.goal_states, *self.unmapped_requirements), key=lambda item: item.ordinal
        )
        if len(combined) > 32 or [item.ordinal for item in combined] != list(
            range(1, len(combined) + 1)
        ):
            raise ValueError("pending requirement ordinals must be contiguous")
        expected = tuple(
            sorted({missing for item in self.goal_states for missing in item.missing_requirements})
        )
        if expected != self.missing_requirements:
            raise ValueError("request missing requirements must equal per-goal union")
        if not expected:
            raise ValueError("v2 pending state requires at least one clarification")
        known = set(ids)
        order = {goal_id: index for index, goal_id in enumerate(ids)}
        for item in self.goal_states:
            if any(
                dep not in known or order[dep] >= order[item.goal_id]
                for dep in item.depends_on_goal_ids
            ):
                raise ValueError("pending goal dependencies must precede the dependent")
        by_id = {item.goal_id: item for item in self.goal_states}
        for item in self.goal_states:
            expected_status = (
                "needs_clarification"
                if item.missing_requirements
                else "blocked"
                if any(
                    by_id[dependency].status != "ready" for dependency in item.depends_on_goal_ids
                )
                else "ready"
            )
            if item.status != expected_status:
                raise ValueError("pending goal status must follow dependency readiness")
        if any(item.status == "ready" for item in self.goal_states) and not (
            self.authorization_grant_hash or getattr(self, "authorization_ceiling_grant_ref", None)
        ):
            raise ValueError("ready goal requires a current authorization grant hash")
        return self


class PendingRouteStateV6(PendingRouteStateV2):
    """Knowledge subject intent, not a document identity or executable Grant."""

    schema_version: Literal["pending-route-state.v6"] = "pending-route-state.v6"
    subject_context_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    subject_proof_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    clarification_target_goal_id: ContractId
    clarification_target_subject_id: ContractId

    @model_validator(mode="after")
    def _subject_target_is_closed(self):
        targets = [
            item for item in self.goal_states if item.goal_id == self.clarification_target_goal_id
        ]
        if (
            len(targets) != 1
            or targets[0].goal_type != "knowledge.question_answer"
            or targets[0].missing_requirements != ("subject_identity",)
            or self.authorization_grant_hash is None
        ):
            raise ValueError("subject clarification target invalid")
        return self


class PendingRouteStateV3(PendingRouteStateV2):
    """Non-executable document-identity clarification under an ACL ceiling."""

    schema_version: Literal[PENDING_ROUTE_STATE_V3_SCHEMA_VERSION] = (
        PENDING_ROUTE_STATE_V3_SCHEMA_VERSION
    )
    authorization_ceiling_grant_ref: AuthorizedScopeGrantRef
    document_identity_proof_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    knowledge_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    clarification_target_goal_id: ContractId
    clarification_target_requirement_id: ContractId

    @model_validator(mode="after")
    def _unbound_document_is_not_an_execution_grant(self) -> "PendingRouteStateV3":
        target = next(
            (
                item
                for item in self.goal_states
                if item.goal_id == self.clarification_target_goal_id
            ),
            None,
        )
        if (
            self.authorization_grant_hash is not None
            or self.authorization_ceiling_grant_ref.grant_version
            == AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION
            or self.authorization_ceiling_grant_ref.authorization_revision
            != self.authorization_revision
            or self.expires_at > self.authorization_ceiling_grant_ref.expires_at
            or (
                self.authorization_ceiling_grant_ref.authorization_revalidate_at is not None
                and self.expires_at
                > self.authorization_ceiling_grant_ref.authorization_revalidate_at
            )
            or target is None
            or target.requirement_id != self.clarification_target_requirement_id
            or target.status != "needs_clarification"
            or "document_identity" not in target.missing_requirements
        ):
            raise ValueError("document clarification requires one unbound target")
        return self


def hash_authorized_document_id(
    kind: Literal["kb_id", "document_id", "release_id", "revision_id"], value: str
) -> str:
    """Domain-separated ID hash; the pending state never stores raw document IDs."""

    return canonical_sha256({"kind": kind, "value": value})


class PendingDocumentIdentityDigestV1(ContractModel):
    """One server-verified Goal-to-document identity, without title or body."""

    schema_version: Literal["pending-document-identity-digest.v1"] = (
        "pending-document-identity-digest.v1"
    )
    goal_id: ContractId
    requirement_id: ContractId
    candidate_id: ContractId
    kb_id_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    document_id_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    release_id_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    revision_id_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    matched_name_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class PendingRouteStateV4(PendingRouteStateV3):
    """Versioned non-executable document state with initial bound identities."""

    schema_version: Literal[PENDING_ROUTE_STATE_V4_SCHEMA_VERSION] = (
        PENDING_ROUTE_STATE_V4_SCHEMA_VERSION
    )
    authorization_scope_seal: AuthorizationScopeSealV1
    confirmed_document_identities: tuple[PendingDocumentIdentityDigestV1, ...] = Field(
        default_factory=tuple, max_length=32
    )

    @model_validator(mode="after")
    def _confirmed_documents_match_goals(self) -> "PendingRouteStateV4":
        if self.authorization_scope_seal.original_grant_ref != self.authorization_ceiling_grant_ref:
            raise ValueError("document identity scope seal does not match authorization ceiling")
        expected = [
            goal
            for goal in self.goal_states
            if goal.goal_type == "knowledge.question_answer"
            and "document_identity" not in goal.missing_requirements
        ]
        if [item.goal_id for item in self.confirmed_document_identities] != [
            goal.goal_id for goal in expected
        ]:
            raise ValueError("confirmed document identity set must match bound knowledge goals")
        for item, goal in zip(self.confirmed_document_identities, expected):
            if item.candidate_id != goal.candidate_id or item.requirement_id != goal.requirement_id:
                raise ValueError("confirmed document identity does not match goal lineage")
        return self


class PendingDocumentSubjectStateV1(ContractModel):
    """One original subject and its optional verified document identity."""

    goal_id: ContractId
    requirement_id: ContractId
    candidate_id: ContractId
    subject_id: ContractId
    subject_ordinal: int = Field(ge=1, le=16)
    confirmed_identity: PendingDocumentIdentityDigestV1 | None = None
    reply_source_request_id: ContractId | None = None
    reply_source_envelope_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    reply_source_query_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _identity_matches_subject_goal(self) -> "PendingDocumentSubjectStateV1":
        identity = self.confirmed_identity
        if identity is not None and (
            identity.goal_id,
            identity.requirement_id,
            identity.candidate_id,
        ) != (self.goal_id, self.requirement_id, self.candidate_id):
            raise ValueError("confirmed document subject identity does not match its goal")
        origins = (
            self.reply_source_request_id,
            self.reply_source_envelope_hash,
            self.reply_source_query_hash,
        )
        if any(value is not None for value in origins) and (
            identity is None or any(value is None for value in origins)
        ):
            raise ValueError("reply source requires one confirmed identity and complete hashes")
        return self


class PendingRouteStateV5(PendingRouteStateV3):
    """Non-executable, per-subject document clarification; V4 remains unchanged."""

    schema_version: Literal[PENDING_ROUTE_STATE_V5_SCHEMA_VERSION] = (
        PENDING_ROUTE_STATE_V5_SCHEMA_VERSION
    )
    max_attempts: int = Field(ge=1, le=16)
    authorization_scope_seal: AuthorizationScopeSealV1
    document_subject_states: tuple[PendingDocumentSubjectStateV1, ...] = Field(
        min_length=1,
        max_length=128,
    )
    clarification_target_subject_id: ContractId

    @model_validator(mode="after")
    def _subjects_match_goals_and_target(self) -> "PendingRouteStateV5":
        if (
            self.authorization_scope_seal.original_grant_ref != self.authorization_ceiling_grant_ref
            or self.attempt > self.max_attempts
        ):
            raise ValueError("document subject scope or attempt is invalid")
        goals = {item.goal_id: item for item in self.goal_states}
        ordered = sorted(
            self.document_subject_states,
            key=lambda item: (
                goals[item.goal_id].ordinal if item.goal_id in goals else 33,
                item.subject_ordinal,
            ),
        )
        if tuple(ordered) != self.document_subject_states:
            raise ValueError("document subjects must follow goal and subject order")
        by_goal: dict[str, list[PendingDocumentSubjectStateV1]] = {}
        for subject in self.document_subject_states:
            goal = goals.get(subject.goal_id)
            if (
                goal is None
                or goal.goal_type != "knowledge.question_answer"
                or (subject.candidate_id, subject.requirement_id)
                != (goal.candidate_id, goal.requirement_id)
            ):
                raise ValueError("document subject does not match a knowledge goal")
            by_goal.setdefault(subject.goal_id, []).append(subject)
        if set(by_goal) != {
            item.goal_id
            for item in self.goal_states
            if item.goal_type == "knowledge.question_answer"
        }:
            raise ValueError("document subject set must cover knowledge goals")
        for goal_id, subjects in by_goal.items():
            if (
                [item.subject_ordinal for item in subjects] != list(range(1, len(subjects) + 1))
                or len({item.subject_id for item in subjects}) != len(subjects)
                or bool(any(item.confirmed_identity is None for item in subjects))
                != ("document_identity" in goals[goal_id].missing_requirements)
            ):
                raise ValueError("document subject state is incomplete or duplicated")
            confirmed = [
                item.confirmed_identity for item in subjects if item.confirmed_identity is not None
            ]
            if len({(item.kb_id_sha256, item.document_id_sha256) for item in confirmed}) != len(
                confirmed
            ):
                raise ValueError("document subjects cannot share one document in a goal")
        missing = [item for item in self.document_subject_states if item.confirmed_identity is None]
        if len(missing) > self.max_attempts - self.attempt + 1:
            raise ValueError("document subjects exceed remaining clarification attempts")
        reply_request_ids = [
            item.reply_source_request_id
            for item in self.document_subject_states
            if item.reply_source_request_id is not None
        ]
        if (
            len(reply_request_ids) != len(set(reply_request_ids))
            or self.original_request_id in reply_request_ids
            or len(reply_request_ids) != self.attempt - 1
            or reply_request_ids
            and reply_request_ids[-1] != self.current_request_id
        ):
            raise ValueError("document replies must match the clarification chain")
        if not missing or (
            missing[0].goal_id,
            missing[0].requirement_id,
            missing[0].subject_id,
        ) != (
            self.clarification_target_goal_id,
            self.clarification_target_requirement_id,
            self.clarification_target_subject_id,
        ):
            raise ValueError("document clarification target must be the first missing subject")
        return self


class PendingRouteStateConflict(RuntimeError):
    """A concurrent writer changed an immutable pending-state revision."""


class PendingRouteStateUnavailable(LookupError):
    """State is absent, expired, terminal or outside the caller boundary."""


class PendingRouteStateStore(Protocol):
    def rotate_resume_token(
        self,
        state: PendingRouteStateV2,
        *,
        expected_state_hash: str,
        new_token_hash: str,
        now: datetime,
    ) -> PendingRouteStateV2: ...

    def create(self, state: PendingRouteState) -> PendingRouteState: ...

    def find_open(
        self, *, actor_id: str, session_id: str, now: datetime
    ) -> PendingRouteState | None: ...

    def get_for_resume(
        self,
        *,
        pending_state_id: str,
        actor_id: str,
        session_id: str,
        now: datetime,
    ) -> PendingRouteState: ...

    def supersede(
        self,
        previous: PendingRouteState,
        successor: PendingRouteState,
        *,
        expected_state_hash: str,
    ) -> PendingRouteState: ...

    def mark_terminal(
        self,
        state: PendingRouteState,
        *,
        status: Literal["closed", "expired"],
        expected_state_hash: str,
        closed_at: datetime,
        preserve_execution_results: bool = False,
    ) -> None: ...


def hash_resume_token(token: str) -> str:
    normalized = str(token or "").strip()
    if len(normalized) < 24 or len(normalized) > 512:
        # Return a fixed digest shape so callers never learn whether a state
        # exists from token parsing differences.
        normalized = "invalid-resume-token"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
