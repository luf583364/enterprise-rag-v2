"""Typed contracts for permission-filtered restricted replay snapshots."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.query_envelope import ContractId, NonEmptyStr

REPLAY_SCHEMA_VERSION = 4
REPLAY_CLASSIFICATION = "restricted"
REPLAY_KEY_VERSION = "aes256-gcm-v1"

ReplayVisibleField = Literal[
    "query",
    "history",
    "query_envelope",
    "understanding_candidate",
    "execution_evidence_control",
]
ReplayAccessCapability = Literal["restricted_replay.read"]
ReplayAccessPurpose = Literal[
    "incident_investigation",
    "audit_review",
    "regression_analysis",
]
ReplayAccessOutcome = Literal["allowed", "denied", "error"]
_SAFE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"
_HASH_PATTERN = r"^[0-9a-f]{64}$"


class ReplayAuthorizedScopeProjection(BaseModel):
    """Encrypted identifier-level scope for incident investigation only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: NonEmptyStr
    authorized_capability_ids: tuple[ContractId, ...] = ()
    authorized_source_ids: tuple[ContractId, ...] = ()
    authorized_entity_ids: tuple[ContractId, ...] = ()
    knowledge_base_ids: tuple[ContractId, ...] = ()
    document_ids: tuple[ContractId, ...] = ()
    attachment_refs: tuple[ContractId, ...] = ()
    row_policy_refs: tuple[ContractId, ...] = ()
    field_policy_refs: tuple[ContractId, ...] = ()

    @field_validator(
        "authorized_capability_ids",
        "authorized_source_ids",
        "authorized_entity_ids",
        "knowledge_base_ids",
        "document_ids",
        "attachment_refs",
        "row_policy_refs",
        "field_policy_refs",
    )
    @classmethod
    def _sets_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("restricted scope sets must be sorted and unique")
        return value


class ReplaySufficiencyDecisionRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: str = Field(pattern=_SAFE_ID_PATTERN)
    decision_hash: str = Field(pattern=_HASH_PATTERN)
    outcome: Literal[
        "sufficient", "delta_required", "stop_with_limitations", "refused"
    ]
    reason_codes: tuple[str, ...] = ()

    @field_validator("reason_codes")
    @classmethod
    def _reasons_are_safe_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)) or any(
            not item or len(item) > 128 or not item.replace("_", "").isalnum()
            for item in value
        ):
            raise ValueError("replay reason codes must be safe and unique")
        return value


class ExecutionEvidenceReplayControl(BaseModel):
    """No rows/full text/SQL; encrypted control proof for one AgentRun."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_ref: RequestRef
    plan_refs: tuple[PlanRef, ...] = Field(min_length=1, max_length=2)
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    authorized_scope: ReplayAuthorizedScopeProjection
    execution_batch_refs: tuple[ArtifactRef, ...] = Field(max_length=2)
    evidence_bundle_refs: tuple[ArtifactRef, ...] = Field(max_length=2)
    sufficiency_decisions: tuple[ReplaySufficiencyDecisionRef, ...] = Field(
        min_length=1,
        max_length=3,
    )
    delta_fingerprint: str | None = Field(default=None, pattern=_HASH_PATTERN)
    delta_status: Literal["ready", "stopped", "refused"] | None = None
    graph_ref: str | None = Field(default=None, pattern=_SAFE_ID_PATTERN)
    graph_hash: str | None = Field(default=None, pattern=_HASH_PATTERN)

    @model_validator(mode="after")
    def _control_lineage_is_closed(self) -> "ExecutionEvidenceReplayControl":
        first = self.plan_refs[0]
        if any(
            item.route_plan_id != first.route_plan_id
            or item.route_plan_revision != first.route_plan_revision
            or item.route_plan_hash != first.route_plan_hash
            or item.execution_plan_id != first.execution_plan_id
            for item in self.plan_refs
        ):
            raise ValueError("replay plan refs must share one plan lineage")
        revisions = tuple(item.execution_plan_revision for item in self.plan_refs)
        if revisions != tuple(range(revisions[0], revisions[0] + len(revisions))):
            raise ValueError("replay plan revisions must be ordered and adjacent")
        if (self.delta_fingerprint is None) != (self.delta_status is None):
            raise ValueError("Delta fingerprint and status must appear together")
        if (self.graph_ref is None) != (self.graph_hash is None):
            raise ValueError("graph ref and hash must appear together")
        for group in (self.execution_batch_refs, self.evidence_bundle_refs):
            identities = [
                (item.artifact_id, item.revision, item.artifact_hash) for item in group
            ]
            if len(identities) != len(set(identities)):
                raise ValueError("replay artifact refs must be unique")
        return self


class ReplayTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=32_000)


class ReplayCaptureInput(BaseModel):
    """Potential replay material before the caller's authorization projection.

    Customer/database rows intentionally have no field in this v1 contract.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_query: str = Field(min_length=1, max_length=32_000)
    selected_history: list[ReplayTurn] = Field(default_factory=list, max_length=100)
    route_ref: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_.-]{0,31}$")
    context_packet_ref: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$",
    )
    release_id: str | None = Field(default=None, pattern=_SAFE_ID_PATTERN)
    query_envelope: QueryEnvelope | None = None
    understanding_candidate: UnderstandingCandidate | None = None
    execution_evidence_control: ExecutionEvidenceReplayControl | None = None


class ReplayProjectionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    visible_fields: frozenset[ReplayVisibleField] = Field(default_factory=frozenset)
    max_history_turns: int = Field(default=20, ge=0, le=100)


class AuthorizedReplayPayload(BaseModel):
    """The only plaintext DTO accepted by the encrypted persistence boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_query: str | None = Field(default=None, max_length=32_000)
    selected_history: list[ReplayTurn] = Field(default_factory=list, max_length=100)
    route_ref: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_.-]{0,31}$")
    context_packet_ref: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$",
    )
    release_id: str | None = Field(default=None, pattern=_SAFE_ID_PATTERN)
    query_envelope: QueryEnvelope | None = None
    understanding_candidate: UnderstandingCandidate | None = None
    execution_evidence_control: ExecutionEvidenceReplayControl | None = None


class ReplayProjector:
    """Apply authorization before encryption; never filter decrypted data later."""

    @staticmethod
    def project(
        source: ReplayCaptureInput,
        *,
        policy: ReplayProjectionPolicy,
    ) -> AuthorizedReplayPayload:
        history = (
            source.selected_history[-policy.max_history_turns :]
            if "history" in policy.visible_fields and policy.max_history_turns > 0
            else []
        )
        return AuthorizedReplayPayload(
            effective_query=(
                source.effective_query if "query" in policy.visible_fields else None
            ),
            selected_history=history,
            route_ref=source.route_ref,
            context_packet_ref=source.context_packet_ref,
            release_id=source.release_id,
            query_envelope=(
                source.query_envelope
                if "query_envelope" in policy.visible_fields
                else None
            ),
            understanding_candidate=(
                source.understanding_candidate
                if "understanding_candidate" in policy.visible_fields
                else None
            ),
            execution_evidence_control=(
                source.execution_evidence_control
                if "execution_evidence_control" in policy.visible_fields
                else None
            ),
        )


class ReplayWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str = Field(pattern=_SAFE_ID_PATTERN)
    trace_id: str = Field(pattern=_SAFE_ID_PATTERN)
    actor_id: str = Field(pattern=_SAFE_ID_PATTERN)
    workspace_id: str = Field(pattern=_SAFE_ID_PATTERN)
    payload: AuthorizedReplayPayload
    retention_days: int = Field(default=7, ge=1, le=365)


class ReplaySnapshotMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_ref: str = Field(pattern=r"^replay:[0-9a-f]{32}$")
    request_id: str = Field(pattern=_SAFE_ID_PATTERN)
    trace_id: str = Field(pattern=_SAFE_ID_PATTERN)
    actor_id: str = Field(pattern=_SAFE_ID_PATTERN)
    workspace_id: str = Field(pattern=_SAFE_ID_PATTERN)
    schema_version: Literal[1, 2, 3, 4] = REPLAY_SCHEMA_VERSION
    classification: Literal["restricted"] = REPLAY_CLASSIFICATION
    key_version: Literal["aes256-gcm-v1"] = REPLAY_KEY_VERSION
    content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    release_id: str | None = Field(default=None, pattern=_SAFE_ID_PATTERN)
    created_at: str
    expires_at: str


class ReplaySnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    metadata: ReplaySnapshotMetadata
    payload: AuthorizedReplayPayload


class ReplayReadPrincipal(BaseModel):
    """Trusted server-side capability projection; never accept this from HTTP."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    actor_id: str = Field(pattern=_SAFE_ID_PATTERN)
    capabilities: frozenset[ReplayAccessCapability] = Field(default_factory=frozenset)


class ReplayReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_ref: str = Field(pattern=r"^replay:[0-9a-f]{32}$")
    purpose: ReplayAccessPurpose


class ReplayAccessAuditRecord(BaseModel):
    """Payload-free, durable audit record for every restricted read attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    audit_id: str = Field(pattern=r"^replay-audit:[0-9a-f]{32}$")
    snapshot_ref: str = Field(pattern=r"^replay:[0-9a-f]{32}$")
    actor_id: str = Field(pattern=_SAFE_ID_PATTERN)
    purpose: ReplayAccessPurpose
    outcome: ReplayAccessOutcome
    reason_code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")
    created_at: str

    @classmethod
    def create(
        cls,
        *,
        audit_id: str,
        snapshot_ref: str,
        actor_id: str,
        purpose: ReplayAccessPurpose,
        outcome: ReplayAccessOutcome,
        reason_code: str,
        created_at: datetime | None = None,
    ) -> "ReplayAccessAuditRecord":
        timestamp = created_at or datetime.now(UTC)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        return cls(
            audit_id=audit_id,
            snapshot_ref=snapshot_ref,
            actor_id=actor_id,
            purpose=purpose,
            outcome=outcome,
            reason_code=reason_code,
            created_at=timestamp.astimezone(UTC).isoformat(),
        )


@runtime_checkable
class ReplayStore(Protocol):
    def write(self, request: ReplayWriteRequest) -> ReplaySnapshotMetadata: ...

    def read(self, snapshot_ref: str) -> ReplaySnapshot: ...

    def record_access(self, record: ReplayAccessAuditRecord) -> None: ...


class ReplayKeyUnavailable(RuntimeError):
    pass


class ReplayIntegrityError(RuntimeError):
    pass


class ReplayNotFound(LookupError):
    pass


class ReplayExpired(LookupError):
    pass


class ReplayAccessDenied(PermissionError):
    pass


class ReplayAuditUnavailable(RuntimeError):
    pass
