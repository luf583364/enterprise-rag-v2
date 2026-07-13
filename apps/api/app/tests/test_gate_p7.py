"""P7 gate: reliable Trace / Evidence / Audit.

Contract-pin tests stay executable. Acceptance tests below replace the original
2026-07-02 placeholder bodies with real flows that exercise the skeleton
docstrings in docs/decisions/p7_p11_execution_plan.md.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.application.container import get_container
from app.main import app

client = TestClient(app)
_API_KEY = "p7-test-key"


def _obs_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    from app.core import config

    config.get_settings.cache_clear()


# --- contract pins (keep green throughout) -----------------------------------


def test_evidence_route_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Marked 501 until P7-2 lands; 200/404 after, never a silent absence."""
    _obs_env(monkeypatch)
    response = client.get("/api/observability/evidence/no-such-request")
    assert response.status_code in {200, 404, 501}


def test_spans_route_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spans are optional enrichment: unknown request returns empty list, not
    404. 501 until P7-4 lands."""
    _obs_env(monkeypatch)
    response = client.get("/api/observability/spans/no-such-request")
    assert response.status_code in {200, 501}


def test_dbservice_without_outbox_unchanged(tmp_path: Path) -> None:
    """No outbox injected: audit is written directly to the sink exactly as
    before P7, so memory-backend environments and pre-P7 tests keep working."""
    from app.application.db_service import DbService
    from app.domain.db.executor import InMemorySqlExecutor
    from app.infrastructure.observability.jsonl_sink import JsonlSink

    sink = JsonlSink(tmp_path)
    DbService(InMemorySqlExecutor({}), observability_sink=sink).query("订单详情")
    audit = sink.read_audit()
    assert len(audit) == 1
    assert audit[0].outcome == "denied"


# --- acceptance spec ----------------------------------------------------------


def test_p7_1_outbox_write_before_return_and_drain(tmp_path: Path) -> None:
    """SqliteOutboxStore commits before return; delivery failures stay pending;
    a later drain delivers; restart sees durable delivered state."""
    from app.application.db_service import DbService
    from app.application.outbox_worker import drain
    from app.domain.db.executor import InMemorySqlExecutor
    from app.infrastructure.observability.jsonl_sink import JsonlSink
    from app.infrastructure.observability.outbox import SqliteOutboxStore
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory

    db_path = tmp_path / "state.db"
    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    outbox = SqliteOutboxStore(make_session_factory(engine))
    broken_sink = _BrokenSink()

    DbService(
        InMemorySqlExecutor({}),
        observability_sink=broken_sink,
        outbox=outbox,
    ).query("订单详情")

    pending = outbox.pending()
    assert len(pending) == 1
    assert pending[0]["kind"] == "audit"
    assert pending[0]["payload"]["outcome"] == "denied"

    assert drain(outbox, broken_sink) == 0
    failed = outbox.pending()
    assert len(failed) == 1
    assert failed[0]["attempts"] >= 1
    assert failed[0]["last_error"]

    working_sink = JsonlSink(tmp_path / "logs")
    assert drain(outbox, working_sink) == 1
    assert len(working_sink.read_audit()) == 1
    assert outbox.pending() == []

    restarted = SqliteOutboxStore(make_session_factory(make_engine(f"sqlite:///{db_path}")))
    assert restarted.pending() == []
    assert drain(restarted, working_sink) == 0


def test_p7_2_evidence_saved_and_served(tmp_path: Path) -> None:
    """Doc-route chat persists a CitationItem-shaped evidence pack, hashes are
    recomputable from helper functions, API serves 200/404, and no-store chat
    degrades without error."""
    from app.application.chat_service import run_chat
    from app.infrastructure.observability.evidence_store import (
        SqliteEvidenceStore,
        content_hash,
        result_hash,
    )
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.schemas.chat import ChatRequest

    engine = make_engine(f"sqlite:///{tmp_path / 'state.db'}")
    init_db(engine)
    store = SqliteEvidenceStore(make_session_factory(engine))

    response = asyncio.run(
        run_chat(
            ChatRequest(message="tell me carbon specs", kb_id="kb1", stream=False),
            answer_service=_DocAnswerService(),
            evidence_store=store,
            release_id="rel-p7",
        )
    )

    pack = store.get(response.request_id)
    assert pack is not None
    assert pack["release_id"] == "rel-p7"
    assert pack["kb_id"] == "kb1"
    assert pack["items"]
    assert {"citation_id", "source_type", "preview_text"} <= set(pack["items"][0])
    assert not re.search(r"[A-Za-z]:\\|/(home|Users|var|tmp|mnt|data)/", json.dumps(pack))
    previews = [str(item.get("preview_text") or "") for item in pack["items"]]
    assert pack["content_hash"] == content_hash(previews)
    assert pack["result_hash"] == result_hash(response.answer)

    _enable_observability_with_container(
        SimpleNamespace(observability_sink=None, evidence_store=store)
    )
    try:
        ok = client.get(
            f"/api/observability/evidence/{response.request_id}",
            headers={"X-API-Key": _API_KEY},
        )
        assert ok.status_code == 200
        assert ok.json()["content_hash"] == pack["content_hash"]
        missing = client.get(
            "/api/observability/evidence/no-such-request",
            headers={"X-API-Key": _API_KEY},
        )
        assert missing.status_code == 404
    finally:
        app.dependency_overrides.clear()

    no_store_response = asyncio.run(
        run_chat(
            ChatRequest(message="tell me carbon specs", kb_id="kb1", stream=False),
            answer_service=_DocAnswerService(),
        )
    )
    assert no_store_response.answer


def test_p7_3_core_restricted_split_and_retention(tmp_path: Path) -> None:
    """Non-admin reads redact restricted free text; admin API key sees full
    values. Retention removes old JSONL, delivered outbox, and evidence rows
    but never pending outbox rows."""
    from app.domain.observability.models import QueryLogRecord
    from app.infrastructure.observability.evidence_store import SqliteEvidenceStore
    from app.infrastructure.observability.jsonl_sink import JsonlSink
    from app.infrastructure.observability.outbox import SqliteOutboxStore
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory

    repo_root = Path(__file__).resolve().parents[4]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from scripts.maintenance.prune_observability import prune_jsonl_file, prune_sqlite

    sink = JsonlSink(tmp_path / "logs")
    sink.record_query(
        QueryLogRecord(
            request_id="rid-restricted",
            route="doc",
            query_type="unknown",
            latency_ms=1,
            answer_preview="full answer preview",
        )
    )
    db_path = tmp_path / "state.db"
    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteEvidenceStore(sessions)
    store.save(
        request_id="rid-restricted",
        release_id=None,
        kb_id="kb1",
        standalone_query="full standalone query",
        items=[
            {
                "citation_id": "c1",
                "source_type": "chunk",
                "preview_text": "full preview text",
            }
        ],
        answer_text="full answer preview",
    )

    _enable_observability_with_container(
        SimpleNamespace(observability_sink=sink, evidence_store=store)
    )
    try:
        core_list = client.get("/api/observability/queries").json()
        assert core_list[0]["answer_preview"] == "[restricted]"
        core_detail = client.get("/api/observability/queries/rid-restricted").json()
        assert core_detail["query"]["answer_preview"] == "[restricted]"
        core_evidence = client.get("/api/observability/evidence/rid-restricted").json()
        assert core_evidence["standalone_query"] == "[restricted]"
        assert core_evidence["items"][0]["preview_text"] == "[restricted]"

        headers = {"X-API-Key": _API_KEY}
        full_list = client.get("/api/observability/queries", headers=headers).json()
        assert full_list[0]["answer_preview"] == "full answer preview"
        full_evidence = client.get(
            "/api/observability/evidence/rid-restricted", headers=headers
        ).json()
        assert full_evidence["standalone_query"] == "full standalone query"
        assert full_evidence["items"][0]["preview_text"] == "full preview text"
    finally:
        app.dependency_overrides.clear()

    log_dir = tmp_path / "prune-logs"
    prune_sink = JsonlSink(log_dir)
    prune_sink.record_query(
        QueryLogRecord(
            request_id="old",
            ts="2020-01-01T00:00:00+00:00",
            route="chat",
            query_type="unknown",
            latency_ms=1,
        )
    )
    prune_sink.record_query(
        QueryLogRecord(
            request_id="fresh",
            ts="2026-07-03T00:00:00+00:00",
            route="chat",
            query_type="unknown",
            latency_ms=1,
        )
    )
    kept, removed = prune_jsonl_file(log_dir / "queries.jsonl", "2026-06-03T00:00:00+00:00")
    assert (kept, removed) == (1, 1)
    remaining = (log_dir / "queries.jsonl").read_text(encoding="utf-8")
    assert "fresh" in remaining
    assert "old" not in remaining

    outbox = SqliteOutboxStore(sessions)
    delivered = outbox.enqueue("audit", {"request_id": "delivered"})
    pending = outbox.enqueue("audit", {"request_id": "pending"})
    outbox.mark_delivered(delivered)
    with sessions() as session:
        from app.infrastructure.persistence.tables import EvidenceRow, OutboxRow

        session.get(OutboxRow, delivered).delivered_at = "2020-01-01T00:00:00+00:00"
        session.get(OutboxRow, pending).created_at = "2020-01-01T00:00:00+00:00"
        session.add(
            EvidenceRow(
                request_id="old-evidence",
                created_at="2020-01-01T00:00:00+00:00",
                items_json=[],
            )
        )
        session.commit()
    removed_counts = prune_sqlite(f"sqlite:///{db_path}", "2026-06-03T00:00:00+00:00")
    assert removed_counts == {"outbox_delivered_removed": 1, "evidence_removed": 1}
    assert [row["id"] for row in outbox.pending()] == [pending]


def test_p7_4_spans_recorded_at_stage_boundaries(tmp_path: Path) -> None:
    """run_chat records real execution-time SpanRecords, API serves them
    start-ordered, and NullSink remains a no-op degrade path."""
    from app.application.chat_service import run_chat
    from app.domain.observability.sink import NullSink
    from app.infrastructure.observability.jsonl_sink import JsonlSink
    from app.schemas.chat import ChatRequest

    sink = JsonlSink(tmp_path / "logs")
    message = "unique user text for span redaction"
    response = asyncio.run(
        run_chat(ChatRequest(message=message, stream=False), observability_sink=sink)
    )
    spans = sink.read_spans(response.request_id)
    assert len(spans) >= 3
    names = {span.name for span in spans}
    assert names <= {
        "chat.memory",
        "chat.context",
        "chat.route",
        "chat.retrieval",
        "chat.answer",
        "db.query",
    }
    assert {"chat.context", "chat.route"} <= names
    assert [span.start_ts for span in spans] == sorted(span.start_ts for span in spans)
    for span in spans:
        assert span.trace_id == response.request_id
        assert span.duration_ms >= 0
        assert span.end_ts >= span.start_ts
        assert message not in json.dumps(span.attributes, ensure_ascii=False)

    _enable_observability_with_container(
        SimpleNamespace(observability_sink=sink, evidence_store=None)
    )
    try:
        api_spans = client.get(f"/api/observability/spans/{response.request_id}").json()
        assert [item["name"] for item in api_spans] == [span.name for span in spans]
        assert client.get("/api/observability/spans/no-such-request").json() == []
    finally:
        app.dependency_overrides.clear()

    null_response = asyncio.run(
        run_chat(
            ChatRequest(message="complete question", stream=False), observability_sink=NullSink()
        )
    )
    assert null_response.answer


class _BrokenSink:
    def record_audit(self, _record) -> None:
        raise RuntimeError("forced sink failure")

    def record_query(self, _record) -> None:
        raise RuntimeError("forced sink failure")


class _DocAnswerService:
    def answer(self, query: str, kb_id: str, *, company: str | None = None):
        from app.application.answer_service import AnswerResult
        from app.domain.retrieval.evidence import EvidenceItem, EvidencePack

        item = EvidenceItem(
            text="Carbon fiber product spec preview for P7 evidence.",
            score=0.91,
            source_type="chunk",
            kb_id=kb_id,
            file_id="file-1",
            file_name="spec.txt",
            page=1,
            source_span="chars:0-48",
        )
        return AnswerResult(
            answer="Carbon fiber product spec preview for P7 evidence.",
            evidence=EvidencePack(query=query, items=[item], vector_hits=1),
            refused=False,
        )


def _enable_observability_with_container(container) -> None:
    from app.core.config import Settings, get_settings
    from app.core.flags import require_flag

    app.dependency_overrides[require_flag("observability")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=_API_KEY, admin_role="admin", _env_file=None
    )
