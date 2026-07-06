"""P3 gate — 实验/检索分析/Release (plan doc §P3). Same rules as test_gate_p0.

P4 note: the P4 endpoints (query-catalog / datasources / exports) are covered
by test_p4_1_query_catalog_and_datasources and
test_p4_2_exports_are_downloadable_and_sanitized below (graduated from the
{200, 501} pin to real assertions per the plan doc's P4 Gate) — P4 is small
enough that its spec lives in the plan doc rather than a fourth file.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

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


def test_p4_1_query_catalog_and_datasources(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real assertions (plan doc P4 Gate — supersedes the {200, 501} pin):
    both routes return real, non-fabricated projections of container-owned
    objects, with no secrets ever on the wire."""
    _admin_env(monkeypatch)

    catalog_response = client.get("/api/admin/query-catalog", headers=API_KEY_HEADERS)
    assert catalog_response.status_code == 200
    entries = catalog_response.json()
    assert entries, "expected at least one catalog entry from the example config"
    assert {"queryId", "queryType", "datasource", "requiredSlots"} <= entries[0].keys()

    datasources_response = client.get("/api/admin/datasources", headers=API_KEY_HEADERS)
    assert datasources_response.status_code == 200
    sources = datasources_response.json()
    assert sources, "expected at least one datasource from the example config"
    assert "password" not in json.dumps(sources).lower()
    for source in sources:
        assert source["status"] in {"configured", "unreachable", "disabled"}
        assert source["hostMasked"] == "" or "*" in source["hostMasked"]


def test_p4_2_exports_are_downloadable_and_sanitized(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST /exports returns a real, non-empty, downloadable file per kind;
    content is exactly the already-sanitized sink/store records."""
    _admin_env(monkeypatch)
    from app.application.container import Container, get_container
    from app.domain.observability.badcase import BadCaseStore

    container = Container()
    container.badcase_store = BadCaseStore()
    container.badcase_store.capture_pending("gate export case", label="gate")

    app.dependency_overrides[get_container] = lambda: container
    try:
        jsonl = client.post(
            "/api/admin/exports",
            headers=API_KEY_HEADERS,
            json={"kind": "badcases", "fmt": "jsonl", "limit": 100},
        )
        assert jsonl.status_code == 200
        assert jsonl.headers["content-disposition"] == 'attachment; filename="badcases.jsonl"'
        assert "gate export case" in jsonl.text
        assert jsonl.text.strip()

        csv_export = client.post(
            "/api/admin/exports",
            headers=API_KEY_HEADERS,
            json={"kind": "badcases", "fmt": "csv", "limit": 100},
        )
        assert csv_export.status_code == 200
        assert csv_export.headers["content-disposition"] == 'attachment; filename="badcases.csv"'
        assert "gate export case" in csv_export.text
        assert csv_export.text.splitlines()[0].startswith("case_id,")
    finally:
        app.dependency_overrides.clear()


# --- acceptance spec ----------------------------------------------------------


def test_p3_1_experiment_run_is_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST /model-experiments/run returns ModelExperimentsPayload (camelCase
    keys: routeAcc, datasetId...) with the new run first in `experiments`.
    MUST be provably offline: monkeypatch the live retrieval/db services to
    raise if touched — the behavioral track reads only the frozen dataset +
    its own pipeline copies (iron law #5). The IR track (owner-requested)
    reads live.retrieval_planner directly — a pure read, deliberately NOT
    the guarded retrieval_service/db_service objects pinned here."""
    _admin_env(monkeypatch)
    from app.application.container import Container, get_container

    live_container = Container()

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("live retrieval/db service touched — experiment run is not offline")

    monkeypatch.setattr(live_container.retrieval_service, "retrieve", _boom)
    monkeypatch.setattr(live_container.db_service, "query", _boom)

    app.dependency_overrides[get_container] = lambda: live_container
    try:
        response = client.post(
            "/api/admin/model-experiments/run",
            headers=API_KEY_HEADERS,
            json={
                "datasetId": "frozen-v2-behavior",
                "indexId": "none",
                "baselineId": "baseline-v2-current",
                "routerMode": "default",
                "topK": 8,
                "reranker": "none",
                "generatorModel": "none",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["experiments"], "expected at least the new run"
        newest = body["experiments"][0]
        assert newest["datasetId"] == "frozen-v2-behavior"
        assert newest["status"] == "completed"
        candidate = newest["candidates"][0]
        assert "routeAcc" in candidate
        assert 0.0 <= candidate["routeAcc"] <= 1.0
    finally:
        app.dependency_overrides.clear()


def test_p3_2_retrieval_analysis_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """GET returns RetrievalAnalysisPayload where kpis ids match the frontend
    set and funnel counts are monotonically non-increasing. POST /generate
    echoes the submitted filters back in `filters` (frontend keeps them
    sticky) and never fabricates configs it didn't evaluate."""
    _admin_env(monkeypatch)
    from app.application.container import Container, get_container
    from app.domain.observability.models import QueryLogRecord
    from app.infrastructure.observability.jsonl_sink import JsonlSink

    container = Container()
    sink = JsonlSink(_tmp_sink_dir())
    sink.record_query(
        QueryLogRecord(
            request_id="r1",
            route="doc",
            query_type="pdf",
            latency_ms=100,
            vector_hits=2,
            answer_preview="ok",
        )
    )
    sink.record_query(
        QueryLogRecord(
            request_id="r2",
            route="clarify",
            query_type="chat",
            latency_ms=30,
            answer_preview="",
        )
    )
    container.observability_sink = sink

    app.dependency_overrides[get_container] = lambda: container
    try:
        response = client.get("/api/admin/retrieval-analysis", headers=API_KEY_HEADERS)
        assert response.status_code == 200
        body = response.json()
        assert {kpi["id"] for kpi in body["kpis"]} == {
            "recall5",
            "recall10",
            "mrr",
            "ndcg",
            "citation",
            "p95",
        }
        counts = [step["count"] for step in body["funnel"]]
        assert counts == sorted(counts, reverse=True)
        assert body["configResults"] == []  # nothing evaluated yet — never fabricated

        custom_filters = {**body["filters"], "kbId": "kb-custom-123"}
        generated = client.post(
            "/api/admin/retrieval-analysis/generate",
            headers=API_KEY_HEADERS,
            json=custom_filters,
        )
        assert generated.status_code == 200
        assert generated.json()["filters"]["kbId"] == "kb-custom-123"
    finally:
        app.dependency_overrides.clear()


def test_p3_3_releases_readonly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """GET /releases lists snapshots from the release script's manifest dir
    (manifest_hash matches file content hash); exactly one has active=True;
    there is no POST/PUT/DELETE route on /releases (405/404)."""
    _admin_env(monkeypatch)
    snapshot = _load_snapshot_module()

    manifest1 = snapshot.build_manifest(notes="gate test 1")
    snapshot.write_manifest(manifest1, tmp_path)
    manifest2 = snapshot.build_manifest(notes="gate test 2")
    snapshot.write_manifest(manifest2, tmp_path)

    from app.core.config import Settings, get_settings

    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key="test-key-123456",
        admin_role="admin",
        release_manifest_dir=str(tmp_path),
        _env_file=None,
    )
    try:
        response = client.get("/api/admin/releases", headers=API_KEY_HEADERS)
        assert response.status_code == 200
        releases = response.json()
        # both manifests hash-verified and round-tripped (a tampered/corrupt
        # one would have been silently dropped by release_service)
        assert {r["releaseId"] for r in releases} == {
            manifest1["release_id"],
            manifest2["release_id"],
        }
        active = [r for r in releases if r["active"]]
        assert len(active) == 1
        assert active[0]["releaseId"] == manifest2["release_id"]

        assert client.post("/api/admin/releases", headers=API_KEY_HEADERS).status_code in {
            404,
            405,
        }
        assert client.put("/api/admin/releases", headers=API_KEY_HEADERS).status_code in {
            404,
            405,
        }
    finally:
        app.dependency_overrides.clear()


def _load_snapshot_module():
    path = Path(__file__).resolve().parents[4] / "scripts" / "release" / "snapshot.py"
    spec = importlib.util.spec_from_file_location("release_snapshot_gate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tmp_sink_dir() -> Path:
    import tempfile

    return Path(tempfile.mkdtemp())
