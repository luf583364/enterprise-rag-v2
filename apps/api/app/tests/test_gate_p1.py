"""P1 gate — 知识库与问答链路稳定 (plan doc §P1). Same rules as test_gate_p0."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app

client = TestClient(app)


# --- contract pins ------------------------------------------------------------


def test_job_logs_contract_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_TABLE_FACTS", "true")
    from app.core import config

    config.get_settings.cache_clear()
    response = client.get("/api/documents/no-such-job/logs")
    assert response.status_code in {404, 501}


def test_sessions_contract_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_CHAT_API", "true")
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "false")
    from app.core import config

    config.get_settings.cache_clear()
    response = client.get("/api/sessions")
    assert response.status_code in {200, 501}


# --- acceptance spec ----------------------------------------------------------


def test_p1_1_async_upload_polls_to_ready(tmp_path) -> None:
    """POST /api/knowledge-bases/{kb}/documents with async_mode=true must
    return within ~1s with status in {uploaded, parsing} and progress < 100;
    polling GET /api/documents/{job_id} (TestClient runs BackgroundTasks after
    response, so a follow-up request suffices) must eventually show
    status=ready, progress=100; GET .../logs returns >= 3 stage lines
    (parsing/chunked/indexed at minimum). Use a small .txt fixture."""
    from app.application.bootstrap.container import Container, get_container
    from app.core.flags import require_flag
    from app.infrastructure.storage.file_store import FileStore

    container = Container()
    container.file_store = FileStore(tmp_path / "raw")
    container.kb_registry.create("kb1", "Gate KB")
    app.dependency_overrides[require_flag("table_facts")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    try:
        start = time.monotonic()
        response = client.post(
            "/api/knowledge-bases/kb1/documents",
            files={
                "file": (
                    "gate.txt",
                    b"async upload gate fixture text, long enough to chunk and index.",
                    "text/plain",
                )
            },
            data={"async_mode": "true"},
        )
        elapsed = time.monotonic() - start
        assert elapsed < 2.0, f"async upload must return fast, took {elapsed:.2f}s"
        assert response.status_code == 200
        body = response.json()
        assert body["status"] in {"uploaded", "parsing"}
        assert body["progress"] < 100
        job_id = body["job_id"]

        # TestClient drains BackgroundTasks before client.post() returns
        # control here, so a single follow-up GET already sees the terminal
        # state — see docstring above.
        polled = client.get(f"/api/documents/{job_id}")
        assert polled.status_code == 200
        polled_body = polled.json()
        assert polled_body["status"] == "ready"
        assert polled_body["progress"] == 100

        logs = client.get(f"/api/documents/{job_id}/logs")
        assert logs.status_code == 200
        log_lines = logs.json()
        assert len(log_lines) >= 3
        stages = {line["stage"] for line in log_lines}
        assert {"parsing", "chunked", "indexed"}.issubset(stages)
    finally:
        app.dependency_overrides.clear()


def test_p1_2_sessions_roundtrip(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With persistence_backend=sqlite: create dialogue + qa sessions, append
    two messages to one, rename, list filtered by type (pools must not mix),
    delete (204, messages gone), and verify rows survive a fresh session
    factory over the same DB file (restart contract)."""
    monkeypatch.setenv("FF_V2_CHAT_API", "true")
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "false")
    from app.core import config

    config.get_settings.cache_clear()

    from app.application.bootstrap.container import (
        Container,
        get_container,
        make_state_session_factory,
    )
    from app.core.flags import require_flag
    from app.infrastructure.persistence.tables import MessageRow, SessionRow

    url = f"sqlite:///{(tmp_path / 'sessions_gate.db').as_posix()}"
    container = Container()
    container.state_sessions = make_state_session_factory(url)

    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    try:
        dialogue = client.post("/api/sessions", json={"session_type": "dialogue", "title": "D1"})
        assert dialogue.status_code == 201
        dialogue_id = dialogue.json()["session_id"]

        qa = client.post("/api/sessions", json={"session_type": "qa", "title": "Q1"})
        assert qa.status_code == 201
        qa_id = qa.json()["session_id"]

        first = client.post(
            f"/api/sessions/{dialogue_id}/messages", json={"role": "user", "content": "hello"}
        )
        assert first.status_code == 201
        second = client.post(
            f"/api/sessions/{dialogue_id}/messages",
            json={"role": "assistant", "content": "hi there", "request_id": "r1"},
        )
        assert second.status_code == 201

        messages = client.get(f"/api/sessions/{dialogue_id}/messages")
        assert messages.status_code == 200
        assert [m["role"] for m in messages.json()] == ["user", "assistant"]

        renamed = client.patch(f"/api/sessions/{dialogue_id}", json={"title": "Renamed"})
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Renamed"

        # pools must not mix
        dialogue_list = client.get("/api/sessions", params={"session_type": "dialogue"})
        assert [s["session_id"] for s in dialogue_list.json()] == [dialogue_id]
        qa_list = client.get("/api/sessions", params={"session_type": "qa"})
        assert [s["session_id"] for s in qa_list.json()] == [qa_id]

        deleted = client.delete(f"/api/sessions/{dialogue_id}")
        assert deleted.status_code == 204
        assert client.get(f"/api/sessions/{dialogue_id}/messages").status_code == 404
    finally:
        app.dependency_overrides.clear()

    # restart contract: brand-new session factory over the same DB file
    sessions2 = make_state_session_factory(url)
    with sessions2() as session:
        assert session.get(SessionRow, dialogue_id) is None
        assert session.get(SessionRow, qa_id) is not None
        assert (
            session.scalars(select(MessageRow).where(MessageRow.session_id == dialogue_id)).all()
            == []
        )


def test_p1_3_reprocess_consistency(tmp_path) -> None:
    """Upload → reprocess via /api/admin/files/{id}/reprocess → old vectors
    for the file are deleted before re-ingest (delete_by_file called), job row
    replaced (same file_id, new status walk), quality stats refreshed. Assert
    vector count equals the fresh ingest count, not doubled."""
    from app.application.bootstrap.container import Container, get_container
    from app.core.config import Settings, get_settings
    from app.core.flags import require_flag
    from app.domain.ingestion.models import IngestionJob, IngestionStatus
    from app.infrastructure.storage.file_store import FileStore

    container = Container()
    container.file_store = FileStore(tmp_path / "raw")
    container.kb_registry.create("kb1", "Gate KB")
    text = b"reprocess consistency gate fixture text, long enough to retrieve and index."
    path = container.file_store.save("kb1", "f1", text, suffix=".txt")
    job = IngestionJob(
        job_id="j1", kb_id="kb1", file_id="f1", file_name="source.txt", content_type="text/plain"
    )
    container.jobs[job.job_id] = job
    result = container.ingestion_service.ingest(job, str(path))
    assert result.job.status is IngestionStatus.ready
    assert result.quality_stats is not None
    container.file_quality_stats[job.file_id] = result.quality_stats
    initial_count = container.vector_store.count(container.collection)
    assert initial_count >= 1

    app.dependency_overrides[require_flag("ui")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key="gate-secret", admin_role="admin", _env_file=None
    )
    headers = {"X-API-Key": "gate-secret"}
    try:
        first_reprocess = client.post("/api/admin/files/f1/reprocess", headers=headers)
        assert first_reprocess.status_code == 200
        assert first_reprocess.json()["fields"]["status"] == IngestionStatus.ready.value
        assert container.vector_store.count(container.collection) == initial_count
        assert container.jobs["j1"].file_id == "f1"
        assert container.file_quality_stats.get("f1") is not None

        # reprocessing again must stay stable, not accumulate duplicate vectors
        second_reprocess = client.post("/api/admin/files/f1/reprocess", headers=headers)
        assert second_reprocess.status_code == 200
        assert container.vector_store.count(container.collection) == initial_count
    finally:
        app.dependency_overrides.clear()
