from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.domain.observability.replay import (
    ReplayExpired,
    ReplayIntegrityError,
    ReplayKeyUnavailable,
    ReplayProjector,
    ReplayProjectionPolicy,
    ReplayCaptureInput,
    ReplayTurn,
    ReplayWriteRequest,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_replay_store import SqliteReplayStore
from app.infrastructure.persistence.tables import RestrictedReplaySnapshotRow

_NOW = datetime(2026, 7, 20, 8, 0, tzinfo=UTC)
_QUERY = "查询客户 甲公司的经营情况"
_HISTORY = "上一轮客户敏感上下文"


def test_replay_database_contains_no_plaintext_query_or_history(tmp_path: Path) -> None:
    store, _sessions, db_path = _store(tmp_path, key=_key(b"a" * 32))

    metadata = store.write(_write_request())

    raw_database = db_path.read_bytes()
    assert _QUERY.encode("utf-8") not in raw_database
    assert _HISTORY.encode("utf-8") not in raw_database
    restored = store.read(metadata.snapshot_ref)
    assert restored.payload.effective_query == _QUERY
    assert restored.payload.selected_history[0].content == _HISTORY
    assert restored.metadata.classification == "restricted"
    assert restored.metadata.content_hash.startswith("sha256:")


def test_ciphertext_or_hash_tampering_is_detected(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path, key=_key(b"b" * 32))
    metadata = store.write(_write_request())

    with sessions.begin() as session:
        row = session.get(RestrictedReplaySnapshotRow, metadata.snapshot_ref)
        assert row is not None
        row.ciphertext = bytes(row.ciphertext[:-1]) + bytes([row.ciphertext[-1] ^ 1])

    with pytest.raises(ReplayIntegrityError, match="hash mismatch"):
        store.read(metadata.snapshot_ref)

    metadata = store.write(_write_request(request_id="request-aad"))
    with sessions.begin() as session:
        row = session.get(RestrictedReplaySnapshotRow, metadata.snapshot_ref)
        assert row is not None
        row.actor_id = "actor-tampered"

    with pytest.raises(ReplayIntegrityError, match="authentication tag"):
        store.read(metadata.snapshot_ref)

    metadata = store.write(_write_request(request_id="request-hash"))
    with sessions.begin() as session:
        row = session.get(RestrictedReplaySnapshotRow, metadata.snapshot_ref)
        assert row is not None
        row.content_hash = "sha256:" + "f" * 64

    with pytest.raises(ReplayIntegrityError, match="hash mismatch"):
        store.read(metadata.snapshot_ref)


def test_wrong_or_missing_key_fails_closed_without_plaintext_fallback(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path, key=_key(b"c" * 32))
    metadata = store.write(_write_request())

    wrong_key = SqliteReplayStore(sessions, _Secrets(_key(b"d" * 32)), clock=lambda: _NOW)
    with pytest.raises(ReplayIntegrityError, match="authentication tag"):
        wrong_key.read(metadata.snapshot_ref)

    missing_key = SqliteReplayStore(sessions, _Secrets(None), clock=lambda: _NOW)
    with pytest.raises(ReplayKeyUnavailable, match="not configured"):
        missing_key.read(metadata.snapshot_ref)
    with pytest.raises(ReplayKeyUnavailable, match="not configured"):
        missing_key.write(_write_request(request_id="request-missing"))

    invalid_key = SqliteReplayStore(sessions, _Secrets("not-base64"), clock=lambda: _NOW)
    with pytest.raises(ReplayKeyUnavailable, match="valid base64"):
        invalid_key.write(_write_request(request_id="request-invalid"))


def test_expired_snapshot_is_unreadable_and_cleanup_is_bounded(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path, key=_key(b"e" * 32))
    expired = store.write(_write_request(retention_days=1))
    later = SqliteReplayStore(
        sessions,
        _Secrets(_key(b"e" * 32)),
        clock=lambda: _NOW + timedelta(days=2),
    )

    with pytest.raises(ReplayExpired):
        later.read(expired.snapshot_ref)
    assert later.purge_expired() == 1
    assert later.purge_expired() == 0


def test_replay_migration_roundtrip_is_additive(tmp_path: Path) -> None:
    db_path = tmp_path / "replay-migration.db"
    cfg = Config()
    cfg.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

    command.upgrade(cfg, "20260720_0014")
    assert "restricted_replay_snapshots" not in inspect(
        make_engine(f"sqlite:///{db_path.as_posix()}")
    ).get_table_names()
    command.upgrade(cfg, "head")
    head_tables = inspect(
        make_engine(f"sqlite:///{db_path.as_posix()}")
    ).get_table_names()
    assert "restricted_replay_snapshots" in head_tables
    assert "restricted_replay_access_audit" in head_tables
    command.downgrade(cfg, "20260720_0014")
    downgraded_tables = inspect(
        make_engine(f"sqlite:///{db_path.as_posix()}")
    ).get_table_names()
    assert "restricted_replay_snapshots" not in downgraded_tables
    assert "restricted_replay_access_audit" not in downgraded_tables


def _store(tmp_path: Path, *, key: str | None):
    db_path = tmp_path / "replay.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    return SqliteReplayStore(sessions, _Secrets(key), clock=lambda: _NOW), sessions, db_path


def _write_request(
    *, request_id: str = "request-1", retention_days: int = 7
) -> ReplayWriteRequest:
    capture = ReplayCaptureInput(
        effective_query=_QUERY,
        selected_history=[ReplayTurn(role="user", content=_HISTORY)],
        route_ref="analytics",
        context_packet_ref="context-packet-1",
        release_id="release-1",
    )
    payload = ReplayProjector.project(
        capture,
        policy=ReplayProjectionPolicy(visible_fields={"query", "history"}),
    )
    return ReplayWriteRequest(
        request_id=request_id,
        trace_id=request_id,
        actor_id="actor-1",
        workspace_id="workspace-1",
        payload=payload,
        retention_days=retention_days,
    )


def _key(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


class _Secrets:
    def __init__(self, value: str | None) -> None:
        self._value = value

    def get(self, name: str) -> str | None:
        assert name == "REPLAY_ENCRYPTION_KEY"
        return self._value
