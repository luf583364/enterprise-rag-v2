"""P2 gate — Trace/BadCase/数据飞轮 (plan doc §P2). Same rules as test_gate_p0."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _obs_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    from app.core import config

    config.get_settings.cache_clear()


# --- contract pins ------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/observability/queries/some-id",
        "/api/observability/bad-candidates",
        "/api/observability/router-report",
    ],
)
def test_p2_endpoints_locked(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    _obs_env(monkeypatch)
    response = client.get(path)
    assert response.status_code in {200, 404, 501}


# --- acceptance spec ----------------------------------------------------------


@pytest.mark.skip(reason="P2-1 Codex: query detail joins query + audit by request_id")
def test_p2_1_query_detail() -> None:
    """Seed a JsonlSink temp dir with one QueryLogRecord + one AuditRecord
    sharing request_id; GET /queries/{request_id} returns {query: {...},
    audit: [...]} and 404s on an unknown id."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P2-2 Codex: bad-candidates screening rules")
def test_p2_2_bad_candidates() -> None:
    """Seed records: refused=True; doc route with zero hits; latency 6000ms;
    healthy one. Endpoint returns the first three each with candidate_reason
    in {refused, no_hits, slow}, healthy excluded."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P2-4 Codex: reject flow + status enum extension")
def test_p2_4_reject_badcase() -> None:
    """capture → POST /badcases/{id}/reject (with key) → status=rejected,
    excluded from status=pending listing; promote on a rejected case 409s.
    Contract change checklist (domain model + web types + mock) done."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")
