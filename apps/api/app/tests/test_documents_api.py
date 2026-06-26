"""Documents + knowledge-base routes behind FF_V2_TABLE_FACTS (P2)."""

from fastapi.testclient import TestClient

from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.table_facts.indexer import index_table
from app.main import app
from app.tests.test_table_facts import _MAPPING, _TABLE  # reuse the D5 fixture

client = TestClient(app)


def _enable(container: Container) -> None:
    app.dependency_overrides[require_flag("table_facts")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container


def test_routes_disabled_by_default_return_503():
    r = client.get("/api/knowledge-bases")
    assert r.status_code == 503


def test_create_and_list_kb():
    _enable(Container())
    try:
        r = client.post("/api/knowledge-bases", json={"kb_id": "kb1", "name": "碳纤维库"})
        assert r.status_code == 200
        assert r.json()["collection_name"] == "kb_kb1"
        assert client.get("/api/knowledge-bases").json()[0]["kb_id"] == "kb1"
    finally:
        app.dependency_overrides.clear()


def test_upload_unknown_kb_404():
    _enable(Container())
    try:
        r = client.post(
            "/api/knowledge-bases/ghost/documents",
            json={"file_name": "a.docx", "content_type": "x"},
        )
        assert r.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_upload_lands_failed_until_real_parser(monkeypatch):
    container = Container()
    _enable(container)
    try:
        container.kb_registry.create("kb1", "碳纤维库")
        r = client.post(
            "/api/knowledge-bases/kb1/documents",
            json={
                "file_name": "a.docx",
                "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            },
        )
        assert r.status_code == 200
        body = r.json()
        # honest current state: real DocxParser.parse is a guarded NotImplementedError
        assert body["status"] == "failed"
        assert "P2" in (body["error"] or "")
    finally:
        app.dependency_overrides.clear()


def test_table_facts_query_isolates_company_over_http():
    container = Container()
    _enable(container)
    try:
        container.kb_registry.create("kb1", "碳纤维库")
        container.table_fact_repo.add_many(index_table(_TABLE, _MAPPING, kb_id="kb1", file_id="f1"))

        r = client.get("/api/knowledge-bases/kb1/table-facts", params={"company": "新创碳谷"})
        assert r.status_code == 200
        models = {f["product_model"] for f in r.json()}
        assert models == {"XC-12"}
        assert "T700" not in models  # D5 over the wire

        empty = client.get(
            "/api/knowledge-bases/kb1/table-facts", params={"company": "某不存在企业"}
        )
        assert empty.json() == []
    finally:
        app.dependency_overrides.clear()
