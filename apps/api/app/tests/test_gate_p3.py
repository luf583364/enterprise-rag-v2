"""P3 gate — 实验/检索分析/Release (plan doc §P3). Same rules as test_gate_p0.

P4 note: the P4 endpoints (query-catalog / datasources / exports) are gated by
test_p4_endpoints_locked below graduating from 501 to real assertions — P4 is
small enough that its spec lives in the plan doc rather than a fourth file.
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


# --- contract pins ------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/model-experiments",
        "/api/admin/retrieval-analysis",
        "/api/admin/releases",
        "/api/admin/datasets",
    ],
)
def test_p3_endpoints_locked(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    _admin_env(monkeypatch)
    response = client.get(path, headers=API_KEY_HEADERS)
    assert response.status_code in {200, 501}


@pytest.mark.parametrize("path", ["/api/admin/query-catalog", "/api/admin/datasources"])
def test_p4_endpoints_locked(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    _admin_env(monkeypatch)
    response = client.get(path, headers=API_KEY_HEADERS)
    assert response.status_code in {200, 501}


# --- acceptance spec ----------------------------------------------------------


@pytest.mark.skip(reason="P3-1 Codex: experiments run offline against frozen dataset")
def test_p3_1_experiment_run_is_offline() -> None:
    """POST /model-experiments/run returns ModelExperimentsPayload (camelCase
    keys: routeAcc, datasetId...) with the new run first in `experiments`.
    MUST be provably offline: monkeypatch the live retrieval/db services to
    raise if touched — the run reads only the frozen dataset + its own
    pipeline copies (iron law #5)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P3-2 Codex: retrieval analysis aggregates real eval output")
def test_p3_2_retrieval_analysis_contract() -> None:
    """GET returns RetrievalAnalysisPayload where kpis ids match the frontend
    set and funnel counts are monotonically non-increasing. POST /generate
    echoes the submitted filters back in `filters` (frontend keeps them
    sticky) and never fabricates configs it didn't evaluate."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P3-3 Codex: releases list reads snapshot manifests")
def test_p3_3_releases_readonly() -> None:
    """GET /releases lists snapshots from the release script's manifest dir
    (manifest_hash matches file content hash); exactly one has active=True;
    there is no POST/PUT/DELETE route on /releases (405/404)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")
