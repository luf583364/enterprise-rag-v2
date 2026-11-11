"""Knowledge-base screenshot uploads stay on the governed ingestion/release paths."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import upload_security
from app.api.auth import (
    get_identity_service,
    optional_authenticated_or_api_key,
    require_authenticated_or_api_key,
)
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.core.config import Settings
from app.core.flags import require_flag
from app.domain.authorization.capabilities import capabilities_for_roles
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.ingestion.parsers.advanced import AdvancedPdfParser, OcrPage, OcrResult
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.knowledge_base.change_jobs import (
    AddDocumentChange,
    KnowledgeBaseChangeJob,
    ReplaceDocumentChange,
)
from app.infrastructure.ocr.factory import build_parser_router
from app.infrastructure.storage.file_store import FileStore
from app.main import app
from app.tests._report_export_fixtures import report_principal

client = TestClient(app)


@pytest.mark.parametrize(
    ("file_name", "content_type"),
    [
        ("制度截图.png", "image/png"),
        ("policy.jpg", "image/jpeg"),
        ("POLICY.JPEG", "image/jpeg; charset=binary"),
    ],
)
def test_image_upload_security_accepts_supported_suffix_and_mime(
    file_name: str,
    content_type: str,
):
    result = upload_security.validate_upload(file_name, content_type, b"image-bytes")

    assert result.file_name == file_name
    assert result.suffix in {".png", ".jpg", ".jpeg"}
    assert result.content_type in {"image/png", "image/jpeg"}


@pytest.mark.parametrize(
    ("file_name", "content_type"),
    [
        ("screenshot.png", "image/jpeg"),
        ("screenshot.jpg", "image/png"),
        ("screenshot.jpeg", "application/octet-stream"),
    ],
)
def test_image_upload_security_rejects_suffix_mime_mismatch(
    file_name: str,
    content_type: str,
):
    with pytest.raises(upload_security.UploadRejected) as exc_info:
        upload_security.validate_upload(file_name, content_type, b"image-bytes")

    assert exc_info.value.code == "UNSUPPORTED_MEDIA_TYPE"
    assert exc_info.value.status_code == 415


def test_default_parser_router_maps_known_image_to_needs_ocr_parser():
    settings = Settings(ocr_provider="", pdf_table_provider="", _env_file=None)
    parser = build_parser_router(settings).select("image/png", "制度截图.png")

    assert isinstance(parser, AdvancedPdfParser)


def test_image_upload_without_ocr_returns_needs_ocr_and_keeps_raw_file(tmp_path: Path):
    container, upload_root = _container(tmp_path)
    container.ingestion_service._parser_router = ParserRouter([AdvancedPdfParser()])
    _enable(container)
    try:
        response = _post_image("制度截图.png", "image/png")

        assert response.status_code == 200
        assert response.json()["status"] == "needs_ocr"
        assert "NEEDS_OCR" in response.json()["error"]
        assert [path.suffix for path in _stored_files(upload_root)] == [".png"]
        assert (
            container.vector_store.count(container.ingestion_service.collection_for_kb("kb1")) == 0
        )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("file_name", "content_type"),
    [
        ("制度截图.png", "image/png"),
        ("制度截图.jpg", "image/jpeg"),
        ("制度截图.jpeg", "image/jpeg"),
    ],
)
def test_image_upload_with_configured_ocr_uses_existing_ingestion_chain(
    tmp_path: Path,
    file_name: str,
    content_type: str,
):
    container, upload_root = _container(tmp_path)
    ocr = _FakeOcr()
    container.ingestion_service._parser_router = ParserRouter([AdvancedPdfParser(ocr_engine=ocr)])
    _enable(container)
    try:
        response = _post_image(file_name, content_type)

        assert response.status_code == 200
        assert response.json()["status"] == "ready"
        assert response.json()["content_type"] == content_type
        assert ocr.content_types == [content_type]
        assert len(_stored_files(upload_root)) == 1
        assert (
            container.vector_store.count(container.ingestion_service.collection_for_kb("kb1")) > 0
        )
    finally:
        app.dependency_overrides.clear()


def test_image_replace_uses_existing_ingestion_chain_and_replaces_raw_suffix(tmp_path: Path):
    container, upload_root = _container(tmp_path)
    _enable(container)
    try:
        original = client.post(
            "/api/knowledge-bases/kb1/documents",
            files={
                "file": (
                    "制度.txt",
                    (
                        "现行企业制度要求每一项采购申请都保留完整审批记录，"
                        "包括申请人、审批人、审批时间和最终决定。"
                    ).encode(),
                    "text/plain",
                )
            },
        )
        assert original.status_code == 200
        file_id = original.json()["file_id"]

        ocr = _FakeOcr()
        container.ingestion_service._parser_router = ParserRouter(
            [AdvancedPdfParser(ocr_engine=ocr)]
        )
        replaced = client.post(
            f"/api/knowledge-bases/kb1/files/{file_id}/replace",
            files={"file": ("制度截图.png", b"replacement-image", "image/png")},
        )

        assert replaced.status_code == 200
        assert replaced.json()["status"] == "ready"
        assert replaced.json()["content_type"] == "image/png"
        assert ocr.content_types == ["image/png"]
        assert [path.suffix for path in _stored_files(upload_root)] == [".png"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("operation", "file_name", "content_type"),
    [
        ("upload", "制度截图.png", "image/png"),
        ("upload", "制度截图.jpg", "image/jpeg"),
        ("upload", "制度截图.jpeg", "image/jpeg"),
        ("replace", "制度截图.png", "image/png"),
    ],
)
def test_release_pipeline_accepts_images_and_preserves_media_type(
    tmp_path: Path,
    operation: str,
    file_name: str,
    content_type: str,
):
    container, upload_root = _container(tmp_path)
    service = _CapturingChangeService()
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_service = service
    _enable(container)
    try:
        if operation == "upload":
            response = client.post(
                "/api/knowledge-bases/kb1/documents",
                headers={"Idempotency-Key": f"image-{uuid.uuid4().hex}"},
                files={"file": (file_name, b"candidate-image", content_type)},
            )
        else:
            response = client.post(
                "/api/knowledge-bases/kb1/files/document-1/replace",
                headers={"Idempotency-Key": f"image-{uuid.uuid4().hex}"},
                files={"file": (file_name, b"candidate-image", content_type)},
            )

        assert response.status_code == 200
        assert response.json()["status"] == "pending_activation"
        assert response.json()["content_type"] == content_type
        assert service.calls == [(operation, content_type)]
        assert _stored_files(upload_root) == []
    finally:
        app.dependency_overrides.clear()


def test_release_pipeline_rejects_image_mime_mismatch_before_change_service(tmp_path: Path):
    container, _upload_root = _container(tmp_path)
    service = _CapturingChangeService()
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_service = service
    _enable(container)
    try:
        response = client.post(
            "/api/knowledge-bases/kb1/documents",
            files={"file": ("制度截图.png", b"candidate-image", "image/jpeg")},
        )

        assert response.status_code == 415
        assert response.json()["detail"]["code"] == "UNSUPPORTED_MEDIA_TYPE"
        assert service.calls == []
    finally:
        app.dependency_overrides.clear()


class _FakeOcr:
    name = "fake_ocr"

    def __init__(self) -> None:
        self.content_types: list[str] = []

    def recognize(
        self,
        _path: str,
        *,
        content_type: str,
        lang: str = "ch",
        pages: set[int] | None = None,
    ) -> OcrResult:
        del lang, pages
        self.content_types.append(content_type)
        return OcrResult(
            pages=[
                OcrPage(
                    page=1,
                    text=(
                        "企业制度截图识别结果：所有采购审批必须记录申请人、审批人、"
                        "审批时间和最终决定，形成可检索的完整证据链。"
                    ),
                )
            ]
        )


class _CapturingChangeService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def add_document(
        self,
        kb_id: str,
        *,
        idempotency_key: str,
        content: bytes,
        display_name: str,
        media_type: str,
    ) -> KnowledgeBaseChangeJob:
        self.calls.append(("upload", media_type))
        return _change_job(
            kb_id=kb_id,
            idempotency_key=idempotency_key,
            change=AddDocumentChange(
                document_id="document-1",
                revision_id="revision-1",
                content_hash=hashlib.sha256(content).hexdigest(),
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
        self.calls.append(("replace", media_type))
        return _change_job(
            kb_id=kb_id,
            idempotency_key=idempotency_key,
            change=ReplaceDocumentChange(
                document_id=document_id,
                base_revision_id="revision-0",
                revision_id="revision-1",
                content_hash=hashlib.sha256(content).hexdigest(),
            ),
            base_content_version_id="content-base",
        )


def _change_job(
    *,
    kb_id: str,
    idempotency_key: str,
    change: AddDocumentChange | ReplaceDocumentChange,
    base_content_version_id: str | None = None,
) -> KnowledgeBaseChangeJob:
    now = datetime.now(timezone.utc)
    return KnowledgeBaseChangeJob(
        change_job_id=f"change-{uuid.uuid4().hex}",
        kb_id=kb_id,
        idempotency_key=idempotency_key,
        status="succeeded",
        change=change,
        attempt_count=1,
        max_attempts=3,
        base_content_version_id=base_content_version_id,
        result_content_version_id=f"content-{uuid.uuid4().hex}",
        created_at=now,
        updated_at=now,
        started_at=now,
        completed_at=now,
    )


def _container(tmp_path: Path) -> tuple[Container, Path]:
    container = Container()
    upload_root = tmp_path / "uploads"
    container.file_store = FileStore(upload_root)
    container.kb_registry.create("kb1", "Enterprise Policy", owner_actor_id="owner")
    return container, upload_root


def _enable(container: Container) -> None:
    principal = report_principal("owner", UserRole.ADMIN)
    app.dependency_overrides[require_flag("table_facts")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: principal
    app.dependency_overrides[optional_authenticated_or_api_key] = lambda: principal

    def resolve(actor: IdentityPrincipal) -> AuthorizationContext:
        role_keys = (actor.role.value,)
        return AuthorizationContext(
            actor_id=actor.user_id,
            actor_username=actor.username,
            user_status=UserStatus.ACTIVE,
            role_keys=role_keys,
            capability_keys=capabilities_for_roles(role_keys),
            authorization_revision=1,
            credential_kind=actor.credential_kind,
        )

    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=SimpleNamespace(resolve=resolve)
    )


def _post_image(file_name: str, content_type: str):
    return client.post(
        "/api/knowledge-bases/kb1/documents",
        files={"file": (file_name, b"fake-image-bytes", content_type)},
    )


def _stored_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*") if path.is_file()) if root.exists() else []
