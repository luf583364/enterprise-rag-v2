"""P1 gate — 知识库与问答链路稳定 (plan doc §P1). Same rules as test_gate_p0."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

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
    from app.core import config

    config.get_settings.cache_clear()
    response = client.get("/api/sessions")
    assert response.status_code in {200, 501}


# --- acceptance spec ----------------------------------------------------------


@pytest.mark.skip(reason="P1-1 Codex: async upload returns fast and progresses in background")
def test_p1_1_async_upload_polls_to_ready() -> None:
    """POST /api/knowledge-bases/{kb}/documents with async_mode=true must
    return within ~1s with status in {uploaded, parsing} and progress < 100;
    polling GET /api/documents/{job_id} (TestClient runs BackgroundTasks after
    response, so a follow-up request suffices) must eventually show
    status=ready, progress=100; GET .../logs returns >= 3 stage lines
    (parsing/chunked/indexed at minimum). Use a small .txt fixture."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P1-2 Codex: session/message persistence roundtrip")
def test_p1_2_sessions_roundtrip(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With persistence_backend=sqlite: create dialogue + qa sessions, append
    two messages to one, rename, list filtered by type (pools must not mix),
    delete (204, messages gone), and verify rows survive a fresh session
    factory over the same DB file (restart contract)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P1-3 Codex: reprocess keeps quality stats + vectors consistent")
def test_p1_3_reprocess_consistency() -> None:
    """Upload → reprocess via /api/admin/files/{id}/reprocess → old vectors
    for the file are deleted before re-ingest (delete_by_file called), job row
    replaced (same file_id, new status walk), quality stats refreshed. Assert
    vector count equals the fresh ingest count, not doubled."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")
