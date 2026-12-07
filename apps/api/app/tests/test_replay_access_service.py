from __future__ import annotations

import base64
from pathlib import Path

import pytest
from sqlalchemy import select

from app.application.observability.replay_service import ReplayAccessService
from app.domain.observability.replay import (
    ReplayAccessDenied,
    ReplayAuditUnavailable,
    ReplayCaptureInput,
    ReplayKeyUnavailable,
    ReplayProjectionPolicy,
    ReplayProjector,
    ReplayReadPrincipal,
    ReplayReadRequest,
    ReplayWriteRequest,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_replay_store import SqliteReplayStore
from app.infrastructure.persistence.tables import RestrictedReplayAccessAuditRow


def test_read_requires_capability_and_audits_denied_attempt_without_decrypting(
    tmp_path: Path,
) -> None:
    store, sessions = _store(tmp_path, key=_key(b"a" * 32))
    metadata = store.write(_write_request())
    service = ReplayAccessService(_ReadGuardStore(store))

    with pytest.raises(ReplayAccessDenied):
        service.read(
            ReplayReadRequest(snapshot_ref=metadata.snapshot_ref, purpose="audit_review"),
            principal=ReplayReadPrincipal(actor_id="analyst-1"),
        )

    records = _audit_rows(sessions)
    assert [(row.actor_id, row.outcome, row.reason_code) for row in records] == [
        ("analyst-1", "denied", "CAPABILITY_DENIED")
    ]


def test_admin_or_auditor_capability_reads_and_commits_audit_before_disclosure(
    tmp_path: Path,
) -> None:
    store, sessions = _store(tmp_path, key=_key(b"b" * 32))
    metadata = store.write(_write_request())
    service = ReplayAccessService(store)

    snapshot = service.read(
        ReplayReadRequest(
            snapshot_ref=metadata.snapshot_ref,
            purpose="incident_investigation",
        ),
        principal=ReplayReadPrincipal(
            actor_id="admin-1",
            capabilities={"restricted_replay.read"},
        ),
    )

    assert snapshot.payload.effective_query == "经营分析"
    records = _audit_rows(sessions)
    assert [(row.purpose, row.outcome, row.reason_code) for row in records] == [
        ("incident_investigation", "allowed", "READ_ALLOWED")
    ]


def test_missing_key_read_fails_closed_and_is_audited(tmp_path: Path) -> None:
    writable, sessions = _store(tmp_path, key=_key(b"c" * 32))
    metadata = writable.write(_write_request())
    missing_key = SqliteReplayStore(sessions, _Secrets(None))
    service = ReplayAccessService(missing_key)

    with pytest.raises(ReplayKeyUnavailable):
        service.read(
            ReplayReadRequest(
                snapshot_ref=metadata.snapshot_ref,
                purpose="regression_analysis",
            ),
            principal=_reader("auditor-1"),
        )

    assert [(row.outcome, row.reason_code) for row in _audit_rows(sessions)] == [
        ("error", "KEY_UNAVAILABLE")
    ]


def test_audit_failure_never_returns_decrypted_payload(tmp_path: Path) -> None:
    store, _sessions = _store(tmp_path, key=_key(b"d" * 32))
    metadata = store.write(_write_request())
    service = ReplayAccessService(_FailingAuditStore(store))

    with pytest.raises(ReplayAuditUnavailable):
        service.read(
            ReplayReadRequest(snapshot_ref=metadata.snapshot_ref, purpose="audit_review"),
            principal=_reader("admin-1"),
        )


def _reader(actor_id: str) -> ReplayReadPrincipal:
    return ReplayReadPrincipal(
        actor_id=actor_id,
        capabilities={"restricted_replay.read"},
    )


def _write_request() -> ReplayWriteRequest:
    payload = ReplayProjector.project(
        ReplayCaptureInput(effective_query="经营分析", route_ref="analytics"),
        policy=ReplayProjectionPolicy(visible_fields={"query"}),
    )
    return ReplayWriteRequest(
        request_id="request-1",
        trace_id="request-1",
        actor_id="owner-1",
        workspace_id="knowledge",
        payload=payload,
    )


def _store(tmp_path: Path, *, key: str | None):
    engine = make_engine(f"sqlite:///{(tmp_path / 'access.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    return SqliteReplayStore(sessions, _Secrets(key)), sessions


def _audit_rows(sessions):
    with sessions() as session:
        return list(
            session.scalars(
                select(RestrictedReplayAccessAuditRow).order_by(
                    RestrictedReplayAccessAuditRow.created_at
                )
            )
        )


def _key(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


class _Secrets:
    def __init__(self, value: str | None) -> None:
        self._value = value

    def get(self, name: str) -> str | None:
        assert name == "REPLAY_ENCRYPTION_KEY"
        return self._value


class _ReadGuardStore:
    def __init__(self, delegate: SqliteReplayStore) -> None:
        self._delegate = delegate

    def read(self, snapshot_ref: str):
        raise AssertionError(f"unauthorized read attempted: {snapshot_ref}")

    def record_access(self, record) -> None:
        self._delegate.record_access(record)


class _FailingAuditStore:
    def __init__(self, delegate: SqliteReplayStore) -> None:
        self._delegate = delegate

    def read(self, snapshot_ref: str):
        return self._delegate.read(snapshot_ref)

    def record_access(self, record) -> None:
        raise OSError("audit disk unavailable")
