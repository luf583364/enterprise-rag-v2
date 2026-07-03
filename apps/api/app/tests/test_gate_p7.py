"""P7 gate — 可靠 Trace / Evidence / 审计 (docs/decisions/p7_p11_execution_plan.md §P7).

Same rules as test_gate_p0: tests WITHOUT a skip marker pin today's contract
and must stay green forever; tests WITH @pytest.mark.skip are the acceptance
spec — Codex replaces the placeholder bodies with real flows implementing
every docstring requirement (2026-07-02 ruling), then removes the skip. The
phase is done when this file passes with zero skips.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _obs_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    from app.core import config

    config.get_settings.cache_clear()


# --- contract pins (keep green throughout) -----------------------------------


def test_evidence_route_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Marked 501 until P7-2 lands; 200/404 after — never a silent absence."""
    _obs_env(monkeypatch)
    response = client.get("/api/observability/evidence/no-such-request")
    assert response.status_code in {200, 404, 501}


def test_spans_route_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spans are optional enrichment: unknown request → empty list, not 404
    (the route docstring is the contract). 501 until P7-4 lands."""
    _obs_env(monkeypatch)
    response = client.get("/api/observability/spans/no-such-request")
    assert response.status_code in {200, 501}


def test_dbservice_without_outbox_unchanged(tmp_path: Path) -> None:
    """No outbox injected → audit is written directly to the sink exactly as
    before P7 (memory-backend environments and every pre-P7 test keep working
    without modification). This is the permanent degrade contract."""
    from app.application.db_service import DbService
    from app.domain.db.executor import InMemorySqlExecutor
    from app.infrastructure.observability.jsonl_sink import JsonlSink

    sink = JsonlSink(tmp_path)
    DbService(InMemorySqlExecutor({}), observability_sink=sink).query("订单详情")
    audit = sink.read_audit()
    assert len(audit) == 1
    assert audit[0].outcome == "denied"


# --- acceptance spec (Codex: implement, then remove skip) ---------------------


@pytest.mark.skip(reason="P7-1 Codex: outbox write-before-return + drain reliability")
def test_p7_1_outbox_write_before_return_and_drain(tmp_path) -> None:
    """Build SqliteOutboxStore over a temp DB. DbService WITH outbox injected:
    (1) run a denied query while the sink is BROKEN (a sink whose record_audit
    raises) — query() must still return normally and the outbox must hold one
    pending 'audit' row (write-before-return: the row was committed even
    though delivery is impossible); (2) drain(outbox, broken_sink) marks the
    row failed (attempts==1, last_error set, still pending); (3) drain with a
    WORKING JsonlSink delivers it: audit appears in the sink, row has
    delivered_at set, pending() is empty; (4) restart contract: a NEW
    SqliteOutboxStore over the same DB file sees the delivered row's state
    (nothing re-delivered, nothing lost)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P7-2 Codex: evidence pack persisted + served")
def test_p7_2_evidence_saved_and_served(tmp_path) -> None:
    """Seed a container (FileStore in tmp) with a KB + one ingested txt whose
    content answers a question; run a doc-route chat via run_chat with
    evidence_store injected (SqliteEvidenceStore over a temp DB). Assert:
    (1) the store holds a pack for the response's request_id, items non-empty
    and CitationItem-shaped (has citation_id/source_type/preview_text; no
    absolute paths anywhere in the serialized pack); (2) content_hash equals
    evidence_store.content_hash(recomputed from the items' preview_text in
    order) and result_hash equals result_hash(answer text) — the helpers are
    the contract; (3) GET /api/observability/evidence/{request_id} with a
    valid API key returns 200 with matching hashes; unknown id → 404;
    (4) a chat with NO evidence_store injected still completes (degrade
    contract — no pack, no error)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P7-3 Codex: core/restricted split + retention pruning")
def test_p7_3_core_restricted_split_and_retention(tmp_path) -> None:
    """Restricted split: with a sink holding one query record (non-empty
    answer_preview) and one evidence pack, (1) GET /api/observability/queries
    WITHOUT an API key → answer_preview == "[restricted]" on every record;
    /queries/{id} and /evidence/{id} likewise redact answer_preview /
    standalone_query / items[].preview_text; (2) WITH a valid key → original
    values intact. Retention: seed queries.jsonl with one old (ts 2020) and
    one fresh record, an outbox with one DELIVERED old row and one PENDING old
    row, and one old evidence row; run prune with a 30-day cutoff → old jsonl
    line gone + fresh kept, delivered outbox row gone, PENDING outbox row
    STILL THERE (iron law #9 — undelivered is never pruned), old evidence row
    gone."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P7-4 Codex: real execution-time spans")
def test_p7_4_spans_recorded_at_stage_boundaries(tmp_path) -> None:
    """run_chat with a JsonlSink (which gains record_span/read_spans; NullSink
    no-ops) → sink holds >= 3 SpanRecords for the request: names are a subset
    of {chat.context, chat.route, chat.retrieval, chat.answer, db.query} and
    include at least chat.context and chat.route; every span has trace_id ==
    the response request_id, duration_ms >= 0, end_ts >= start_ts; NO span
    attribute value contains the user's message text (sanitized-aggregates
    contract). GET /api/observability/spans/{request_id} returns them
    start_ts-ordered; unknown request_id → 200 []. A NullSink chat still
    completes (hasattr guard — degrade contract)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")
