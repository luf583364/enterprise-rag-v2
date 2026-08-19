"""Fail-closed retention planning for immutable knowledge-base Releases."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

KNOWLEDGE_BASE_RETENTION_PERIOD = timedelta(days=360)
DEFAULT_REQUEST_RETENTION_WINDOW = timedelta(hours=24)

RetentionResourceKind = Literal[
    "release",
    "content_version",
    "document_revision",
    "document_index",
    "table_fact_index",
    "profile_version",
    "profile_index",
]
GcArtifactKind = Literal["document_index", "table_fact_index"]
GcOutcome = Literal["collector_acknowledged", "already_acknowledged", "failed", "refused"]


class KnowledgeBaseRetentionError(ValueError):
    """Safe operator-facing retention failure."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class KnowledgeBaseRetentionDeadlineV1(ContractModel):
    resource_kind: RetentionResourceKind
    resource_id: ContractId
    baseline_at: datetime
    retain_until: datetime

    @field_validator("baseline_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime, info: object) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{getattr(info, 'field_name', 'timestamp')} must be timezone-aware")
        return value


class KnowledgeBaseGcArtifactTargetV1(ContractModel):
    resource_kind: GcArtifactKind
    resource_id: ContractId
    artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class KnowledgeBaseGcPlanV1(ContractModel):
    schema_version: Literal["knowledge-base-gc-plan.v1"] = "knowledge-base-gc-plan.v1"
    kb_id: ContractId
    release_id: ContractId
    release_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    observed_at: datetime
    request_retention_window_seconds: int = Field(ge=1)
    retention_deadlines: tuple[KnowledgeBaseRetentionDeadlineV1, ...]
    artifact_targets: tuple[KnowledgeBaseGcArtifactTargetV1, ...]
    blocker_codes: tuple[NonEmptyStr, ...] = ()

    @field_validator("observed_at")
    @classmethod
    def _observed_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _sets_are_canonical(self) -> "KnowledgeBaseGcPlanV1":
        deadlines = tuple(
            (item.resource_kind, item.resource_id) for item in self.retention_deadlines
        )
        targets = tuple((item.resource_kind, item.resource_id) for item in self.artifact_targets)
        if deadlines != tuple(sorted(set(deadlines))):
            raise ValueError("retention deadlines must be sorted and unique")
        if targets != tuple(sorted(set(targets))):
            raise ValueError("artifact targets must be sorted and unique")
        if self.blocker_codes != tuple(sorted(set(self.blocker_codes))):
            raise ValueError("blocker codes must be sorted and unique")
        return self

    @property
    def eligible(self) -> bool:
        return not self.blocker_codes

    @property
    def plan_hash(self) -> str:
        # observed_at is deliberately excluded: the same immutable lineage and
        # safety state has one reviewable hash across a dry-run and later execute.
        return canonical_sha256(
            {
                "schema_version": self.schema_version,
                "kb_id": self.kb_id,
                "release_id": self.release_id,
                "release_manifest_hash": self.release_manifest_hash,
                "request_retention_window_seconds": self.request_retention_window_seconds,
                "retention_deadlines": [
                    item.model_dump(mode="json") for item in self.retention_deadlines
                ],
                "artifact_targets": [
                    item.model_dump(mode="json") for item in self.artifact_targets
                ],
                "blocker_codes": list(self.blocker_codes),
            }
        )


class KnowledgeBaseGcExecutionV1(ContractModel):
    schema_version: Literal["knowledge-base-gc-execution.v1"] = "knowledge-base-gc-execution.v1"
    outcome: GcOutcome
    plan: KnowledgeBaseGcPlanV1
    audit_recorded: bool
    physical_deletion_performed: Literal[False] = False


class KnowledgeBaseGcCollectionReceiptV1(ContractModel):
    """Server-only v1 acknowledgement for one exact collector protocol call.

    Batch 7 does not ship the reservation/fence needed for hard deletion, so a
    v1 receipt is structurally forbidden from claiming a physical delete.
    """

    schema_version: Literal["knowledge-base-gc-collection-receipt.v1"] = (
        "knowledge-base-gc-collection-receipt.v1"
    )
    collector_id: ContractId
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_targets: tuple[KnowledgeBaseGcArtifactTargetV1, ...]
    physical_deletion_performed: Literal[False] = False


class RetentionArtifactCollector(Protocol):
    """Collect only exact derived artifacts; implementations must be idempotent.

    Revision, ContentVersion, Profile, Release, ActivationEvent, Citation, and
    audit lineage are never valid targets for this Port.
    """

    def collect(
        self,
        *,
        kb_id: str,
        release_id: str,
        plan_hash: str,
        artifact_targets: tuple[KnowledgeBaseGcArtifactTargetV1, ...],
    ) -> KnowledgeBaseGcCollectionReceiptV1: ...


class KnowledgeBaseGcAuthorizationV1(ContractModel):
    outcome: Literal["authorized", "already_acknowledged", "refused"]
    plan: KnowledgeBaseGcPlanV1
    audit_recorded: bool


class KnowledgeBaseRetentionStore(Protocol):
    def inspect(
        self,
        *,
        kb_id: str,
        release_id: str,
        now: datetime,
        request_retention_window: timedelta,
    ) -> KnowledgeBaseGcPlanV1: ...

    def authorize_collection(
        self,
        *,
        kb_id: str,
        release_id: str,
        expected_plan_hash: str,
        actor_id: str,
        reason: str,
        now: datetime,
        request_retention_window: timedelta,
        collector_available: bool,
    ) -> KnowledgeBaseGcAuthorizationV1: ...

    def record_collection_outcome(
        self,
        *,
        plan: KnowledgeBaseGcPlanV1,
        expected_plan_hash: str,
        actor_id: str,
        reason: str,
        now: datetime,
        succeeded: bool,
        failure_code: str | None,
    ) -> None: ...


class KnowledgeBaseRetentionService:
    """Plan GC and durably mark exact candidates; v1 never hard-deletes."""

    def __init__(
        self,
        store: KnowledgeBaseRetentionStore,
        *,
        clock: Callable[[], datetime] | None = None,
        request_retention_window: timedelta = DEFAULT_REQUEST_RETENTION_WINDOW,
        collector: RetentionArtifactCollector | None = None,
    ) -> None:
        if request_retention_window <= timedelta(0):
            raise ValueError("request_retention_window must be positive")
        self._store = store
        self._clock = clock or (lambda: datetime.now(UTC))
        self._request_retention_window = request_retention_window
        self._collector = collector

    def inspect(self, *, kb_id: str, release_id: str) -> KnowledgeBaseGcPlanV1:
        now = _aware_now(self._clock())
        _require_identifier(kb_id, "kb_id")
        _require_identifier(release_id, "release_id")
        return self._store.inspect(
            kb_id=kb_id,
            release_id=release_id,
            now=now,
            request_retention_window=self._request_retention_window,
        )

    def execute(
        self,
        *,
        kb_id: str,
        release_id: str,
        expected_plan_hash: str,
        actor_id: str,
        reason: str,
    ) -> KnowledgeBaseGcExecutionV1:
        now = _aware_now(self._clock())
        _require_identifier(kb_id, "kb_id")
        _require_identifier(release_id, "release_id")
        _require_identifier(actor_id, "actor_id")
        if len(expected_plan_hash) != 64 or any(
            character not in "0123456789abcdef" for character in expected_plan_hash
        ):
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_PLAN_HASH_INVALID")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 512:
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_REASON_INVALID")
        authorization = self._store.authorize_collection(
            kb_id=kb_id,
            release_id=release_id,
            expected_plan_hash=expected_plan_hash,
            actor_id=actor_id,
            reason=reason,
            now=now,
            request_retention_window=self._request_retention_window,
            collector_available=self._collector is not None,
        )
        if authorization.outcome == "refused":
            return _execution("refused", authorization.plan)
        if authorization.outcome == "already_acknowledged":
            return _execution("already_acknowledged", authorization.plan)
        collector = self._collector
        if collector is None:  # Store and service both fail closed if wiring changes.
            return _execution("refused", authorization.plan)
        try:
            receipt = collector.collect(
                kb_id=kb_id,
                release_id=release_id,
                plan_hash=authorization.plan.plan_hash,
                artifact_targets=authorization.plan.artifact_targets,
            )
            if (
                receipt.plan_hash != authorization.plan.plan_hash
                or receipt.artifact_targets != authorization.plan.artifact_targets
                or receipt.physical_deletion_performed is not False
            ):
                raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_RECEIPT_MISMATCH")
        except Exception:
            self._store.record_collection_outcome(
                plan=authorization.plan,
                expected_plan_hash=expected_plan_hash,
                actor_id=actor_id,
                reason=reason,
                now=now,
                succeeded=False,
                failure_code="KNOWLEDGE_BASE_GC_COLLECTOR_FAILED",
            )
            return _execution("failed", authorization.plan)
        self._store.record_collection_outcome(
            plan=authorization.plan,
            expected_plan_hash=expected_plan_hash,
            actor_id=actor_id,
            reason=reason,
            now=now,
            succeeded=True,
            failure_code=None,
        )
        return _execution("collector_acknowledged", authorization.plan)


def _aware_now(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_CLOCK_INVALID")
    return value


def _require_identifier(value: object, field_name: str) -> None:
    if (
        not isinstance(value, str)
        or not value.strip()
        or value != value.strip()
        or len(value) > 256
    ):
        raise KnowledgeBaseRetentionError(f"KNOWLEDGE_BASE_GC_{field_name.upper()}_INVALID")


def _execution(
    outcome: GcOutcome,
    plan: KnowledgeBaseGcPlanV1,
) -> KnowledgeBaseGcExecutionV1:
    return KnowledgeBaseGcExecutionV1(
        outcome=outcome,
        plan=plan,
        audit_recorded=True,
        physical_deletion_performed=False,
    )
