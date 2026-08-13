"""Documents + knowledge-base routes behind FF_V2_TABLE_FACTS (P2)."""

from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.api.auth import require_authenticated_or_api_key
from app.api import upload_security
from app.application.ingestion_service import IngestionService
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.job_store import InMemoryIngestionJobStore
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.models import TableFact
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.main import app
from app.tests._report_export_fixtures import report_principal

client = TestClient(app)

COLLECTION = "kb_default"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_TYPE = "application/pdf"


def _enable(container: Container) -> None:
    app.dependency_overrides[require_flag("table_facts")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
        "kb-creator"
    )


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
        assert response.json()["owner_actor_id"] == "kb-creator"
        assert response.json()["owner_display_name"] == "kb-creator"
        assert client.get("/api/knowledge-bases").json()[0]["kb_id"] == "kb1"
    finally:
        app.dependency_overrides.clear()


def test_list_kbs_hides_resources_owned_by_other_non_admin_users():
    container = Container()
    _enable(container)
    container.kb_registry.create("shared", "Shared")
    container.kb_registry.create("owned", "Owned", owner_actor_id="kb-creator")
    container.kb_registry.create("other", "Other", owner_actor_id="another-user")
    try:
        response = client.get("/api/knowledge-bases")

        assert response.status_code == 200
        assert {item["kb_id"] for item in response.json()} == {"shared", "owned"}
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


def test_sync_upload_persists_terminal_state_to_copying_job_store(tmp_path: Path):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.jobs = _CopyingJobStore()
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")

        response = _post_file("durable.txt", _text_bytes("durable-status"), "text/plain")

        assert response.status_code == 200
        body = response.json()
        stored = container.jobs.get(body["job_id"])
        assert stored is not None
        assert stored.status is IngestionStatus.ready
        assert stored.stage == IngestionStatus.ready.value
        assert stored.progress == 100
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


def test_upload_duplicate_same_kb_returns_409_without_new_artifacts(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    spy = SpyEmbedder()
    _install_vector_store(container, InMemoryVectorStore(embedder=spy))
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        payload = _text_bytes("duplicate-alpha")

        first = _post_file("alpha.txt", payload, "text/plain")
        assert first.status_code == 200
        first_body = first.json()
        assert first_body["content_hash"] == _sha256(payload)
        job_count = len(container.jobs)
        vector_count = container.vector_store.count(COLLECTION)
        embed_calls = spy.document_calls
        stored_files = _stored_files(upload_root)

        duplicate = _post_file("renamed-alpha.txt", payload, "text/plain")

        assert duplicate.status_code == 409
        assert duplicate.json()["detail"] == {
            "code": "duplicate_content",
            "message": "该内容已存在于文件 alpha.txt",
            "existing_file_id": first_body["file_id"],
            "existing_file_name": "alpha.txt",
        }
        assert len(container.jobs) == job_count
        assert container.vector_store.count(COLLECTION) == vector_count
        assert spy.document_calls == embed_calls
        assert _stored_files(upload_root) == stored_files
    finally:
        app.dependency_overrides.clear()


def test_upload_duplicate_bytes_allowed_in_different_kb(tmp_path: Path):
    container, _upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        container.kb_registry.create("kb2", "Another KB")
        payload = _text_bytes("cross-kb-allowed")

        assert _post_file("same.txt", payload, "text/plain").status_code == 200
        response = _post_file_to("kb2", "same-again.txt", payload, "text/plain")

        assert response.status_code == 200
        assert response.json()["kb_id"] == "kb2"
    finally:
        app.dependency_overrides.clear()


def test_failed_job_content_hash_does_not_block_retry(tmp_path: Path):
    container, _upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        payload = _text_bytes("retry-after-failed")
        container.jobs["failed-job"] = IngestionJob(
            job_id="failed-job",
            kb_id="kb1",
            file_id="failed-file",
            file_name="failed.txt",
            content_type="text/plain",
            status=IngestionStatus.failed,
            error="prior parse failed",
            content_hash=_sha256(payload),
        )

        response = _post_file("retry.txt", payload, "text/plain")

        assert response.status_code == 200
        assert response.json()["file_id"] != "failed-file"
        assert response.json()["content_hash"] == _sha256(payload)
    finally:
        app.dependency_overrides.clear()


def test_rename_file_updates_job_and_vector_metadata_without_reembedding(tmp_path: Path):
    container, _upload_root = _container_with_upload_root(tmp_path)
    spy = SpyEmbedder()
    _install_vector_store(container, InMemoryVectorStore(embedder=spy))
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("before.txt", _text_bytes("rename-marker"), "text/plain")
        assert response.status_code == 200
        body = response.json()
        embed_calls = spy.document_calls

        renamed = client.patch(
            f"/api/knowledge-bases/kb1/files/{body['file_id']}",
            json={"file_name": "after.txt"},
        )

        assert renamed.status_code == 200
        assert renamed.json()["file_name"] == "after.txt"
        assert container.jobs[body["job_id"]].file_name == "after.txt"
        records = container.vector_store.list_by_file(COLLECTION, body["file_id"])
        assert records
        assert {record.metadata["file_name"] for record in records} == {"after.txt"}
        assert spy.document_calls == embed_calls
        evidence = container.retrieval_planner.plan("rename-marker", "kb1").items
        assert any(item.file_name == "after.txt" for item in evidence)
    finally:
        app.dependency_overrides.clear()


def test_rename_file_validates_body_and_unknown_file(tmp_path: Path):
    container, _upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")

        missing = client.patch(
            "/api/knowledge-bases/kb1/files/missing-file",
            json={"file_name": "new.txt"},
        )
        empty = client.patch(
            "/api/knowledge-bases/kb1/files/missing-file",
            json={"file_name": ""},
        )
        too_long = client.patch(
            "/api/knowledge-bases/kb1/files/missing-file",
            json={"file_name": f"{'a' * 513}.txt"},
        )

        assert missing.status_code == 404
        assert empty.status_code == 422
        assert too_long.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_replace_file_reuses_identity_clears_old_chunks_and_supports_async(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        old_payload = _text_bytes("old-marker")
        new_payload = _text_bytes("new-marker")
        third_payload = _text_bytes("async-marker")

        first = _post_file("original.txt", old_payload, "text/plain")
        assert first.status_code == 200
        first_body = first.json()
        file_id = first_body["file_id"]
        job_id = first_body["job_id"]
        assert _records_for_file(container, file_id)

        replaced = _replace_file(file_id, "incoming.txt", new_payload)

        assert replaced.status_code == 200
        replaced_body = replaced.json()
        assert replaced_body["job_id"] == job_id
        assert replaced_body["file_id"] == file_id
        assert replaced_body["file_name"] == "original.txt"
        assert replaced_body["content_hash"] == _sha256(new_payload)
        assert replaced_body["content_hash"] != first_body["content_hash"]
        texts = [record.text for record in _records_for_file(container, file_id)]
        assert any("new-marker" in text for text in texts)
        assert all("old-marker" not in text for text in texts)
        assert len(_stored_files(upload_root)) == 1

        same_content = _replace_file(file_id, "same.txt", new_payload)
        assert same_content.status_code == 409
        assert same_content.json()["detail"] == {
            "code": "duplicate_content",
            "message": "内容与现有文件一致，无需替换",
            "existing_file_id": file_id,
            "existing_file_name": "original.txt",
        }

        queued = _replace_file(file_id, "async.txt", third_payload, async_mode=True)
        assert queued.status_code == 200
        polled = client.get(f"/api/documents/{job_id}")
        assert polled.status_code == 200
        assert polled.json()["status"] == "ready"
        assert polled.json()["content_hash"] == _sha256(third_payload)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("replacement_name", ["replacement.txt", "replacement.md"])
def test_replace_failure_restores_old_file_and_all_derived_state(
    tmp_path: Path, replacement_name: str
):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        old_payload = _text_bytes("old-stable-marker")
        first = _post_file("original.txt", old_payload, "text/plain")
        assert first.status_code == 200
        original = first.json()
        file_id = original["file_id"]
        old_records = [record.model_copy(deep=True) for record in _records_for_file(container, file_id)]
        old_fact = TableFact(
            fact_id=f"{file_id}:old-fact",
            kb_id="kb1",
            file_id=file_id,
            table_id="old-table",
            row_id="old-row",
            company="Stable Co",
            product_model="OLD-1",
            row_text="Stable Co OLD-1",
        )
        container.table_fact_repo.add_many([old_fact])
        old_quality = dict(container.file_quality_stats[file_id])
        container.ingestion_service._retrieval_verifier = _FailingVerifier()

        replaced = _replace_file(
            file_id,
            replacement_name,
            _text_bytes("new-failing-marker"),
        )

        assert replaced.status_code == 409
        assert replaced.json()["detail"]["code"] == "replacement_ingestion_failed"
        assert container.file_store.read("kb1", file_id) == old_payload
        assert container.file_store.exists("kb1", file_id, suffix=".txt")
        assert not container.file_store.exists("kb1", file_id, suffix=".md")
        assert len(_stored_files(upload_root)) == 1
        restored_job = container.jobs[original["job_id"]]
        assert restored_job.status is IngestionStatus.ready
        assert restored_job.content_hash == original["content_hash"]
        assert container.file_quality_stats[file_id] == old_quality
        assert [record.model_dump() for record in _records_for_file(container, file_id)] == [
            record.model_dump() for record in old_records
        ]
        assert [fact.fact_id for fact in container.table_fact_repo.all("kb1")] == [
            old_fact.fact_id
        ]
    finally:
        app.dependency_overrides.clear()


def test_replace_rejects_staging_target_before_mutating_active_raw_or_job(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        old_payload = _text_bytes("active-old-marker")
        first = _post_file("original.txt", old_payload, "text/plain")
        assert first.status_code == 200
        original = first.json()
        file_id = original["file_id"]
        old_records = [record.model_dump() for record in _records_for_file(container, file_id)]
        container.ingestion_service._collection_resolver = lambda _kb_id: "kb_kb1_staging"

        replaced = _replace_file(file_id, "replacement.txt", _text_bytes("staged-new-marker"))

        assert replaced.status_code == 409
        assert replaced.json()["detail"]["code"] == "replacement_requires_active_index_rebuild"
        assert container.file_store.read("kb1", file_id) == old_payload
        assert len(_stored_files(upload_root)) == 1
        assert container.jobs[original["job_id"]].content_hash == original["content_hash"]
        assert [record.model_dump() for record in _records_for_file(container, file_id)] == old_records
        assert container.vector_store.list_by_file("kb_kb1_staging", file_id) == []
    finally:
        app.dependency_overrides.clear()


def test_replace_invalid_metadata_does_not_mutate_any_existing_state(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        old_payload = _text_bytes("metadata-old-marker")
        first = _post_file("original.txt", old_payload, "text/plain")
        assert first.status_code == 200
        original = first.json()
        file_id = original["file_id"]
        old_job = container.jobs[original["job_id"]].model_copy(deep=True)
        old_records = [record.model_dump() for record in _records_for_file(container, file_id)]
        old_fact = TableFact(
            fact_id=f"{file_id}:metadata-fact",
            kb_id="kb1",
            file_id=file_id,
            table_id="t1",
            row_id="r1",
            row_text="stable metadata fact",
        )
        container.table_fact_repo.add_many([old_fact])
        old_quality = dict(container.file_quality_stats[file_id])

        response = client.post(
            f"/api/knowledge-bases/kb1/files/{file_id}/replace",
            files={
                "file": (
                    "replacement.txt",
                    _text_bytes("metadata-new-marker"),
                    "text/plain",
                )
            },
            data={"knowledge_metadata_json": "{not-json"},
        )

        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "invalid_product_knowledge_metadata"
        assert container.file_store.read("kb1", file_id) == old_payload
        assert len(_stored_files(upload_root)) == 1
        assert container.jobs[old_job.job_id] == old_job
        assert container.file_quality_stats[file_id] == old_quality
        assert [record.model_dump() for record in _records_for_file(container, file_id)] == old_records
        assert [fact.fact_id for fact in container.table_fact_repo.all("kb1")] == [old_fact.fact_id]
    finally:
        app.dependency_overrides.clear()


def test_upload_invalid_metadata_creates_no_raw_or_job(tmp_path: Path):
    container, upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")

        response = client.post(
            "/api/knowledge-bases/kb1/documents",
            files={"file": ("new.txt", _text_bytes("invalid-new-marker"), "text/plain")},
            data={"knowledge_metadata_json": "[]"},
        )

        assert response.status_code == 422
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
    return _post_file_to("kb1", file_name, data, content_type)


def _post_file_to(kb_id: str, file_name: str, data: bytes, content_type: str):
    return client.post(
        f"/api/knowledge-bases/{kb_id}/documents",
        files={"file": (file_name, data, content_type)},
    )


def _replace_file(file_id: str, file_name: str, data: bytes, *, async_mode: bool = False):
    return client.post(
        f"/api/knowledge-bases/kb1/files/{file_id}/replace",
        files={"file": (file_name, data, "text/plain")},
        data={"async_mode": "true" if async_mode else "false"},
    )


def _stored_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return [path for path in root.rglob("*") if path.is_file()]


def _records(container: Container):
    return list(container.vector_store._collections.get(COLLECTION, {}).values())


def _records_for_file(container: Container, file_id: str):
    return container.vector_store.list_by_file(COLLECTION, file_id)


def _text_bytes(marker: str) -> bytes:
    text = (
        f"{marker} evidence paragraph has enough searchable text for deterministic "
        "chunking and retrieval in the document route."
    )
    return text.encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SpyEmbedder:
    def __init__(self) -> None:
        self.document_calls = 0
        self.query_calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.document_calls += 1
        return [[1.0] for _text in texts]

    def embed_query(self, text: str) -> list[float]:
        self.query_calls += 1
        return [1.0]


class _FailingVerifier:
    def verify(self, _request):
        raise RuntimeError("forced API verification failure")


class _CopyingJobStore(InMemoryIngestionJobStore):
    """Models durable stores, which do not retain the caller's object identity."""

    def __setitem__(self, job_id: str, job: IngestionJob) -> None:
        super().__setitem__(job_id, job.model_copy(deep=True))


def _install_vector_store(container: Container, vector_store: InMemoryVectorStore) -> None:
    container.vector_store = vector_store
    container.ingestion_service = IngestionService(
        container.parser_router,
        container.vector_store,
        container.table_fact_repo,
        collection=COLLECTION,
        collection_resolver=container.collection_for_kb,
        mapping_resolution=container.mapping_resolution,
    )
    container.retrieval_planner = RetrievalPlanner(
        container.table_fact_repo,
        container.vector_store,
        collection=COLLECTION,
        collection_resolver=container.collection_for_kb,
    )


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
