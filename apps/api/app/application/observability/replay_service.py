"""Application boundary for encrypted replay capture and restricted reads."""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from app.domain.observability.replay import (
    ReplayAccessAuditRecord,
    ReplayAccessDenied,
    ReplayAccessOutcome,
    ReplayAuditUnavailable,
    ReplayCaptureInput,
    ReplayExpired,
    ReplayIntegrityError,
    ReplayKeyUnavailable,
    ReplayNotFound,
    ReplayProjectionPolicy,
    ReplayProjector,
    ReplayReadPrincipal,
    ReplayReadRequest,
    ReplaySnapshot,
    ReplaySnapshotMetadata,
    ReplayStore,
    ReplayWriteRequest,
)


@dataclass(frozen=True, slots=True)
class ReplayCaptureContext:
    actor_id: str
    workspace_id: str
    policy: ReplayProjectionPolicy


class ReplayCaptureService:
    def __init__(self, store: ReplayStore, *, retention_days: int = 7) -> None:
        self._store = store
        self._retention_days = retention_days

    def capture(
        self,
        source: ReplayCaptureInput,
        *,
        request_id: str,
        trace_id: str,
        context: ReplayCaptureContext,
    ) -> ReplaySnapshotMetadata:
        payload = ReplayProjector.project(source, policy=context.policy)
        return self._store.write(
            ReplayWriteRequest(
                request_id=request_id,
                trace_id=trace_id,
                actor_id=context.actor_id,
                workspace_id=context.workspace_id,
                payload=payload,
                retention_days=self._retention_days,
            )
        )


class ReplayAccessService:
    """No HTTP route: trusted admin tooling may call this capability boundary."""

    _CAPABILITY = "restricted_replay.read"

    def __init__(self, store: ReplayStore) -> None:
        self._store = store

    def read(
        self,
        request: ReplayReadRequest,
        *,
        principal: ReplayReadPrincipal,
    ) -> ReplaySnapshot:
        if self._CAPABILITY not in principal.capabilities:
            self._audit(
                request,
                principal=principal,
                outcome="denied",
                reason_code="CAPABILITY_DENIED",
            )
            raise ReplayAccessDenied("restricted replay read capability is required")
        try:
            snapshot = self._store.read(request.snapshot_ref)
        except ReplayNotFound:
            self._audit(request, principal=principal, outcome="error", reason_code="NOT_FOUND")
            raise
        except ReplayExpired:
            self._audit(request, principal=principal, outcome="error", reason_code="EXPIRED")
            raise
        except ReplayKeyUnavailable:
            self._audit(
                request,
                principal=principal,
                outcome="error",
                reason_code="KEY_UNAVAILABLE",
            )
            raise
        except ReplayIntegrityError:
            self._audit(
                request,
                principal=principal,
                outcome="error",
                reason_code="INTEGRITY_FAILED",
            )
            raise
        self._audit(request, principal=principal, outcome="allowed", reason_code="READ_ALLOWED")
        return snapshot

    def _audit(
        self,
        request: ReplayReadRequest,
        *,
        principal: ReplayReadPrincipal,
        outcome: ReplayAccessOutcome,
        reason_code: str,
    ) -> None:
        record = ReplayAccessAuditRecord.create(
            audit_id=f"replay-audit:{secrets.token_hex(16)}",
            snapshot_ref=request.snapshot_ref,
            actor_id=principal.actor_id,
            purpose=request.purpose,
            outcome=outcome,
            reason_code=reason_code,
        )
        try:
            self._store.record_access(record)
        except Exception as exc:
            raise ReplayAuditUnavailable("restricted replay access audit failed") from exc
