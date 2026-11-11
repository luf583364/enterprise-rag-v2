"""P11 gate — 外部可观测性适配器 (docs/decisions/p7_p11_execution_plan.md §P11).

Same rules as test_gate_p0 (pins stay green; skip-marked specs are the phase
contract, placeholder bodies replaced per the 2026-07-02 ruling).
"""

from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _obs_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    from app.core import config

    config.get_settings.cache_clear()


# --- contract pins (keep green throughout) -----------------------------------


def test_hmac_token_locked() -> None:
    """Iron law #8 in executable form: keyed, stable, and provably NOT a bare
    hash of the value (fixed-format identifiers must not be brute-forceable
    from the export)."""
    from app.application.observability.trace_export import hmac_token

    token = hmac_token("key-1", "RD0792504250068")
    assert token == hmac_token("key-1", "RD0792504250068")  # stable
    assert token != hmac_token("key-2", "RD0792504250068")  # keyed
    bare = hashlib.sha256(b"RD0792504250068").hexdigest()
    assert bare not in token  # never a bare hash, prefixed or otherwise
    assert token.startswith("hmac:")


def test_null_adapter_locked() -> None:
    from app.infrastructure.export_adapters import ExportAdapter, NullAdapter

    adapter = NullAdapter()
    assert isinstance(adapter, ExportAdapter)
    adapter.emit([{"_kind": "query_log"}])  # accepted, discarded, no error
    health = adapter.health()
    assert health["adapter"] == "null"
    assert health["failure_count"] == 0


def test_export_health_route_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    _obs_env(monkeypatch)
    response = client.get("/api/observability/export-health")
    assert response.status_code == 401


def test_evidence_kind_is_restricted_locked() -> None:
    """The taxonomy's keystone assignment: evidence packs never leave the
    platform. Owner may re-classify other things; this one is load-bearing
    for the whole export design."""
    from app.domain.governance.classification import DataClass, classify_record

    assert classify_record("evidence") is DataClass.restricted
    assert classify_record("kind-nobody-declared") is DataClass.restricted  # safe default


# --- acceptance spec (Codex: implement, then remove skip) ---------------------


@pytest.mark.skip(reason="P11-1 Codex: projector classify/redact/HMAC/sample")
def test_p11_1_projector_classifies_redacts_hmacs_samples() -> None:
    """TraceExportProjector with a fake SecretProvider carrying the HMAC key,
    sample_pct=100: (1) project('evidence', {...}) → None (restricted kind);
    (2) project('query_log', record) → answer_preview ABSENT (forbidden),
    kb_id == hmac_token(key, original) (hash policy), route/latency intact
    (allowed), a field nobody classified → "[redacted]"; output carries
    _kind; (3) sampling: with sample_pct=0 everything → None; with a fixed
    request_id set and pct=50, the SAME subset is selected on every call
    (deterministic); (4) key ABSENT → enabled() False and project() → None
    for every record — assert specifically that NO output ever contains a
    bare sha256 of the kb_id (the forbidden fallback)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P11-2 Codex: FileAdapter emit + health, health route")
def test_p11_2_file_adapter_emits_and_reports_health(tmp_path) -> None:
    """FileAdapter(tmp_path): emit(batch of 2) → trace_export.jsonl holds 2
    JSON lines roundtripping the dicts; health() → last_emit_at ISO set,
    failure_count 0; point the adapter at an unwritable target → emit RAISES
    (drain must see the failure; swallowing loses the must-not-lose class)
    and failure_count increments. GET /api/observability/export-health → 200
    {adapter, last_emit_at, failure_count, hmac_key_present: bool} and the
    response NEVER contains key material (assert the configured key string
    is not in the response text)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P11-3 Codex: drain dispatches trace_export kind")
def test_p11_3_drain_dispatches_trace_export_kind(tmp_path) -> None:
    """Enqueue a kind='trace_export' row (payload = a projector OUTPUT dict);
    drain with a FileAdapter wired → the record lands in the adapter's file
    and the row is marked delivered; with a failing adapter the row stays
    pending with attempts incremented (same retry contract as audit rows);
    the export path never bypasses the projector (the payload enqueued is
    already projected — assert the file line equals the enqueued payload,
    proving drain adds/strips nothing)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")
