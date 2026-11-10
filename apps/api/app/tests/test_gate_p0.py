"""P0 gate — 让已建前端真正可用 (docs/decisions/p0_p4_alignment_plan.md §P0).

How this file works (same pattern for test_gate_p1..p3):
- Tests WITHOUT a skip marker pin today's contract (501s, defaults). They must
  stay green the whole time.
- Tests WITH @pytest.mark.skip are the acceptance spec for the phase. Codex:
  implement, then REMOVE the skip marker (never weaken the assertion). The
  phase is done when this whole file passes with zero skips —
  `pytest app/tests/test_gate_p0.py -v` shows no 's' results.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

API_KEY_HEADERS = {"X-API-Key": "test-key-123456"}


def _admin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_UI", "true")
    monkeypatch.setenv("API_KEY", "test-key-123456")
    from app.core import config

    config.get_settings.cache_clear()
    from app.core import flags

    if hasattr(flags, "get_feature_flags"):
        flags.get_feature_flags.cache_clear()  # type: ignore[attr-defined]


# --- contract pins (keep green throughout) -----------------------------------


def test_overview_contract_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Until P0-3 lands, /api/admin/overview must be a marked 501 — never a
    silent 404 (frontend distinguishes 'not built yet' from 'wrong path')."""
    _admin_env(monkeypatch)
    response = client.get("/api/admin/overview", headers=API_KEY_HEADERS)
    assert response.status_code in {200, 501}
    if response.status_code == 501:
        assert response.json()["detail"]["phase"] == "P0-3"


def test_memory_default_keeps_container_working() -> None:
    """persistence_backend defaults to memory — container must build and the
    in-memory stores stay dict-like (the sqlite swap relies on this shape)."""
    from app.application.bootstrap.container import Container

    container = Container()
    assert container.jobs == {} or hasattr(container.jobs, "get")
    assert hasattr(container.kb_registry, "create")
    assert hasattr(container.vector_store, "upsert")
    assert hasattr(container.badcase_store, "list")


# --- acceptance spec (Codex: implement, then remove skip) ---------------------


def test_p0_1_kb_and_vectors_survive_restart(tmp_path) -> None:
    """Build the sqlite stores against a temp DB, create a KB + upsert two
    vector records + capture a bad case; then build a SECOND set of stores
    over the same DB file (simulated restart) and assert: kb present,
    vector count == 2, query returns hits, badcase listed. This is the
    restart-survival contract — the whole point of P0-1."""
    from app.application.bootstrap.container import make_state_session_factory
    from app.infrastructure.persistence.sqlite_badcase import SqliteBadCaseStore
    from app.infrastructure.persistence.sqlite_registry import (
        SqliteIngestionJobStore,
        SqliteKnowledgeRegistry,
    )
    from app.infrastructure.vector.base import VectorRecord
    from app.infrastructure.vector.sqlite_store import SqliteVectorStore

    url = f"sqlite:///{(tmp_path / 'gate.db').as_posix()}"

    sessions = make_state_session_factory(url)
    SqliteKnowledgeRegistry(sessions).create("kb1", "gate kb")
    SqliteVectorStore(sessions).upsert(
        "kb_kb1",
        [
            VectorRecord(id="r1", text="碳纤维拉伸强度 3500MPa", metadata={"file_id": "f1"}),
            VectorRecord(id="r2", text="生产基地位于宁波", metadata={"file_id": "f1"}),
        ],
    )
    badcase_store = SqliteBadCaseStore(sessions)
    badcase = badcase_store.capture_pending(query="为什么没有召回?", label="no_hit")
    badcase_store.update_review(
        badcase.case_id,
        label="retrieval_no_hits",
        metadata={"target_module": "retrieval", "expected_answer": "应该召回知识库证据"},
    )
    job_store = SqliteIngestionJobStore(sessions)
    assert len(job_store) == 0

    # simulated restart: brand-new engine over the same file
    sessions2 = make_state_session_factory(url)
    assert SqliteKnowledgeRegistry(sessions2).get("kb1") is not None
    store2 = SqliteVectorStore(sessions2)
    assert store2.count("kb_kb1") == 2
    assert store2.query("kb_kb1", "拉伸强度", top_k=1)
    pending = SqliteBadCaseStore(sessions2).list(status="pending")
    assert pending
    assert pending[0].label == "retrieval_no_hits"
    assert pending[0].metadata["target_module"] == "retrieval"
    assert pending[0].metadata["expected_answer"] == "应该召回知识库证据"


def test_p0_2_chat_route_uses_generator(monkeypatch: pytest.MonkeyPatch) -> None:
    """run_chat with no kb_id and no DB slots takes the `chat` route; with a
    generator wired the answer must come from generator.generate — not the
    '[P1 placeholder]' stub. Uses a fake generator (no network)."""
    import asyncio

    from app.application.conversation.chat_service import run_chat
    from app.schemas.chat import ChatRequest

    class FakeGenerator:
        def generate(self, prompt: str, evidence) -> str:
            assert "今天天气怎么样" in prompt
            return "unit-test-generator-reply"

    response = asyncio.run(
        run_chat(
            ChatRequest(message="今天天气怎么样", session_id="s1", stream=False),
            generator=FakeGenerator(),
        )
    )
    assert response.route == "chat"
    assert "unit-test-generator-reply" in response.answer
    assert "[P1 placeholder]" not in response.answer


def test_p0_3_overview_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    """With FF_V2_UI + key, /api/admin/overview returns 200 matching
    OverviewPayload: exactly 5 metrics with the fixed ids
    (requests/success/p95/badcase/denied), 7 trend points, route_share values
    summing to 100 (or an empty list when the sink window is empty)."""
    _admin_env(monkeypatch)
    response = client.get("/api/admin/overview", headers=API_KEY_HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert [m["id"] for m in payload["metrics"]] == [
        "requests",
        "success",
        "p95",
        "badcase",
        "denied",
    ]
    assert len(payload["trend"]) == 7
    assert all({"date", "requests", "p95", "avg"} <= point.keys() for point in payload["trend"])
    share = payload["routeShare"]
    assert share == [] or sum(item["value"] for item in share) == 100
