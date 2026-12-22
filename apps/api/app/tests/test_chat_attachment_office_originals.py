"""Isolated document-format HTTP integration, not real admin/business acceptance.

Originals, controller, worker, SQLite catalog/jobs, local parsers and blob storage
are real. Reuse the existing synthetic auth/model-scope harness; no live service,
model provider, enterprise database or developer configuration is required.
"""

import io
import socket
from dataclasses import replace
from hashlib import sha256

import pytest
from docx import Document
from openpyxl import Workbook
from sqlalchemy import select

from app import __version__
from app.application.conversation.chat_attachment_job_service import ChatAttachmentJobService
from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.core.config import Settings
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
from app.domain.ingestion.parsers.advanced import AdvancedPdfParser
from app.domain.ingestion.parsers.docx_parser import DocxParserReal
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser
from app.infrastructure.llm.model_runtime_scope import PurposeOcrProxy
from app.infrastructure.ocr.factory import build_parser_router
from app.infrastructure.persistence.tables import ChatAttachmentJobRow, NetworkPolicyAuditRow
from app.schemas.chat_attachment_jobs import ChatAttachmentJobResponse
from app.schemas.chat_attachment_originals import ChatAttachmentOriginalV1
from app.tests.test_chat_attachment_originals_api import (
    PATH,
    _process,
    configured as shared_configured,
    harness as shared_harness,
    http as shared_http,
)
from app.tests.test_text_first_ingestion import _text_pdf

configured, harness, http = shared_configured, shared_harness, shared_http
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PARAGRAPHS = ["PUBLIC SYNTHETIC DOCUMENT", "Public parser acceptance; no enterprise data."]
ROWS = [["Item", "Units"], ["Public Alpha", "7"], ["Public Beta", "11"]]


@pytest.fixture
def office_http(http, monkeypatch):
    h = http
    h.attachments = ChatAttachmentService(
        store=h.attachment_store,
        parser_router=ParserRouter([DocxParserReal(), XlsxParser()]),
    )
    h.jobs = ChatAttachmentJobService(store=h.job_store, attachments=h.attachments)
    h.container.chat_attachment_service = h.attachments
    h.container.chat_attachment_job_service = h.jobs

    def forbidden_network(*_args, **_kwargs):
        raise AssertionError("Office original parsing must not open a network connection")

    # TestClient's ASGI portal is already running; block all subsequent socket I/O.
    monkeypatch.setattr(socket, "create_connection", forbidden_network)
    monkeypatch.setattr(socket.socket, "connect", forbidden_network)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden_network)
    monkeypatch.setattr(h.probe, "_call", forbidden_network)
    return h


@pytest.fixture(params=["docx", "xlsx"])
def public_office_original(request):
    extension = request.param
    stream = io.BytesIO()
    if extension == "docx":
        document = Document()
        document.add_heading(PARAGRAPHS[0], level=1)
        document.add_paragraph(PARAGRAPHS[1])
        table = document.add_table(rows=len(ROWS), cols=2)
        for row_index, row in enumerate(ROWS):
            for column, value in enumerate(row):
                table.cell(row_index, column).text = value
        document.save(stream)
        content_type = DOCX_TYPE
        expected_text = PARAGRAPHS + [" | ".join(row) for row in ROWS]
    else:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Public"
        sheet.append(["Item", "Units", "Uncached formula"])
        sheet.append(["Public Alpha", 7, "=1+1"])
        sheet.append(["Public Beta", 11, None])
        workbook.save(stream)
        workbook.close()
        content_type = XLSX_TYPE
        expected_text = [
            "Item | Units | Uncached formula",
            "Public Alpha | 7 | [公式：=1+1；缓存缺失，未计算]",
            "Public Beta | 11 | ",
        ]
    return extension, content_type, stream.getvalue(), expected_text


def test_public_office_original_upload_job_download_and_manifest(
    office_http, public_office_original, tmp_path
):
    h = office_http
    extension, content_type, content, expected_text = public_office_original
    file_name = f"public-original.{extension}"
    session_id = h.conversation.session_id
    original_hash = sha256(content).hexdigest()
    response = h.client.post(
        PATH,
        data={"session_id": session_id},
        files={"file": (file_name, content, content_type)},
    )
    assert response.status_code == 201, response.text
    original = ChatAttachmentOriginalV1.model_validate(response.json())
    ref = original.attachment_ref
    assert original.session_id == session_id and original.status == "uploaded"
    assert original.size_bytes == len(content) and not original.content_truncated
    assert original.source_version.content_hash == original_hash
    assert original.source_version.version == f"sha256:{original_hash}"
    assert h.catalog.get(ref, h.actor.actor_id).state == "uploaded"
    assert h.scopes == []
    bundle = h.attachment_store.blobs.directory(ref)
    assert bundle == tmp_path / "original-files" / ref
    assert sha256((bundle / f"original.{extension}").read_bytes()).hexdigest() == original_hash
    assert not (bundle / "analysis_manifest.json").exists()

    # The existing auth seam must reject a logged-out request before enqueueing.
    h.logged_in = False
    assert _process(h, ref).status_code == 401
    h.logged_in = True
    response = _process(h, ref)
    assert response.status_code == 202, response.text
    queued = ChatAttachmentJobResponse.model_validate(response.json())
    assert queued.status == "queued" and queued.attachment_ref is None
    job_path = f"/api/chat/attachments/jobs/{queued.job_id}"
    response = h.client.get(job_path, params={"session_id": session_id})
    assert response.status_code == 200, response.text
    ready = ChatAttachmentJobResponse.model_validate(response.json())
    assert ready.status == ready.stage == "ready"
    assert ready.attachment_ref == ref and ready.session_id == session_id
    assert ready.error_code is None and ready.progress == 100
    assert len(h.scopes) == 1
    assert h.scopes[0].network_context.auth_session_id == h.auth.session_id
    assert h.scopes[0].network_context.network_binding_revision == h.binding.revision
    assert [event.stage for event in h.job_store.events(queued.job_id)] == [
        "queued",
        "validating",
        "parsing",
        "persisting",
        "ready",
    ]

    download_path = f"/api/chat/attachments/{ref}/content"
    response = h.client.get(download_path, params={"session_id": session_id})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == content_type
    assert (
        len(response.content) == len(content)
        and sha256(response.content).hexdigest() == original_hash
    )
    assert h.catalog.get(ref, h.actor.actor_id).state == "ready"
    record, manifest_json = h.attachment_store.read_owned_analysis_manifest(
        ref, actor_id=h.actor.actor_id, session_id=session_id
    )
    assert not record.content_truncated
    assert manifest_json == (bundle / "analysis_manifest.json").read_text(encoding="utf-8")
    manifest = AttachmentAnalysisManifestV1.model_validate_json(manifest_json)
    assert (manifest.attachment_ref, manifest.file_name, manifest.content_type) == (
        ref,
        file_name,
        content_type,
    )
    parser = "docx_parser.DocxParserReal" if extension == "docx" else "xlsx_parser.XlsxParser"
    assert manifest.parser_name == f"app.domain.ingestion.parsers.{parser}"
    assert manifest.parser_version == __version__
    assert not manifest.source_truncated
    assert [segment.text for segment in manifest.segments] == expected_text
    assert manifest.content_hash == sha256("\n".join(expected_text).encode()).hexdigest()
    assert len(manifest.manifest_hash) == 64
    paragraph_count = len(PARAGRAPHS) if extension == "docx" else 0
    assert [segment.kind for segment in manifest.segments] == (
        ["text"] * paragraph_count + ["table_row"] * len(ROWS)
    )
    for index, segment in enumerate(manifest.segments[:paragraph_count]):
        assert segment.locator.source_span == f"b{index}"
    table_id = f"{ref}:t0" if extension == "docx" else f"{ref}:Public"
    for row_index, segment in enumerate(manifest.segments[paragraph_count:], start=1):
        locator = segment.locator
        assert locator.table_id == table_id
        assert locator.sheet_name == (None if extension == "docx" else "Public")
        assert locator.row_start == locator.row_end == row_index
        assert locator.source_span == f"table:{table_id}:row:{row_index}"
    with h.sessions() as db:
        job = db.scalar(select(ChatAttachmentJobRow))
        assert job.job_id == queued.job_id
        assert job.source_attachment_ref == job.attachment_ref == ref
        assert job.content_sha256 == original_hash
        assert job.actor_id == h.actor.actor_id and job.session_id == session_id
        assert (
            list(
                db.scalars(
                    select(NetworkPolicyAuditRow).where(
                        NetworkPolicyAuditRow.operation == "egress_decision"
                    )
                )
            )
            == []
        )
    assert (
        h.container.session_message_store.context_history(
            session_id=session_id, actor_id=h.actor.actor_id, limit=10
        )
        == []
    )

    h.logged_in = False
    assert h.client.get(download_path, params={"session_id": session_id}).status_code == 401
    assert h.client.get(job_path, params={"session_id": session_id}).status_code == 401
    h.logged_in = True
    h.principal = replace(h.principal, user_id="foreign-public-test-actor")
    assert h.client.get(download_path, params={"session_id": session_id}).status_code == 404
    assert h.client.get(job_path, params={"session_id": session_id}).status_code == 404
    assert len(h.scopes) == 1


def test_public_reliable_text_pdf_original_job_preserves_pages_without_ocr(
    office_http, tmp_path, monkeypatch
):
    """Only this reliable embedded-text fixture is proven model-free, not scanned PDFs."""
    h = office_http
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "true")
    monkeypatch.setenv("FF_V2_MODEL_ACCESS_V1", "true")
    settings = Settings(_env_file=None)
    assert settings.flags.network_modes_v1
    router = build_parser_router(settings)
    parser = router.select("application/pdf", "evidence.pdf")
    assert isinstance(parser, AdvancedPdfParser)
    assert isinstance(parser._text, PdfTextParser)
    ocr_calls = []

    def forbidden_ocr(*_args, **_kwargs):
        ocr_calls.append(True)
        raise AssertionError("This reliable text PDF must not invoke OCR")

    monkeypatch.setattr(PurposeOcrProxy, "recognize", forbidden_ocr)
    h.attachments = ChatAttachmentService(store=h.attachment_store, parser_router=router)
    h.jobs = ChatAttachmentJobService(store=h.job_store, attachments=h.attachments)
    h.container.chat_attachment_service = h.attachments
    h.container.chat_attachment_job_service = h.jobs
    content = _text_pdf(tmp_path).read_bytes()
    expected_text = [
        "Alpha evidence page one has enough searchable text.",
        "Beta evidence page two has enough searchable text.",
    ]
    original_hash = sha256(content).hexdigest()
    session_id = h.conversation.session_id
    response = h.client.post(
        PATH,
        data={"session_id": session_id},
        files={"file": ("evidence.pdf", content, "application/pdf")},
    )
    assert response.status_code == 201, response.text
    original = ChatAttachmentOriginalV1.model_validate(response.json())
    ref = original.attachment_ref
    assert original.status == "uploaded" and original.session_id == session_id
    assert original.size_bytes == len(content) and not original.content_truncated
    assert original.source_version.content_hash == original_hash
    assert original.source_version.version == f"sha256:{original_hash}"
    assert h.catalog.get(ref, h.actor.actor_id).state == "uploaded"
    assert h.scopes == []
    response = _process(h, ref)
    assert response.status_code == 202, response.text
    queued = ChatAttachmentJobResponse.model_validate(response.json())
    assert queued.status == "queued" and queued.attachment_ref is None
    response = h.client.get(
        f"/api/chat/attachments/jobs/{queued.job_id}", params={"session_id": session_id}
    )
    assert response.status_code == 200, response.text
    ready = ChatAttachmentJobResponse.model_validate(response.json())
    assert ready.status == ready.stage == "ready" and ready.attachment_ref == ref
    assert ready.session_id == session_id and ready.error_code is None
    assert ocr_calls == [] and len(h.scopes) == 1
    response = h.client.get(
        f"/api/chat/attachments/{ref}/content", params={"session_id": session_id}
    )
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert (
        len(response.content) == len(content)
        and sha256(response.content).hexdigest() == original_hash
    )
    record, manifest_json = h.attachment_store.read_owned_analysis_manifest(
        ref, actor_id=h.actor.actor_id, session_id=session_id
    )
    manifest = AttachmentAnalysisManifestV1.model_validate_json(manifest_json)
    assert not record.content_truncated and not manifest.source_truncated
    assert manifest.attachment_ref == ref and manifest.file_name == "evidence.pdf"
    assert manifest.content_type == "application/pdf"
    assert manifest.parser_name == "app.domain.ingestion.parsers.advanced.AdvancedPdfParser"
    assert manifest.parser_version == __version__
    assert [segment.text for segment in manifest.segments] == expected_text
    assert manifest.content_hash == sha256("\n".join(expected_text).encode()).hexdigest()
    assert [segment.kind for segment in manifest.segments] == ["text", "text"]
    for page, segment in enumerate(manifest.segments, start=1):
        assert segment.segment_id == f"block:p{page}"
        assert segment.locator.page == page
        assert segment.locator.source_span == f"page:{page}"
        assert segment.locator.table_id is None and segment.locator.sheet_name is None
    assert h.catalog.get(ref, h.actor.actor_id).state == "ready"
    with h.sessions() as db:
        assert (
            list(
                db.scalars(
                    select(NetworkPolicyAuditRow).where(
                        NetworkPolicyAuditRow.operation == "egress_decision"
                    )
                )
            )
            == []
        )
    assert ocr_calls == []
