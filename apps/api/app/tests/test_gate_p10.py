"""P10 gate — 实验与 Release 治理 (docs/decisions/p7_p11_execution_plan.md §P10).

Same rules as test_gate_p0 (pins stay green; skip-marked specs are the phase
contract, placeholder bodies replaced per the 2026-07-02 ruling).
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


# --- contract pins (keep green throughout) -----------------------------------


def test_model_experiments_endpoint_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """P3's endpoint stays 200 while P10 rewires its dataset source — the
    console page must never see a regression window."""
    _admin_env(monkeypatch)
    response = client.get("/api/admin/model-experiments", headers=API_KEY_HEADERS)
    assert response.status_code == 200


def test_no_release_write_route_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """P3-3/P10-3 law: release mutations happen via scripts only, never HTTP."""
    _admin_env(monkeypatch)
    assert client.post("/api/admin/releases", headers=API_KEY_HEADERS).status_code in {404, 405}
    assert client.put("/api/admin/releases", headers=API_KEY_HEADERS).status_code in {404, 405}


# --- acceptance spec (Codex: implement, then remove skip) ---------------------


@pytest.mark.skip(reason="P10-1 Codex: content-addressed dataset registry + run pinning")
def test_p10_1_dataset_registry_content_addressed_idempotent(tmp_path) -> None:
    """DatasetRegistry over a temp DB: register('d1', file_a) → 'd1@v1';
    registering the SAME bytes again (even from a different path) → 'd1@v1'
    unchanged (idempotent, no new row); a file with different bytes → 'd1@v2';
    load_cases roundtrips the JSONL; unknown version → KeyError; registered
    file deleted from disk → load_cases raises FileNotFoundError (a dataset
    that can't be re-read is a broken promise, not an empty list).
    ExperimentService.run records dataset_version on the ExperimentRun
    (contract field added through the mirror checklist: pydantic +
    console/api/types.ts + modelExperiments mock) and the frozen behavior set
    resolves as frozen-v2-behavior@v1."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P10-2 Codex: annotated cases → real IR metrics")
def test_p10_2_annotated_cases_produce_real_ir_metrics(tmp_path) -> None:
    """Register a 3-case dataset where each case carries relevant_ids that
    match chunk ids seeded into the offline run's vector store fixture. Run
    the experiment: Recall@5 / Recall@10 / MRR / nDCG are REAL non-zero
    values computed from rank positions (hand-check one: a case whose
    relevant id is retrieved at rank 1 contributes MRR 1.0); a dataset with
    NO annotations keeps all four at 0.0 exactly as today (P3 ratified
    placeholder unchanged); the run summary reports annotated_ratio (3/3 vs
    0/41) so partial coverage is never mistaken for full (iron law #11)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P10-3 Codex: release transitions + release_op audit")
def test_p10_3_release_transitions_with_release_op_audit(tmp_path) -> None:
    """Using scripts/release/transition.py functions against a temp manifest
    dir holding two snapshot manifests (A active, B inactive):
    activate('B') → B active, A inactive, exactly one active; retire('B') →
    B retired+inactive; rollback() → re-activates the most recently retired
    (B), returns its id; every operation enqueued a kind='release_op' outbox
    row whose payload names op + release_id, and drain delivers them to the
    sink as AuditRecords with query_type='release_op'; activate on a
    hash-tampered manifest fails loudly (no state change); rollback with
    nothing retired → RuntimeError."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")
