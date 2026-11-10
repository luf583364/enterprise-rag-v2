from __future__ import annotations

import asyncio
import base64
from pathlib import Path

from sqlalchemy import func, select

from app.application.conversation.chat_service import run_chat_stream
from app.application.observability.replay_service import ReplayCaptureContext, ReplayCaptureService
from app.core import config
from app.domain.observability.replay import ReplayProjectionPolicy
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_replay_store import SqliteReplayStore
from app.infrastructure.persistence.tables import RestrictedReplaySnapshotRow
from app.schemas.chat import ChatRequest, ChatTurn


def test_live_query_routing_capture_writes_authorized_snapshot_and_safe_lineage(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("FF_V2_TRACE_LINEAGE", "true")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "false")
    monkeypatch.setenv("FF_V2_CONVERSATION_MEMORY_ACTIONS", "false")
    config.get_settings.cache_clear()
    store, sessions = _store(tmp_path)
    sink = _Sink()
    events = []

    async def collect() -> None:
        async for event in run_chat_stream(
            ChatRequest(
                message="继续分析经营情况",
                history=[ChatTurn(role="user", content="先分析收入")],
                workspace_mode="knowledge",
            ),
            observability_sink=sink,
            role="admin",
            replay_capture_service=ReplayCaptureService(store, retention_days=7),
            replay_capture_context=ReplayCaptureContext(
                actor_id="admin-1",
                workspace_id="knowledge",
                policy=ReplayProjectionPolicy(visible_fields={"query", "history"}),
            ),
        ):
            events.append(event)

    asyncio.run(collect())

    with sessions() as session:
        row = session.scalar(select(RestrictedReplaySnapshotRow))
    assert row is not None
    assert row.request_id == row.trace_id
    snapshot = store.read(row.snapshot_ref)
    assert snapshot.payload.effective_query
    # Runtime stores the top-level selector result, not the full client transcript.
    assert snapshot.payload.selected_history == []
    replay_span = next(span for span in sink.spans if span.name == "replay.snapshot.created")
    assert replay_span.trace_id == row.trace_id
    assert replay_span.attributes == {
        "schema": "replay_snapshot",
        "version": 4,
        "hash": row.content_hash,
        "ref": row.snapshot_ref,
        "count": 7,
        "reason": "RESTRICTED_REPLAY_CAPTURED",
    }
    serialized = str(replay_span.model_dump(mode="json"))
    assert "继续分析经营情况" not in serialized
    assert "先分析收入" not in serialized


def test_disabled_path_writes_no_snapshot_and_chat_still_completes(tmp_path: Path) -> None:
    _store_instance, sessions = _store(tmp_path)
    events = []

    async def collect() -> None:
        async for event in run_chat_stream(ChatRequest(message="产品介绍")):
            events.append(event)

    asyncio.run(collect())

    with sessions() as session:
        count = session.scalar(select(func.count()).select_from(RestrictedReplaySnapshotRow))
    assert count == 0
    assert events[-1].type.value == "done"


def _store(tmp_path: Path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'runtime.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    key = base64.b64encode(b"r" * 32).decode("ascii")
    return SqliteReplayStore(sessions, _Secrets(key)), sessions


class _Secrets:
    def __init__(self, value: str) -> None:
        self._value = value

    def get(self, name: str) -> str | None:
        assert name == "REPLAY_ENCRYPTION_KEY"
        return self._value


class _Sink:
    def __init__(self) -> None:
        self.queries = []
        self.audits = []
        self.spans = []

    def record_query(self, record) -> None:
        self.queries.append(record)

    def record_audit(self, record) -> None:
        self.audits.append(record)

    def record_span(self, record) -> None:
        self.spans.append(record)
