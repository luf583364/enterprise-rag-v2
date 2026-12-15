"""Documents + knowledge-base routes behind FF_V2_TABLE_FACTS (P2)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.api import documents as documents_api
from app.api import upload_security
from app.api.auth import (
    get_identity_service,
    optional_authenticated_or_api_key,
    require_authenticated_or_api_key,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.authorization.capabilities import capabilities_for_roles
from app.application.ingestion.ingestion_service import IngestionService
from app.application.bootstrap.container import Container, get_container
from app.core.config import get_settings
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.job_store import InMemoryIngestionJobStore
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.knowledge_base.change_jobs import (
    AddDocumentChange,
    KnowledgeBaseChangeJob,
    RenameDocumentChange,
    ReplaceDocumentChange,
)
from app.domain.knowledge_base.errors import KnowledgeBaseBaselineRequiredError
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
    app.dependency_overrides[optional_authenticated_or_api_key] = lambda: report_principal(
        "kb-creator", UserRole.ADMIN
    )

    def resolve(principal: IdentityPrincipal) -> AuthorizationContext:
        capabilities = capabilities_for_roles((principal.role.value,))
        if principal.user_id == "kb-creator":
            capabilities = capabilities | frozenset({"knowledge.kb.manage"})
        return AuthorizationContext(
            actor_id=principal.user_id,
            actor_username=principal.username,
            user_status=UserStatus.ACTIVE,
            role_keys=("test-role",),
            capability_keys=capabilities,
            authorization_revision=1,
        )

    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=SimpleNamespace(resolve=resolve)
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


def test_upload_blank_pdf_returns_no_text_evidence_without_empty_index(tmp_path: Path):
    container, _upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "Carbon KB")
        response = _post_file("scan.pdf", _blank_pdf_bytes(), PDF_TYPE)

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "failed"
        assert "NO_TEXT_EVIDENCE" in body["error"]
        assert container.vector_store.count(COLLECTION) == 0
        assert container.table_fact_repo.all("kb1") == []
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("name", "media_type"), [("broken.txt", "text/plain"), ("broken.md", "text/markdown")]
)
def test_text_decode_failure_is_returned_and_persisted_by_upload(tmp_path, name, media_type):
    container, _upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    try:
        container.kb_registry.create("kb1", "KB")
        response = _post_file(
            name, b"A readable prefix of a corrupted document.\n\xff\xfe\xff", media_type
        )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "failed"
        assert "另存为 UTF-8" in body["error"]
        assert container.jobs[body["job_id"]].error == body["error"]
        assert (
            container.vector_store.count(container.ingestion_service.collection_for_kb("kb1")) == 0
        )
    finally:
        app.dependency_overrides.clear()


def test_ambiguous_xlsx_upload_preserves_review_location_without_indexing(tmp_path: Path):
    container, _upload_root = _container_with_upload_root(tmp_path)
    _enable(container)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "台账"
    worksheet.append(["岗位", "负责人", None, "项目", "阶段"])
    worksheet.append(["仓库", "张三", None, "盘点", "完成"])
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    try:
        container.kb_registry.create("kb1", "KB")
        response = _post_file("review.xlsx", buffer.getvalue(), XLSX_TYPE)

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "failed"
        assert "review.xlsx" in body["error"] and "台账!A1:E2" in body["error"]
        assert "人工确认" in body["error"]
        assert container.jobs[body["job_id"]].error == body["error"]
        assert (
            container.vector_store.count(container.ingestion_service.collection_for_kb("kb1")) == 0
        )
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


@pytest.mark.parametrize("release_pipeline", [False, True])
def test_rtf_renamed_to_markdown_is_rejected_before_ingestion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    release_pipeline: bool,
):
    container, upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    if release_pipeline:
        service = _FakeChangeService()
        _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    try:
        response = _post_file(
            "manual.md", b"\xef\xbb\xbf\n{\\rtf1\\ansi Training manual}", "text/markdown"
        )
        assert response.status_code == 415
        assert response.json()["detail"]["code"] == "FILE_SIGNATURE_MISMATCH"
        assert container.jobs == {}
        assert _stored_files(upload_root) == []
        if release_pipeline:
            assert service.calls == []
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
        old_records = [
            record.model_copy(deep=True) for record in _records_for_file(container, file_id)
        ]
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
        assert [fact.fact_id for fact in container.table_fact_repo.all("kb1")] == [old_fact.fact_id]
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
        assert [
            record.model_dump() for record in _records_for_file(container, file_id)
        ] == old_records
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
        assert [
            record.model_dump() for record in _records_for_file(container, file_id)
        ] == old_records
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


def test_release_pipeline_upload_avoids_every_legacy_write_and_echoes_generated_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    container, upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    service = _FakeChangeService()
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)

    def legacy_write(*_args, **_kwargs):
        raise AssertionError("release pipeline called a legacy write")

    monkeypatch.setattr(container.file_store, "save", legacy_write)
    monkeypatch.setattr(container.file_store, "set_enabled", legacy_write)
    monkeypatch.setattr(container.ingestion_service, "ingest", legacy_write)
    try:
        response = _post_file("candidate.txt", _text_bytes("candidate"), "text/plain")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "pending_activation"
        assert payload["stage"] == "pending_activation"
        assert payload["job_id"] == payload["change_job_id"]
        assert payload["content_version_id"] == "content-1"
        assert payload["idempotency_key"] == response.headers["idempotency-key"]
        assert payload["file_name"] == "candidate.txt"
        assert len(payload["idempotency_key"]) > 0
        assert len(container.jobs) == 0
        assert _stored_files(upload_root) == []
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_upload_idempotency_replays_same_candidate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    service = _FakeChangeService()
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    headers = {"Idempotency-Key": "upload-replay-1"}
    try:
        first = client.post(
            "/api/knowledge-bases/kb1/documents",
            headers=headers,
            files={"file": ("candidate.txt", _text_bytes("same"), "text/plain")},
        )
        second = client.post(
            "/api/knowledge-bases/kb1/documents",
            headers=headers,
            files={"file": ("candidate.txt", _text_bytes("same"), "text/plain")},
        )

        assert first.status_code == second.status_code == 200
        assert first.json()["job_id"] == second.json()["job_id"]
        assert first.json()["content_version_id"] == second.json()["content_version_id"]
        assert first.json()["idempotency_key"] == "upload-replay-1"
        assert second.headers["idempotency-key"] == "upload-replay-1"
        assert len(service.jobs) == 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("data", "expected_code"),
    [
        ({"doc_company": "Acme"}, "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNSUPPORTED_INPUT"),
        (
            {"knowledge_metadata_json": '{"document_type":"policy"}'},
            "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNSUPPORTED_INPUT",
        ),
    ],
)
def test_release_pipeline_rejects_unsupported_legacy_metadata_before_service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    data: dict[str, str],
    expected_code: str,
):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    service = _FakeChangeService()
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    try:
        response = client.post(
            "/api/knowledge-bases/kb1/documents",
            data=data,
            files={"file": ("candidate.txt", _text_bytes("unsupported"), "text/plain")},
        )

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == expected_code
        assert service.calls == []
        assert len(container.jobs) == 0
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_baseline_and_missing_service_fail_closed_without_payload_leak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    _enable_release_pipeline(monkeypatch, container, _BaselineRequiredService())
    _enable(container)
    try:
        baseline = _post_file("candidate.txt", _text_bytes("baseline"), "text/plain")
        assert baseline.status_code == 409
        assert baseline.json()["detail"] == {
            "code": "KNOWLEDGE_BASE_BASELINE_REQUIRED",
            "message": "knowledge base change rejected",
        }
        assert "Traceback" not in baseline.text

        delattr(container, "knowledge_base_change_service")
        missing = _post_file("candidate.txt", _text_bytes("missing"), "text/plain")
        assert missing.status_code == 503
        assert missing.json()["detail"]["code"] == ("KNOWLEDGE_BASE_RELEASE_PIPELINE_UNAVAILABLE")
        assert len(container.jobs) == 0
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_replace_and_rename_return_pending_candidate_projection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    service = _FakeChangeService()
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    try:
        replaced = client.post(
            "/api/knowledge-bases/kb1/files/document-1/replace",
            headers={"Idempotency-Key": "replace-1"},
            files={"file": ("replacement.txt", _text_bytes("replacement"), "text/plain")},
        )
        renamed = client.patch(
            "/api/knowledge-bases/kb1/files/document-1",
            headers={"Idempotency-Key": "rename-1"},
            json={"file_name": "renamed.txt"},
        )

        assert replaced.status_code == renamed.status_code == 200
        assert replaced.json()["status"] == "pending_activation"
        assert replaced.json()["file_id"] == "document-1"
        assert replaced.json()["idempotency_key"] == "replace-1"
        assert renamed.json()["status"] == "pending_activation"
        assert renamed.json()["file_name"] == "renamed.txt"
        assert renamed.json()["idempotency_key"] == "rename-1"
        assert len(container.jobs) == 0
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_candidate_job_and_logs_are_readable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    service = _FakeChangeService()
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    try:
        created = client.post(
            "/api/knowledge-bases/kb1/documents",
            headers={"Idempotency-Key": "candidate-get-1"},
            files={"file": ("candidate.txt", _text_bytes("get"), "text/plain")},
        )
        job_id = created.json()["job_id"]

        job = client.get(f"/api/documents/{job_id}")
        logs = client.get(f"/api/documents/{job_id}/logs")

        assert job.status_code == logs.status_code == 200
        assert job.json()["change_job_id"] == job_id
        assert job.json()["status"] == "pending_activation"
        assert "idempotency_key" not in job.json()
        assert logs.json()[0]["stage"] == "pending_activation"
        assert "candidate-get-1" not in logs.text
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_flag_off_keeps_legacy_upload_path(
    tmp_path: Path,
):
    container, upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    container.knowledge_base_change_service = _FailIfCalledChangeService()
    _enable(container)
    try:
        response = _post_file("legacy.txt", _text_bytes("legacy"), "text/plain")

        assert response.status_code == 200
        assert response.json()["status"] == "ready"
        assert "change_job_id" not in response.json()
        assert len(container.jobs) == 1
        assert len(_stored_files(upload_root)) == 1
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_flag_off_keeps_anonymous_legacy_writes_and_job_reads(
    tmp_path: Path,
):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB", owner_actor_id="another-user")
    _enable(container)
    app.dependency_overrides[optional_authenticated_or_api_key] = lambda: None
    try:
        uploaded = _post_file("legacy.txt", _text_bytes("legacy-v1"), "text/plain")
        job_id = uploaded.json()["job_id"]
        file_id = uploaded.json()["file_id"]

        fetched = client.get(f"/api/documents/{job_id}")
        logs = client.get(f"/api/documents/{job_id}/logs")
        renamed = client.patch(
            f"/api/knowledge-bases/kb1/files/{file_id}",
            json={"file_name": "renamed.txt"},
        )
        replaced = _replace_file(
            file_id,
            "replacement.txt",
            _text_bytes("legacy-v2"),
        )

        assert uploaded.status_code == 200
        assert fetched.status_code == 200
        assert logs.status_code == 200
        assert renamed.status_code == 200
        assert replaced.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_table_fact_route_uses_runtime_document_availability_when_present():
    container = Container()
    _enable(container)
    container.table_fact_repo.add_many(
        [
            TableFact(
                fact_id="fact-hidden",
                kb_id="kb1",
                file_id="document-hidden",
                table_id="table-1",
                row_id="row-1",
                company="Acme",
                product_model="model-hidden",
                row_text="must be hidden",
            )
        ]
    )
    seen: list[tuple[str, str]] = []
    container.document_available = lambda kb_id, file_id: seen.append((kb_id, file_id)) or False
    try:
        response = client.get(
            "/api/knowledge-bases/kb1/table-facts",
            params={"company": "Acme"},
        )

        assert response.status_code == 200
        assert response.json() == []
        assert seen == [("kb1", "document-hidden")]
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_table_facts_fail_closed_without_runtime_availability(
    monkeypatch: pytest.MonkeyPatch,
):
    container = Container()
    _enable_release_pipeline(monkeypatch, container, SimpleNamespace())
    _enable(container)
    container.kb_registry.create("kb1", "KB")
    container.document_available = None
    container.table_fact_repo.add_many(
        [
            TableFact(
                fact_id="fact-must-not-fallback",
                kb_id="kb1",
                file_id="legacy-enabled-by-default",
                table_id="table-1",
                row_id="row-1",
                company="Acme",
                product_model="must-not-leak",
                row_text="must not leak through the legacy file-state fallback",
            )
        ]
    )
    try:
        response = client.get(
            "/api/knowledge-bases/kb1/table-facts",
            params={"company": "Acme"},
        )

        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("principal", "expected_status"),
    [
        (None, 401),
        (report_principal("other", UserRole.ANALYST), 403),
        (report_principal("owner", UserRole.ANALYST), 200),
        (report_principal("admin", UserRole.ADMIN), 200),
    ],
)
def test_release_pipeline_table_facts_require_admin_or_exact_owner(
    monkeypatch: pytest.MonkeyPatch,
    principal: IdentityPrincipal | None,
    expected_status: int,
):
    container = Container()
    container.kb_registry.create("kb1", "KB", owner_actor_id="owner")
    _enable_release_pipeline(monkeypatch, container, SimpleNamespace())
    _enable(container)
    container.document_available = lambda _kb_id, _file_id: True
    container.table_fact_repo.add_many(
        [
            TableFact(
                fact_id="fact-auth",
                kb_id="kb1",
                file_id="document-1",
                table_id="table-1",
                row_id="row-1",
                company="Acme",
                product_model="A-1",
            )
        ]
    )
    app.dependency_overrides[optional_authenticated_or_api_key] = lambda: principal
    try:
        response = client.get(
            "/api/knowledge-bases/kb1/table-facts",
            params={"company": "Acme"},
        )

        assert response.status_code == expected_status
        if expected_status == 200:
            assert [item["fact_id"] for item in response.json()] == ["fact-auth"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("operation", ["upload", "replace", "rename"])
def test_release_pipeline_writes_require_identity_before_service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB", owner_actor_id="owner")
    service = _FakeChangeService()
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    app.dependency_overrides[optional_authenticated_or_api_key] = lambda: None
    try:
        if operation == "upload":
            response = client.post(
                "/api/knowledge-bases/kb1/documents",
                files={"file": ("candidate.txt", _text_bytes("auth"), "text/plain")},
            )
        elif operation == "replace":
            response = client.post(
                "/api/knowledge-bases/kb1/files/document-1/replace",
                files={"file": ("candidate.txt", _text_bytes("auth"), "text/plain")},
            )
        else:
            response = client.patch(
                "/api/knowledge-bases/kb1/files/document-1",
                json={"file_name": "renamed.txt"},
            )

        assert response.status_code == 401
        assert service.calls == []
        assert container.jobs == {}
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("kb_owner", "principal_id", "role", "expected_status"),
    [
        ("owner", "owner", UserRole.ANALYST, 403),
        ("owner", "other", UserRole.ANALYST, 403),
        ("owner", "admin", UserRole.ADMIN, 200),
        (None, "owner", UserRole.ANALYST, 403),
    ],
)
def test_release_pipeline_write_requires_management_capability_and_resource_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kb_owner: str | None,
    principal_id: str,
    role: UserRole,
    expected_status: int,
):
    container, _upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB", owner_actor_id=kb_owner)
    service = _FakeChangeService()
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    app.dependency_overrides[optional_authenticated_or_api_key] = lambda: report_principal(
        principal_id, role
    )
    try:
        response = client.post(
            "/api/knowledge-bases/kb1/documents",
            files={"file": ("candidate.txt", _text_bytes("owner"), "text/plain")},
        )

        assert response.status_code == expected_status
        assert len(service.calls) == int(expected_status == 200)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "path",
    [
        "/api/documents/candidate-1",
        "/api/documents/candidate-1/logs",
    ],
)
def test_release_pipeline_candidate_reads_require_identity_and_exact_owner(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
):
    container = Container()
    container.kb_registry.create("kb1", "KB", owner_actor_id="owner")
    candidate = _candidate_job("kb1", "candidate-1", "candidate-secret-key")
    store = _FakeChangeStore({("kb1", "candidate-1"): candidate})
    _enable_release_pipeline(monkeypatch, container, SimpleNamespace(store=store))
    _enable(container)
    try:
        app.dependency_overrides[optional_authenticated_or_api_key] = lambda: None
        anonymous = client.get(path)
        app.dependency_overrides[optional_authenticated_or_api_key] = lambda: report_principal(
            "other", UserRole.ANALYST
        )
        other_owner = client.get(path)
        app.dependency_overrides[optional_authenticated_or_api_key] = lambda: report_principal(
            "owner", UserRole.ANALYST
        )
        owner = client.get(path)

        assert anonymous.status_code == 401
        assert other_owner.status_code == 403
        assert owner.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_candidate_rejects_duplicate_job_id_across_kbs(
    monkeypatch: pytest.MonkeyPatch,
):
    container = Container()
    container.kb_registry.create("kb1", "KB One", owner_actor_id="owner")
    container.kb_registry.create("kb2", "KB Two", owner_actor_id="owner")
    store = _FakeChangeStore(
        {
            ("kb1", "shared-job"): _candidate_job("kb1", "shared-job", "key-1"),
            ("kb2", "shared-job"): _candidate_job("kb2", "shared-job", "key-2"),
        }
    )
    _enable_release_pipeline(monkeypatch, container, SimpleNamespace(store=store))
    _enable(container)
    try:
        response = client.get("/api/documents/shared-job")

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == ("KNOWLEDGE_BASE_CHANGE_JOB_SCOPE_AMBIGUOUS")
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("path_suffix", ["", "/logs"])
def test_release_pipeline_rejects_candidate_and_legacy_job_id_collision(
    monkeypatch: pytest.MonkeyPatch,
    path_suffix: str,
):
    container = Container()
    container.kb_registry.create("kb1", "KB One", owner_actor_id="owner")
    container.kb_registry.create("kb2", "KB Two", owner_actor_id="owner")
    container.jobs["shared-job"] = IngestionJob(
        job_id="shared-job",
        kb_id="kb1",
        file_id="legacy-file",
        file_name="legacy.txt",
        content_type="text/plain",
        status=IngestionStatus.ready,
        content_hash=_sha256(b"legacy"),
    )
    candidate = _candidate_job("kb2", "shared-job", "candidate-key")
    store = _FakeChangeStore({("kb2", "shared-job"): candidate})
    _enable_release_pipeline(monkeypatch, container, SimpleNamespace(store=store))
    _enable(container)
    app.dependency_overrides[optional_authenticated_or_api_key] = lambda: report_principal(
        "owner", UserRole.ANALYST
    )
    try:
        response = client.get(f"/api/documents/shared-job{path_suffix}")

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == ("KNOWLEDGE_BASE_CHANGE_JOB_SCOPE_AMBIGUOUS")
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("failure", ["missing_store", "wrong_binding", "malformed"])
def test_release_pipeline_candidate_store_failures_are_typed_503(
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
):
    container = Container()
    container.kb_registry.create("kb1", "KB", owner_actor_id="owner")
    if failure == "missing_store":
        service = SimpleNamespace()
    elif failure == "wrong_binding":
        candidate = _candidate_job("kb2", "other-job", "secret-wrong-binding")
        service = SimpleNamespace(store=_FakeChangeStore({("kb1", "candidate-1"): candidate}))
    else:
        malformed = KnowledgeBaseChangeJob.model_construct(
            change_job_id="candidate-1",
            kb_id="kb1",
            idempotency_key="secret-malformed",
            change=SimpleNamespace(document_id="document-1"),
        )
        service = SimpleNamespace(store=_FakeChangeStore({("kb1", "candidate-1"): malformed}))
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    no_raise_client = TestClient(app, raise_server_exceptions=False)
    try:
        response = no_raise_client.get("/api/documents/candidate-1")

        assert response.status_code == 503
        assert response.json()["detail"] == {
            "code": "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNAVAILABLE",
            "message": "knowledge base change unavailable",
        }
        assert "secret" not in response.text.lower()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("value", ["key\x00tail", "key\ntail", "key\r\ntail", "key\x7ftail"])
def test_release_pipeline_rejects_control_characters_in_idempotency_key(value: str):
    with pytest.raises(HTTPException) as exc_info:
        documents_api._prepare_idempotency_key(value)

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["code"] == "INVALID_IDEMPOTENCY_KEY"


def test_release_pipeline_malformed_service_job_is_sanitized_before_projection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    container, upload_root = _container_with_upload_root(tmp_path)
    container.kb_registry.create("kb1", "KB")
    service = _MalformedChangeService()
    _enable_release_pipeline(monkeypatch, container, service)
    _enable(container)
    no_raise_client = TestClient(app, raise_server_exceptions=False)
    try:
        response = no_raise_client.post(
            "/api/knowledge-bases/kb1/documents",
            files={"file": ("candidate.txt", _text_bytes("malformed"), "text/plain")},
        )

        assert response.status_code == 503
        assert response.json()["detail"] == {
            "code": "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNAVAILABLE",
            "message": "knowledge base change unavailable",
        }
        assert "MALFORMED_SECRET" not in response.text
        assert container.jobs == {}
        assert _stored_files(upload_root) == []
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


def _enable_release_pipeline(
    monkeypatch: pytest.MonkeyPatch,
    container: Container,
    service: object,
) -> None:
    monkeypatch.setenv("FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE", "true")
    get_settings.cache_clear()
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_service = service
    store = getattr(service, "store", None)
    if store is not None:
        container.knowledge_base_change_store = store


class _FakeChangeStore:
    def __init__(self, jobs: dict[tuple[str, str], KnowledgeBaseChangeJob]) -> None:
        self._jobs = jobs

    def get(self, kb_id: str, change_job_id: str) -> KnowledgeBaseChangeJob | None:
        return self._jobs.get((kb_id, change_job_id))


class _FakeChangeService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.jobs: dict[tuple[str, str, str], KnowledgeBaseChangeJob] = {}
        self._jobs_by_id: dict[tuple[str, str], KnowledgeBaseChangeJob] = {}
        self.store = _FakeChangeStore(self._jobs_by_id)

    def add_document(
        self,
        kb_id: str,
        *,
        idempotency_key: str,
        content: bytes,
        display_name: str,
        media_type: str,
    ) -> KnowledgeBaseChangeJob:
        del media_type
        content_hash = _sha256(content)
        return self._job(
            "add",
            kb_id,
            idempotency_key,
            AddDocumentChange(
                document_id="document-1",
                revision_id="revision-1",
                content_hash=content_hash,
                display_name=display_name,
            ),
        )

    def replace_document(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
        content: bytes,
        media_type: str,
    ) -> KnowledgeBaseChangeJob:
        del media_type
        return self._job(
            "replace",
            kb_id,
            idempotency_key,
            ReplaceDocumentChange(
                document_id=document_id,
                base_revision_id="revision-1",
                revision_id="revision-2",
                content_hash=_sha256(content),
            ),
            base_content_version_id="content-base",
        )

    def rename_document(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
        display_name: str,
    ) -> KnowledgeBaseChangeJob:
        return self._job(
            "rename",
            kb_id,
            idempotency_key,
            RenameDocumentChange(document_id=document_id, display_name=display_name),
            base_content_version_id="content-base",
        )

    def _job(
        self,
        method: str,
        kb_id: str,
        idempotency_key: str,
        change: AddDocumentChange | ReplaceDocumentChange | RenameDocumentChange,
        *,
        base_content_version_id: str | None = None,
    ) -> KnowledgeBaseChangeJob:
        self.calls.append((method, kb_id, idempotency_key))
        key = (method, kb_id, idempotency_key)
        existing = self.jobs.get(key)
        if existing is not None:
            return existing
        now = datetime.now(timezone.utc)
        number = len(self.jobs) + 1
        job = KnowledgeBaseChangeJob(
            change_job_id=f"change-{number}",
            kb_id=kb_id,
            idempotency_key=idempotency_key,
            status="succeeded",
            change=change,
            attempt_count=1,
            max_attempts=3,
            base_content_version_id=base_content_version_id,
            result_content_version_id=f"content-{number}",
            created_at=now,
            updated_at=now,
            started_at=now,
            completed_at=now,
        )
        self.jobs[key] = job
        self._jobs_by_id[(kb_id, job.change_job_id)] = job
        return job


class _BaselineRequiredService:
    def add_document(self, *_args, **_kwargs):
        raise KnowledgeBaseBaselineRequiredError()


class _MalformedChangeService:
    def add_document(self, *_args, **_kwargs):
        return KnowledgeBaseChangeJob.model_construct(
            change_job_id="malformed-job",
            kb_id="kb1",
            idempotency_key="MALFORMED_SECRET",
            change=SimpleNamespace(document_id="document-1"),
        )


class _FailIfCalledChangeService:
    def __getattr__(self, name: str):
        raise AssertionError(f"flag-off path touched change service: {name}")


def _candidate_job(kb_id: str, change_job_id: str, idempotency_key: str):
    now = datetime.now(timezone.utc)
    return KnowledgeBaseChangeJob(
        change_job_id=change_job_id,
        kb_id=kb_id,
        idempotency_key=idempotency_key,
        status="succeeded",
        change=AddDocumentChange(
            document_id=f"document-{kb_id}",
            revision_id=f"revision-{kb_id}",
            content_hash="a" * 64,
            display_name=f"{kb_id}.txt",
        ),
        attempt_count=1,
        max_attempts=3,
        result_content_version_id=f"content-{kb_id}",
        created_at=now,
        updated_at=now,
        started_at=now,
        completed_at=now,
    )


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
