"""Typed contracts for permission-filtered restricted replay snapshots."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.query_routing.query_envelope import QueryEnvelope

REPLAY_SCHEMA_VERSION = 3
REPLAY_CLASSIFICATION = "restricted"
REPLAY_KEY_VERSION = "aes256-gcm-v1"

ReplayVisibleField = Literal[
    "query",
    "history",
    "query_envelope",
    "understanding_candidate",
]
ReplayAccessCapability = Literal["restricted_replay.read"]
ReplayAccessPurpose = Literal[
    "incident_investigation",
    "audit_review",
    "regression_analysis",
]
ReplayAccessOutcome = Literal["allowed", "denied", "error"]
_SAFE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"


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
    schema_version: Literal[1, 2, 3] = REPLAY_SCHEMA_VERSION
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
