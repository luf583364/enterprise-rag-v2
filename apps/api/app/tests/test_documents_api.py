"""Documents + knowledge-base routes behind FF_V2_TABLE_FACTS (P2)."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import fitz
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.api import upload_security
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.table_facts.models import TableFact
from app.infrastructure.storage.file_store import FileStore
from app.main import app

client = TestClient(app)

COLLECTION = "kb_default"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_TYPE = "application/pdf"


def _enable(container: Container) -> None:
    app.dependency_overrides[require_flag("table_facts")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container


def test_routes_disabled_by_default_return_503():
    app.dependency_overrides.clear()
    response = client.get("/api/knowledge-bases")
    assert response.status_code == 503


def test_create_and_list_kb():
    container = Container()
    _enable(container)
    try:
        response = client.post("/api/knowledge-bases", json={"kb_id": "kb1", "name": "Carbon KB"})
        assert response.status_code == 200
        assert response.json()["collection_name"] == "kb_kb1"
        assert client.get("/api/knowledge-bases").json()[0]["kb_id"] == "kb1"
    finally:
        app.dependency_overrides.clear()


def test_upload_unknown_kb_404():
    container = Container()
    _enable(container)
    try:
        response = client.post(
            "/api/knowledge-bases/ghost/documents",
            files={"file": ("a.docx", b"not reached", "application/octet-stream")},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_upload_xlsx_ingests_real_file_and_isolates_table_facts(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("multi.xlsx", _multi_company_xlsx_bytes(), XLSX_TYPE)

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ready"
        assert body["file_name"] == "multi.xlsx"
        assert container.vector_store.count(COLLECTION) > 0
        assert len(_stored_files(upload_root)) == 1

        facts = client.get("/api/knowledge-bases/kb1/table-facts", params={"company": "新创碳谷"})
        assert facts.status_code == 200
        models = {fact["product_model"] for fact in facts.json()}
        assert models == {"XC-12"}
        assert "BW-24" not in models
        assert (
            client.get(
                "/api/knowledge-bases/kb1/table-facts", params={"company": "MissingCo"}
            ).json()
            == []
        )
    finally:
        app.dependency_overrides.clear()


def test_upload_text_pdf_indexes_page_provenance(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("evidence.pdf", _text_pdf_bytes(), PDF_TYPE)

        assert response.status_code == 200
        assert response.json()["status"] == "ready"
        records = _records(container)
        assert len(records) == 2
        assert {record.metadata["page"] for record in records} == {1, 2}
        assert {record.metadata["source_span"] for record in records} == {"page:1", "page:2"}
        assert all(record.metadata["source_type"] == "pdf" for record in records)
        assert len(_stored_files(upload_root)) == 1
    finally:
        app.dependency_overrides.clear()


def test_upload_blank_pdf_returns_needs_ocr_without_empty_index(tmp_path: Path):
    container, _upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("scan.pdf", _blank_pdf_bytes(), PDF_TYPE)

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "needs_ocr"
        assert "NEEDS_OCR" in body["error"]
        assert container.vector_store.count(COLLECTION) == 0
        assert container.table_fact_repo.all("kb1") == []
    finally:
        app.dependency_overrides.clear()


def test_upload_rejects_unsupported_type_without_saving(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("payload.exe", b"MZ", "application/octet-stream")

        assert response.status_code == 415
        assert response.json()["detail"]["code"] == "UNSUPPORTED_FILE_TYPE"
        assert container.jobs == {}
        assert _stored_files(upload_root) == []
    finally:
        app.dependency_overrides.clear()


def test_upload_rejects_oversized_file_without_saving(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(upload_security, "MAX_UPLOAD_BYTES", 8)
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("too-big.pdf", b"123456789", PDF_TYPE)

        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "UPLOAD_TOO_LARGE"
        assert container.jobs == {}
        assert _stored_files(upload_root) == []
    finally:
        app.dependency_overrides.clear()


def test_upload_rejects_empty_file_without_saving(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("empty.pdf", b"", PDF_TYPE)

        assert response.status_code == 400
        assert response.json()["detail"]["code"] == "EMPTY_UPLOAD"
        assert container.jobs == {}
        assert _stored_files(upload_root) == []
    finally:
        app.dependency_overrides.clear()


def test_upload_rejects_path_traversal_filename_without_saving(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("..\\evil.xlsx", _multi_company_xlsx_bytes(), XLSX_TYPE)

        assert response.status_code == 400
        assert response.json()["detail"]["code"] == "INVALID_FILENAME"
        assert container.jobs == {}
        assert _stored_files(upload_root) == []
    finally:
        app.dependency_overrides.clear()


def test_table_facts_query_isolates_company_over_http():
    container = Container()
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        container.table_fact_repo.add_many(
            [
                TableFact(
                    fact_id="f1:t1:r1",
                    kb_id="kb1",
                    file_id="f1",
                    table_id="t1",
                    row_id="r1",
                    company="Xinchuang",
                    company_source="column",
                    product_model="XC-12",
                ),
                TableFact(
                    fact_id="f1:t1:r2",
                    kb_id="kb1",
                    file_id="f1",
                    table_id="t1",
                    row_id="r2",
                    company="Baowu",
                    company_source="column",
                    product_model="BW-24",
                ),
            ]
        )

        response = client.get(
            "/api/knowledge-bases/kb1/table-facts", params={"company": "Xinchuang"}
        )
        assert response.status_code == 200
        models = {fact["product_model"] for fact in response.json()}
        assert models == {"XC-12"}
        assert "BW-24" not in models

        empty = client.get("/api/knowledge-bases/kb1/table-facts", params={"company": "MissingCo"})
        assert empty.json() == []
    finally:
        app.dependency_overrides.clear()


def _container_with_upload_root(tmp_path: Path) -> tuple[Container, Path]:
    container = Container()
    upload_root = tmp_path / "uploads"
    container.file_store = FileStore(upload_root)
    return container, upload_root


def _post_file(file_name: str, data: bytes, content_type: str):
    return client.post(
        "/api/knowledge-bases/kb1/documents",
        files={"file": (file_name, data, content_type)},
    )


def _stored_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return [path for path in root.rglob("*") if path.is_file()]


def _records(container: Container):
    return list(container.vector_store._collections.get(COLLECTION, {}).values())


def _multi_company_xlsx_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append(["company", "model", "spec"])
    sheet.append(["新创碳谷", "XC-12", "12K"])
    sheet.append(["宝武碳业", "BW-24", "24K"])
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _text_pdf_bytes() -> bytes:
    document = fitz.open()
    page1 = document.new_page()
    page1.insert_text((72, 72), "Alpha evidence page one has enough searchable text.")
    page2 = document.new_page()
    page2.insert_text((72, 72), "Beta evidence page two has enough searchable text.")
    data = document.tobytes()
    document.close()
    return data


def _blank_pdf_bytes() -> bytes:
    document = fitz.open()
    document.new_page()
    data = document.tobytes()
    document.close()
    return data
