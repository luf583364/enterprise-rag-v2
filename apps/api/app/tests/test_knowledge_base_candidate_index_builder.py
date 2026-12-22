from __future__ import annotations

import base64
import hashlib
import inspect
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest
from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.worksheet.table import Table

from app.api.knowledge_base_releases import _invoke
from app.application.ingestion.index_rebuild_service import (
    CandidateIndexBuildError,
    FileSystemKnowledgeBaseCandidateIndexArtifactStore,
    KnowledgeBaseCandidateIndexBuilder,
)
from app.application.ingestion.ingestion_service import IngestionService
from app.application.knowledge_base.knowledge_base_model_task_scope import (
    KnowledgeBaseDocumentModelTaskV1,
)
from app.application.knowledge_base.knowledge_base_operations_service import _workflow_failure
from app.core.config import Settings
from app.domain.ingestion.models import IngestionStatus
from app.domain.ingestion.parsers.advanced import AdvancedPdfParser
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
    ModelAccessEmbeddingSnapshotBindingV1,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseCandidateIndexPairCandidate,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.embedding.base import PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX
from app.infrastructure.ocr.factory import build_parser_router
from app.infrastructure.ocr.glm_ocr_engine import GlmOcrEngine
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    KnowledgeBaseVersionStoreConflict,
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.vector.base import (
    ScoredRecord,
    VectorCollectionArtifactInspection,
    VectorRecord,
    VectorRecordArtifactInspection,
)
from app.infrastructure.vector.memory_store import InMemoryVectorStore


_NOW = datetime(2026, 8, 16, 1, 0, tzinfo=timezone.utc)
_RETAIN = _NOW + timedelta(days=360)
_RAW = b"candidate source"
_HASH = hashlib.sha256(_RAW).hexdigest()
_AUTHORIZATION = KnowledgeBaseWorkflowAuthorizationBinding(
    actor_id="owner-1",
    kb_id="kb-1",
    action="build_candidate_indexes",
    credential_kind="auth_session",
    auth_session_id="session-1",
)
_EXPECTED_STATE = KnowledgeBaseWorkflowExpectedState(
    active_release_id="active-before-build",
    row_version=7,
)


class _VersionStore:
    def __init__(self, *, revision_hash: str = _HASH) -> None:
        self.document = KnowledgeBaseDocument(
            document_id="doc-1",
            kb_id="kb-1",
            created_at=_NOW,
        )
        self.revision = DocumentRevision(
            revision_id="revision-1",
            document_id="doc-1",
            kb_id="kb-1",
            revision_number=1,
            content_hash=revision_hash,
            byte_size=len(_RAW),
            media_type="text/plain",
            storage_ref=f"sha256/{revision_hash[:2]}/{revision_hash}",
            created_at=_NOW,
            retain_until=_RETAIN,
        )
        self.document_indexes = []
        self.table_indexes = []
        self.active_release_id = "active-before-build"
        self.row_version = 7

    def get_document(self, kb_id: str, document_id: str):
        if (kb_id, document_id) == ("kb-1", "doc-1"):
            return self.document
        return None

    def get_revision(self, kb_id: str, revision_id: str):
        if (kb_id, revision_id) == ("kb-1", "revision-1"):
            return self.revision
        return None

    def get_content_version(self, kb_id: str, content_version_id: str):
        if kb_id != "kb-1":
            return None
        if content_version_id == "content-1":
            return _content()
        if content_version_id == "content-empty":
            return _empty_content()
        return None

    def add_document_index_version(self, kb_id: str, version) -> None:
        raise AssertionError("candidate builder must use the atomic pair writer")

    def add_table_fact_index_version(self, kb_id: str, version) -> None:
        raise AssertionError("candidate builder must use the atomic pair writer")

    def add_candidate_index_versions(self, kb_id: str, document_version, table_version) -> None:
        assert document_version.kb_id == table_version.kb_id == kb_id
        self.document_indexes.append(document_version)
        self.table_indexes.append(table_version)

    def add_candidate_index_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseCandidateIndexPairCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ):
        assert authorization == _AUTHORIZATION
        assert expected_state == _EXPECTED_STATE
        version = (
            max(
                [item.version for item in (*self.document_indexes, *self.table_indexes)],
                default=0,
            )
            + 1
        )
        document = KnowledgeBaseDocumentIndexVersion(
            document_index_version_id=candidate.document_index_version_id,
            kb_id=kb_id,
            content_version_id=candidate.content_version_id,
            version=version,
            status=candidate.status,
            content_manifest_hash=candidate.content_manifest_hash,
            artifact_hash=candidate.document_artifact_hash,
            embedding_fingerprint=candidate.embedding_fingerprint,
            chunk_count=candidate.chunk_count,
            created_at=candidate.created_at,
            ready_at=candidate.ready_at,
            retain_until=candidate.retain_until,
            failure_code=candidate.failure_code,
        )
        table = KnowledgeBaseTableFactIndexVersion(
            table_fact_index_version_id=candidate.table_fact_index_version_id,
            kb_id=kb_id,
            content_version_id=candidate.content_version_id,
            version=version,
            status=candidate.status,
            content_manifest_hash=candidate.content_manifest_hash,
            artifact_hash=candidate.table_fact_artifact_hash,
            fact_count=candidate.fact_count,
            created_at=candidate.created_at,
            ready_at=candidate.ready_at,
            retain_until=candidate.retain_until,
            failure_code=candidate.failure_code,
        )
        self.add_candidate_index_versions(kb_id, document, table)
        return document, table

    def _add_document_index_for_fixture(self, kb_id: str, version) -> None:
        assert kb_id == version.kb_id
        self.document_indexes.append(version)

    def _add_table_fact_index_for_fixture(self, kb_id: str, version) -> None:
        assert kb_id == version.kb_id
        self.table_indexes.append(version)

    def get_document_index_version(self, kb_id: str, version_id: str):
        return next(
            (
                item
                for item in self.document_indexes
                if item.kb_id == kb_id and item.document_index_version_id == version_id
            ),
            None,
        )

    def get_table_fact_index_version(self, kb_id: str, version_id: str):
        return next(
            (
                item
                for item in self.table_indexes
                if item.kb_id == kb_id and item.table_fact_index_version_id == version_id
            ),
            None,
        )


class _BlobStore:
    def __init__(self, payload: bytes = _RAW) -> None:
        self.payload = payload
        self.read_count = 0

    def read_revision_blob(
        self,
        kb_id: str,
        storage_ref: str,
        *,
        expected_content_hash: str,
    ) -> bytes:
        del kb_id, storage_ref, expected_content_hash
        self.read_count += 1
        return self.payload


class _VectorStore:
    def __init__(
        self,
        *,
        partial: bool = False,
        unknown_document: bool = False,
        embedding_fingerprint: str = "fake:embedding-v1",
    ) -> None:
        self.records: dict[str, list[VectorRecord]] = {}
        self.partial = partial
        self.unknown_document = unknown_document
        self.embedding_fingerprint = embedding_fingerprint

    def replace_by_file(
        self,
        collection: str,
        file_id: str,
        records: list[VectorRecord],
        *,
        kb_id: str | None = None,
    ) -> int:
        del file_id, kb_id
        self.records.setdefault(collection, []).extend(
            record.model_copy(deep=True) for record in records
        )
        return len(records)

    def list_by_file(
        self, collection: str, file_id: str, *, kb_id: str | None = None
    ) -> list[VectorRecord]:
        return [
            record
            for record in self.records.get(collection, [])
            if record.metadata.get("file_id") == file_id
            and (kb_id is None or record.metadata.get("kb_id") == kb_id)
        ]

    def query(self, collection: str, text: str, *, top_k: int = 5, where=None):
        del text, top_k
        wanted = (where or {}).get("document_id")
        return [
            ScoredRecord(record=record, score=1.0)
            for record in self.records.get(collection, [])
            if wanted is None or record.metadata.get("document_id") == wanted
        ]

    def inspect_collection(self, collection: str) -> VectorCollectionArtifactInspection:
        rows = list(self.records.get(collection, []))
        inspected = []
        for index, record in enumerate(rows):
            metadata = dict(record.metadata)
            if self.unknown_document:
                metadata["document_id"] = "unknown-doc"
                metadata["file_id"] = "unknown-doc"
            inspected.append(
                VectorRecordArtifactInspection.from_record(
                    record.model_copy(update={"metadata": metadata}),
                    embedded=not self.partial or index > 0,
                    embedding_fingerprint=(
                        self.embedding_fingerprint if not self.partial or index > 0 else None
                    ),
                )
            )
        return VectorCollectionArtifactInspection(
            backend_ref=collection,
            records=tuple(sorted(inspected, key=lambda item: item.record_id)),
        )

    def clear(self, collection: str | None = None) -> int:
        if collection is None:
            count = sum(len(rows) for rows in self.records.values())
            self.records.clear()
            return count
        return len(self.records.pop(collection, []))


class _Ingestion:
    def __init__(
        self,
        vectors: _VectorStore,
        *,
        outside_fact: bool = False,
        on_ingest=None,
    ) -> None:
        self.vectors = vectors
        self.outside_fact = outside_fact
        self.on_ingest = on_ingest

    def ingest(
        self,
        job,
        path,
        *,
        collection,
        publish_facts=False,
        artifact_binding,
    ):
        del path
        assert publish_facts is False
        if self.on_ingest is not None:
            self.on_ingest(job)
        record = VectorRecord(
            id=f"{job.file_id}:chunk-1",
            text="candidate evidence",
            metadata={
                "kb_id": job.kb_id,
                "file_id": job.file_id,
                "document_id": artifact_binding.document_id,
                "revision_id": artifact_binding.revision_id,
                "revision_number": artifact_binding.revision_number,
                "revision_content_hash": artifact_binding.revision_content_hash,
                "content_version_id": artifact_binding.content_version_id,
                "content_manifest_hash": artifact_binding.content_manifest_hash,
                "enabled": True,
            },
        )
        self.vectors.replace_by_file(collection, job.file_id, [record])
        job.status = IngestionStatus.pending_activation
        fact_file_id = "outside-doc" if self.outside_fact else job.file_id
        return SimpleNamespace(
            chunk_count=1,
            error=None,
            unpublished_facts=[
                TableFact(
                    fact_id="fact-1",
                    kb_id=job.kb_id,
                    file_id=fact_file_id,
                    table_id="table-1",
                    row_id="row-1",
                    row_text="fact",
                )
            ],
        )


def _content() -> KnowledgeBaseContentVersion:
    return KnowledgeBaseContentVersion(
        content_version_id="content-1",
        kb_id="kb-1",
        version=1,
        status="ready",
        manifest=(
            ContentVersionManifestItem(
                document_id="doc-1",
                revision_id="revision-1",
                revision_number=1,
                content_hash=_HASH,
                display_name="source.txt",
                enabled=True,
            ),
        ),
        created_at=_NOW,
        retain_until=_RETAIN,
    )


def _empty_content() -> KnowledgeBaseContentVersion:
    return KnowledgeBaseContentVersion(
        content_version_id="content-empty",
        kb_id="kb-1",
        version=2,
        status="ready",
        manifest=(),
        created_at=_NOW,
        retain_until=_RETAIN,
    )


def _builder(
    tmp_path: Path,
    *,
    version_store: _VersionStore | None = None,
    blob_store: _BlobStore | None = None,
    vectors: _VectorStore | None = None,
    ingestion_service: IngestionService | None = None,
    outside_fact: bool = False,
    embedding_fingerprint: str = "fake:embedding-v1",
    model_access_embedding_snapshot: ModelAccessEmbeddingSnapshotBindingV1 | None = None,
    resolve_embedding_snapshot_fingerprint=None,
    document_model_scope_factory=None,
    on_ingest=None,
    clock=None,
):
    versions = version_store or _VersionStore()
    vector_store = vectors or _VectorStore(embedding_fingerprint=embedding_fingerprint)
    artifacts = FileSystemKnowledgeBaseCandidateIndexArtifactStore(
        tmp_path / "artifacts",
        vector_store=vector_store,
    )
    return (
        KnowledgeBaseCandidateIndexBuilder(
            version_store=versions,
            blob_store=blob_store or _BlobStore(),
            ingestion_service=ingestion_service
            or _Ingestion(
                vector_store,
                outside_fact=outside_fact,
                on_ingest=on_ingest,
            ),
            vector_store=vector_store,
            artifact_store=artifacts,
            id_factory=lambda prefix: f"{prefix}-server",
            embedding_fingerprint=embedding_fingerprint,
            model_access_embedding_snapshot=model_access_embedding_snapshot,
            resolve_embedding_snapshot_fingerprint=resolve_embedding_snapshot_fingerprint,
            document_model_scope_factory=document_model_scope_factory,
            clock=clock or (lambda: _NOW),
        ),
        versions,
        artifacts,
    )


def _build(
    builder: KnowledgeBaseCandidateIndexBuilder,
    content: KnowledgeBaseContentVersion,
):
    return builder.build(
        kb_id=content.kb_id,
        content_version_id=content.content_version_id,
        expected_content_manifest_hash=content.manifest_hash,
        authorization=_AUTHORIZATION,
        expected_state=_EXPECTED_STATE,
    )


def _published_embedding_binding(
    fingerprint: str,
) -> ModelAccessEmbeddingSnapshotBindingV1:
    return ModelAccessEmbeddingSnapshotBindingV1(
        model_access_snapshot_id="model-snapshot-1",
        network_mode="connected",
        model_entry_id="embedding-model-1",
        model_revision=3,
        embedding_fingerprint=fingerprint,
    )


def test_published_candidate_requires_immutable_embedding_snapshot(tmp_path: Path) -> None:
    fingerprint = f"{PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX}{'a' * 64}"

    with pytest.raises(ValueError, match="immutable model snapshot"):
        _builder(tmp_path, embedding_fingerprint=fingerprint)


def test_embedding_snapshot_mismatch_fails_before_reading_source_blob(tmp_path: Path) -> None:
    fingerprint = f"{PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX}{'a' * 64}"
    blobs = _BlobStore()
    builder, _, _ = _builder(
        tmp_path,
        blob_store=blobs,
        embedding_fingerprint=fingerprint,
        model_access_embedding_snapshot=_published_embedding_binding(fingerprint),
        resolve_embedding_snapshot_fingerprint=lambda _binding: "different-space",
    )

    with pytest.raises(CandidateIndexBuildError) as raised:
        _build(builder, _content())

    assert raised.value.code == "CANDIDATE_EMBEDDING_SNAPSHOT_MISMATCH"
    assert blobs.read_count == 0


def test_published_candidate_binds_real_vector_fingerprint_to_snapshot(tmp_path: Path) -> None:
    fingerprint = f"{PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX}{'a' * 64}"
    binding = _published_embedding_binding(fingerprint)
    builder, _, _ = _builder(
        tmp_path,
        embedding_fingerprint=fingerprint,
        model_access_embedding_snapshot=binding,
        resolve_embedding_snapshot_fingerprint=lambda _binding: fingerprint,
    )

    result = _build(builder, _content())

    assert result.document_artifact.embedding_fingerprint == fingerprint
    assert result.document_artifact.model_access_embedding_snapshot == binding


def test_published_candidate_rejects_vector_rows_from_another_space(tmp_path: Path) -> None:
    fingerprint = f"{PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX}{'a' * 64}"
    vectors = _VectorStore(embedding_fingerprint="different-space")
    builder, _, _ = _builder(
        tmp_path,
        vectors=vectors,
        embedding_fingerprint=fingerprint,
        model_access_embedding_snapshot=_published_embedding_binding(fingerprint),
        resolve_embedding_snapshot_fingerprint=lambda _binding: fingerprint,
    )

    with pytest.raises(CandidateIndexBuildError) as raised:
        _build(builder, _content())

    assert raised.value.code == "DOCUMENT_INDEX_EMBEDDING_FINGERPRINT_MISMATCH"


def test_candidate_ingestion_uses_verified_document_model_task_scope(tmp_path: Path) -> None:
    active = False
    seen: list[KnowledgeBaseDocumentModelTaskV1] = []

    @contextmanager
    def model_scope(task: KnowledgeBaseDocumentModelTaskV1):
        nonlocal active
        seen.append(task)
        active = True
        try:
            yield
        finally:
            active = False

    def assert_scope(_job) -> None:
        assert active is True

    builder, _, _ = _builder(
        tmp_path,
        document_model_scope_factory=model_scope,
        on_ingest=assert_scope,
    )

    _build(builder, _content())

    assert len(seen) == 2
    assert seen[0] == seen[1]
    task = seen[0]
    assert task.kb_id == "kb-1"
    assert task.content_version_id == "content-1"
    assert task.content_manifest_hash == _content().manifest_hash
    assert task.document_id == "doc-1"
    assert task.revision_id == "revision-1"
    assert task.source.kind == "document"
    assert task.source.source_id == "doc-1"
    assert task.source.version == "revision-1"
    assert task.source.content_hash == _HASH
    assert task.authorization == _AUTHORIZATION
    assert task.expected_state == _EXPECTED_STATE
    assert active is False


def test_candidate_model_scope_is_not_entered_before_blob_hash_verification(
    tmp_path: Path,
) -> None:
    entered: list[KnowledgeBaseDocumentModelTaskV1] = []

    @contextmanager
    def model_scope(task: KnowledgeBaseDocumentModelTaskV1):
        entered.append(task)
        yield

    builder, _, _ = _builder(
        tmp_path,
        blob_store=_BlobStore(b"drift"),
        document_model_scope_factory=model_scope,
    )

    with pytest.raises(CandidateIndexBuildError) as raised:
        _build(builder, _content())

    assert raised.value.code == "REVISION_BLOB_HASH_DRIFT"
    assert entered == []


def test_candidate_indexes_bind_ready_immutable_manifest_and_are_reinspectable(
    tmp_path: Path,
) -> None:
    builder, versions, artifacts = _builder(tmp_path)

    result = _build(builder, _content())

    assert result.document_index_version.status == "ready"
    assert result.table_fact_index_version.status == "ready"
    assert result.document_artifact.chunk_count == 1
    assert result.document_artifact.embedded_chunk_count == 1
    assert result.document_artifact.document_ids == ("doc-1",)
    assert result.document_artifact.unknown_document_ids == ()
    assert result.document_artifact.smoke_document_ids == ("doc-1",)
    assert result.table_fact_artifact.document_ids == ("doc-1",)
    assert artifacts.get_document_index_artifact("kb-1", "document-index-server") == (
        result.document_artifact
    )
    assert artifacts.get_document_chunk_counts("kb-1", "document-index-server") == {"doc-1": 1}
    assert artifacts.get_table_fact_index_artifact("kb-1", "table-fact-index-server") == (
        result.table_fact_artifact
    )
    assert "backend_ref" not in result.document_artifact.model_dump()
    assert versions.active_release_id == "active-before-build"


@pytest.mark.parametrize(
    "outcome",
    [
        "complete",
        "short_native",
        "empty_page",
        "tiny_ocr",
        "ocr_unavailable",
        "request_failed",
        "header_echo",
        "header_missing",
        "header_only",
        "header_unindexable_table",
        "header_full_page_image",
        "header_existing_layer",
    ],
)
def test_mixed_pdf_candidate_ingestion_accounts_for_scan_pages(tmp_path, monkeypatch, outcome):
    mixed_page = outcome.startswith("header_")
    native_header = "Safety manual 2026"
    native_text = (
        "Native procedure."
        if outcome == "short_native"
        else ("Native page contains the independently retrievable safety procedure.")
    )
    scan_texts = {
        2: "Scanned second page contains the pressure inspection procedure.",
        4: "Scanned fourth page contains the shutdown inspection procedure.",
    }
    with fitz.open() as pdf:
        native = pdf.new_page(width=300, height=450)
        native.insert_text((20, 60), native_text, fontsize=7)
        for number in (2, 3, 4):
            page = pdf.new_page(width=300 + number * 20, height=450)
            if number in scan_texts:
                with fitz.open() as source:
                    scan = source.new_page(width=page.rect.width, height=450)
                    scan.insert_text((20, 60), scan_texts[number], fontsize=7)
                    image = scan.get_pixmap()
                    if mixed_page and number == 2:
                        body_area = (
                            page.rect
                            if outcome == "header_full_page_image"
                            else fitz.Rect(20, 70, page.rect.width - 20, 440)
                        )
                        page.insert_image(body_area, pixmap=image)
                        page.insert_text((20, 25), native_header, fontsize=11)
                        if outcome == "header_existing_layer":
                            page.insert_text(
                                (30, 150), scan_texts[number], fontsize=7, render_mode=3
                            )
                        # A small image on a native-text page is a negative control.
                        pdf[0].insert_image(fitz.Rect(20, 90, 76, 150), pixmap=image)
                    else:
                        page.insert_image(page.rect, pixmap=image)
        payload = pdf.tobytes()

    requested = []

    def transport(_url, _headers, request, _timeout):
        image = fitz.Pixmap(base64.b64decode(request["file"].split(",", 1)[1]))
        number = {680: 2, 760: 4}[image.width]
        requested.append(number)
        if number == 4 and outcome == "request_failed":
            raise RuntimeError("private provider detail")
        text = scan_texts[number]
        if number == 4:
            text = {"empty_page": "", "tiny_ocr": "x"}.get(outcome, text)
        if number == 2 and mixed_page:
            if outcome in {"header_echo", "header_full_page_image"}:
                text = f"# Safety  manual 2026\n**{native_header}**\n{text}"
            elif outcome == "header_only":
                text = native_header
            elif outcome == "header_unindexable_table":
                return {
                    "layout_details": [
                        [
                            {"label": "header", "content": native_header},
                            {
                                "label": "table",
                                "content": "<table><tr><th>Item</th><th>Value</th></tr></table>",
                            },
                        ]
                    ]
                }
        return {"md_results": text}

    vectors = InMemoryVectorStore(
        SimpleNamespace(
            fingerprint="fake:embedding-v1",
            embed_documents=lambda texts: [[1.0] for _ in texts],
            embed_query=lambda _text: [1.0],
        )
    )
    parser = (
        PdfTextParser()
        if outcome == "ocr_unavailable"
        else AdvancedPdfParser(
            ocr_engine=GlmOcrEngine(api_key="offline-test", transport=transport),
        )
    )
    ingestion = IngestionService(
        ParserRouter([parser]),
        vectors,
        InMemoryTableFactRepository(),
        collection="compatibility",
    )
    digest = hashlib.sha256(payload).hexdigest()
    versions = _VersionStore(revision_hash=digest)
    versions.revision = versions.revision.model_copy(
        update={
            "byte_size": len(payload),
            "media_type": "application/pdf",
        }
    )
    content = KnowledgeBaseContentVersion.model_validate(
        {
            **_content().model_dump(exclude={"manifest", "manifest_hash"}),
            "manifest": [
                _content()
                .manifest[0]
                .model_copy(
                    update={
                        "content_hash": digest,
                        "display_name": "mixed.pdf",
                    }
                )
            ],
        }
    )
    monkeypatch.setattr(versions, "get_content_version", lambda _kb, _id: content)
    builder, _, artifacts = _builder(
        tmp_path,
        version_store=versions,
        blob_store=_BlobStore(payload),
        vectors=vectors,
        ingestion_service=ingestion,
    )

    if outcome in {
        "complete",
        "short_native",
        "header_echo",
        "header_missing",
        "header_full_page_image",
        "header_existing_layer",
    }:
        result = _build(builder, content)
        assert result.document_index_version.status == "ready"
        _, collection = artifacts.resolve_document_index_artifact("kb-1", "document-index-server")
        records = vectors.list_by_file(collection, "doc-1", kb_id="kb-1")
        expected = {1: native_text, **scan_texts}
        if mixed_page:
            expected[2] = f"{native_header}\n{scan_texts[2]}"
        assert {r.metadata["page"]: r.text for r in records} == expected
        assert all(r.metadata["source_span"] == f"page:{r.metadata['page']}" for r in records)
        assert result.document_artifact.chunk_count == 3
    else:
        with pytest.raises(CandidateIndexBuildError) as raised:
            _build(builder, content)
        expected_pages = (2, 4) if outcome in {"ocr_unavailable", "request_failed"} else (4,)
        if outcome in {"header_only", "header_unindexable_table"}:
            expected_pages = (2,)
        assert raised.value.ocr_pages == expected_pages
        assert versions.document_indexes[0].status == "failed"
        assert versions.document_indexes[0].chunk_count == 0
        assert versions.document_indexes[0].failure_code == "DOCUMENT_INDEX_OCR_INCOMPLETE"

        def publish():
            raise _workflow_failure(raised.value)

        with pytest.raises(HTTPException) as response:
            _invoke(publish)
        assert response.value.status_code == 409
        assert response.value.detail == {
            "code": "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE",
            "document_id": "doc-1",
            "message": f"《mixed.pdf》 第 {'、'.join(map(str, expected_pages))} 页的 OCR 未完成，无法构建完整索引。",
        }
    expected_requests = {"ocr_unavailable": [], "header_existing_layer": [4]}
    assert requested == expected_requests.get(outcome, [2, 4])
    assert versions.active_release_id == "active-before-build"


@pytest.mark.parametrize(("suffix", "media_type"), [("txt", "text/plain"), ("md", "text/markdown")])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "gb18030", "utf-16", "invalid"])
def test_candidate_ingestion_decodes_text_without_losing_content(
    tmp_path,
    monkeypatch,
    suffix,
    media_type,
    encoding,
):
    statement = "库存下限为 10 件，领用前请核对安全库存和设备编号 A-17。"
    markdown = (
        f"# 设备管理\r\n\r\n## 安全库存\r\n{statement}\r\n\r\n"
        "- 核对货架位置并记录领用时间。\r\n\r\n"
        "| 指标 | 数值 |\r\n| --- | --- |\r\n| 库存下限 | 10 件 |\r\n\r\n"
        "```text\r\n查询口令：库存巡检 A-17\r\n```\r\n"
    )
    source = markdown if suffix == "md" else statement
    payload = (
        source.encode(encoding)
        if encoding != "invalid"
        else (source.encode("utf-8") + b"\n\nCorrupted trailing bytes: \xff\xfe\xff")
    )
    digest = hashlib.sha256(payload).hexdigest()
    versions = _VersionStore(revision_hash=digest)
    versions.revision = versions.revision.model_copy(
        update={
            "byte_size": len(payload),
            "media_type": media_type,
        }
    )
    content = KnowledgeBaseContentVersion.model_validate(
        {
            **_content().model_dump(exclude={"manifest", "manifest_hash"}),
            "manifest": [
                _content()
                .manifest[0]
                .model_copy(
                    update={
                        "content_hash": digest,
                        "display_name": f"source.{suffix}",
                    }
                )
            ],
        }
    )
    monkeypatch.setattr(versions, "get_content_version", lambda _kb, _id: content)
    monkeypatch.setenv("FF_V2_MARKDOWN_STRUCTURAL_INGESTION", "true")
    vectors = InMemoryVectorStore(
        SimpleNamespace(
            fingerprint="fake:embedding-v1",
            embed_documents=lambda texts: [[1.0] for _ in texts],
            embed_query=lambda _text: [1.0],
        )
    )
    ingestion = IngestionService(
        build_parser_router(Settings(_env_file=None)),
        vectors,
        InMemoryTableFactRepository(),
        collection="compatibility",
        markdown_structural_ingestion=True,
    )
    builder, _, artifacts = _builder(
        tmp_path,
        version_store=versions,
        blob_store=_BlobStore(payload),
        vectors=vectors,
        ingestion_service=ingestion,
    )

    if encoding == "invalid":
        with pytest.raises(HTTPException) as raised:
            _invoke(lambda: _build_candidate_for_api(builder, content))
        assert raised.value.status_code == 409
        assert raised.value.detail["code"] == "KNOWLEDGE_BASE_TEXT_DECODE_FAILED"
        assert "UTF-8" in raised.value.detail["message"]
        index = versions.document_indexes[0]
        assert index.status == "failed"
        assert index.failure_code == "DOCUMENT_INDEX_TEXT_DECODE_FAILED"
        assert index.chunk_count == 0
        with pytest.raises(CandidateIndexBuildError, match="CANDIDATE_INDEX_ARTIFACT_UNREADABLE"):
            artifacts.get_document_index_artifact("kb-1", "document-index-server")
    else:
        result = _build(builder, content)
        assert result.document_index_version.status == "ready"
        _, collection = artifacts.resolve_document_index_artifact("kb-1", "document-index-server")
        records = vectors.list_by_file(collection, "doc-1", kb_id="kb-1")
        text = "\n".join(record.text for record in records)
        assert statement in text
        assert "\ufffd" not in text
        if suffix == "md":
            assert "章节：设备管理 > 安全库存" in text
            assert "- 核对货架位置并记录领用时间。" in text
            assert "| 库存下限 | 10 件 |" in text
            assert "```text\n查询口令：库存巡检 A-17\n```" in text
            assert all(record.metadata["source_span"].startswith("lines:") for record in records)
        else:
            assert text == statement
    assert versions.active_release_id == "active-before-build"


def _build_candidate_for_api(builder, content):
    try:
        return _build(builder, content)
    except CandidateIndexBuildError as exc:
        raise _workflow_failure(exc) from exc


@pytest.mark.parametrize(
    "layout",
    [
        "stacked",
        "single",
        "merged",
        "stacked_merged",
        "gap_with_error",
        "parallel",
        "declared",
        "declared_and_plain",
        "gap_column",
        "parallel_merged",
        "parallel_ambiguous",
        "parallel_styled",
        "parallel_review_resolved",
        "stacked_ambiguous",
        "stacked_styled",
        "stacked_same_width",
        "stacked_repeated_header",
        "stacked_captioned",
        "stacked_same_width_declared",
        "single_repeated_record",
        "stacked_sparse_same_width",
    ],
)
def test_candidate_xlsx_preserves_table_headers_and_physical_rows(tmp_path, monkeypatch, layout):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "台账"
    table_count = 2 if layout.startswith("stacked") else 1
    review_range = None
    titles = {}
    if layout in {
        "stacked_same_width",
        "stacked_repeated_header",
        "stacked_same_width_declared",
        "stacked_sparse_same_width",
    }:
        first_header = ("岗位", "负责人")
        second_header = first_header if layout == "stacked_repeated_header" else ("项目", "阶段")
        for row in (
            first_header,
            ("仓库", "张三"),
            (None, None),
            second_header,
            ("盘点", None if layout == "stacked_sparse_same_width" else "完成"),
            ("培训", "计划"),
        ):
            sheet.append(row)
        if layout == "stacked_same_width_declared":
            sheet.add_table(Table(displayName="Owners", ref="A1:B2"))
            sheet.add_table(Table(displayName="Projects", ref="A4:B6"))
            expected = {
                "A2:B2": ("岗位 / 负责人", "岗位=仓库; 负责人=张三"),
                "A5:B5": ("项目 / 阶段", "项目=盘点; 阶段=完成"),
                "A6:B6": ("项目 / 阶段", "项目=培训; 阶段=计划"),
            }
        else:
            review_range = "A1:B6"
    elif layout == "stacked_captioned":
        for row in (
            ("岗位", "负责人"),
            ("仓库", "张三"),
            (None, None),
            ("项目进度表", None),
            ("项目", "阶段"),
            ("盘点", "完成"),
        ):
            sheet.append(row)
        sheet.merge_cells("A4:B4")
        expected = {
            2: ("岗位 / 负责人", "岗位=仓库; 负责人=张三"),
            6: ("项目 / 阶段", "项目=盘点; 阶段=完成"),
        }
        titles = {6: "项目进度表"}
    elif layout in {"parallel_ambiguous", "parallel_styled", "parallel_review_resolved"}:
        for row in (
            ("岗位", "负责人", None, "项目", "阶段"),
            ("仓库", "张三", None, "培训", "计划"),
            ("机房", "李四", None, "盘点", "完成"),
        ):
            sheet.append(row)
        if layout == "parallel_ambiguous":
            review_range = "A1:E3"
        elif layout == "parallel_styled":
            for cell in sheet[1]:
                if cell.value:
                    cell.font = Font(bold=True)
        else:
            sheet.add_table(Table(displayName="Owners", ref="A1:B3"))
            sheet.add_table(Table(displayName="Projects", ref="D1:E3"))
        expected = {
            "A2:B2": ("岗位 / 负责人", "岗位=仓库; 负责人=张三"),
            "A3:B3": ("岗位 / 负责人", "岗位=机房; 负责人=李四"),
            "D2:E2": ("项目 / 阶段", "项目=培训; 阶段=计划"),
            "D3:E3": ("项目 / 阶段", "项目=盘点; 阶段=完成"),
        }
        table_count = 2
    elif layout == "stacked_ambiguous":
        for row in (
            ("岗位", "负责人"),
            ("仓库", "张三"),
            (None, None),
            ("项目", "阶段", "核验人"),
            ("盘点", "完成", "李四"),
        ):
            sheet.append(row)
        review_range = "A1:C5"
    elif layout == "stacked_styled":
        for row in (
            ("岗位", "负责人"),
            ("仓库", "张三"),
            (None, None),
            ("项目", "阶段"),
            ("盘点", "完成"),
        ):
            sheet.append(row)
        for row in (sheet[1], sheet[4]):
            for cell in row:
                cell.font = Font(bold=True)
        expected = {
            2: ("岗位 / 负责人", "岗位=仓库; 负责人=张三"),
            5: ("项目 / 阶段", "项目=盘点; 阶段=完成"),
        }
    elif layout == "parallel":
        for row in (
            ("设备", "数量"),
            ("泵", 6, None, "支出", "金额"),
            ("阀门", 8, None, "培训", 300),
            (None, None, None, "运输", 200),
        ):
            sheet.append(row)
        expected = {
            "A2:B2": ("设备 / 数量", "设备=泵; 数量=6"),
            "A3:B3": ("设备 / 数量", "设备=阀门; 数量=8"),
            "D3:E3": ("支出 / 金额", "支出=培训; 金额=300"),
            "D4:E4": ("支出 / 金额", "支出=运输; 金额=200"),
        }
        table_count = 2
    elif layout == "parallel_merged":
        for row in (
            ("设备", "数量", None, "试样", "性能"),
            ("泵", 6, None, None, "强度", "模量"),
            ("阀门", 8, None, "试样甲", 3500, 230),
        ):
            sheet.append(row)
        sheet.merge_cells("D1:D2")
        sheet.merge_cells("E1:F1")
        expected = {
            "A2:B2": ("设备 / 数量", "设备=泵; 数量=6"),
            "A3:B3": ("设备 / 数量", "设备=阀门; 数量=8"),
            "D3:F3": (
                "试样 / 性能 / 强度 / 性能 / 模量",
                "试样=试样甲; 性能 / 强度=3500; 性能 / 模量=230",
            ),
        }
        table_count = 2
    elif layout == "declared":
        for row in (
            ("设备", "数量", "岗位", "负责人"),
            ("泵", 6, "仓库", "张三"),
            ("阀门", 8, "机房", "李四"),
            (None, None, None, None),
            ("盘点说明保留在表格范围之外",),
        ):
            sheet.append(row)
        sheet.add_table(Table(displayName="Inventory", ref="A1:B3"))
        sheet.add_table(Table(displayName="Owners", ref="C1:D3"))
        expected = {
            "A2:B2": ("设备 / 数量", "设备=泵; 数量=6"),
            "A3:B3": ("设备 / 数量", "设备=阀门; 数量=8"),
            "C2:D2": ("岗位 / 负责人", "岗位=仓库; 负责人=张三"),
            "C3:D3": ("岗位 / 负责人", "岗位=机房; 负责人=李四"),
            "A5:A5": ("", "第1列=盘点说明保留在表格范围之外"),
        }
        table_count = 3
    elif layout == "declared_and_plain":
        for row in (("设备", "数量", "支出", "金额"), ("泵", 6, "培训", 300)):
            sheet.append(row)
        sheet.add_table(Table(displayName="Inventory", ref="A1:B2"))
        expected = {
            "A2:B2": ("设备 / 数量", "设备=泵; 数量=6"),
            "C2:D2": ("支出 / 金额", "支出=培训; 金额=300"),
        }
        table_count = 2
    elif layout == "gap_column":
        for row in (
            ("设备", "数量", None, "备注"),
            ("泵", 6, None, "检修"),
            ("阀门", 8, None, "备件"),
        ):
            sheet.append(row)
        expected = {
            2: ("设备 / 数量 / 备注", "第3列=; 设备=泵; 数量=6; 备注=检修"),
            3: ("设备 / 数量 / 备注", "第3列=; 设备=阀门; 数量=8; 备注=备件"),
        }
    elif layout == "merged":
        sheet.append(["设备", "性能", None])
        sheet.append([None, "强度", "模量"])
        sheet.merge_cells("A1:A2")
        sheet.merge_cells("B1:C1")
        sheet.append(["试样", 3500, 230])
        expected = {
            3: ("设备 / 性能 / 强度 / 性能 / 模量", "设备=试样; 性能 / 强度=3500; 性能 / 模量=230")
        }
    elif layout in {"single", "single_repeated_record"}:
        after_gap = ("仓库", "张三") if layout == "single_repeated_record" else ("机房", "李四")
        for row in (
            ("位置", "负责人"),
            ("仓库", "张三"),
            (None, None),
            after_gap,
            ("展厅", "王五"),
        ):
            sheet.append(row)
        if layout == "single":
            review_range = "A1:B5"
        else:
            expected = {
                2: ("位置 / 负责人", "位置=仓库; 负责人=张三"),
                4: ("位置 / 负责人", "位置=仓库; 负责人=张三"),
                5: ("位置 / 负责人", "位置=展厅; 负责人=王五"),
            }
    elif layout == "gap_with_error":
        for row in (
            ("设备", "数量"),
            (None, None),
            ("泵", "未盘点"),
            ("阀门", 6),
            (None, None),
            ("风扇", "#N/A"),
            ("电机", 2),
        ):
            sheet.append(row)
        expected = {
            3: ("设备 / 数量", "设备=泵; 数量=未盘点"),
            4: ("设备 / 数量", "设备=阀门; 数量=6"),
            6: ("设备 / 数量", "设备=风扇; 数量=#N/A"),
            7: ("设备 / 数量", "设备=电机; 数量=2"),
        }
    elif layout == "stacked_merged":
        for row in (
            ("设备", "数量"),
            ("泵", 6),
            (None, None),
            ("试样", "性能", None),
            (None, "强度", "模量"),
            ("试样甲", 3500, 230),
        ):
            sheet.append(row)
        sheet.merge_cells("A4:A5")
        sheet.merge_cells("B4:C4")
        expected = {
            2: ("设备 / 数量", "设备=泵; 数量=6"),
            6: (
                "试样 / 性能 / 强度 / 性能 / 模量",
                "试样=试样甲; 性能 / 强度=3500; 性能 / 模量=230",
            ),
        }
    else:
        for row in (
            ("设备", "数量"),
            ("泵", 6),
            (None, None),
            ("阀门", 8),
            (None, None),
            ("支出", "金额"),
            ("培训", 300),
        ):
            sheet.append(row)
        expected = {
            2: ("设备 / 数量", "设备=泵; 数量=6"),
            4: ("设备 / 数量", "设备=阀门; 数量=8"),
            7: ("支出 / 金额", "支出=培训; 金额=300"),
        }
    if review_range:
        other = workbook.create_sheet("正常表", 0)
        other.append(["部门", "数量"])
        other.append(["仓库", 2])
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    payload = buffer.getvalue()
    digest = hashlib.sha256(payload).hexdigest()
    versions = _VersionStore(revision_hash=digest)
    versions.revision = versions.revision.model_copy(
        update={
            "byte_size": len(payload),
            "media_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }
    )
    content = KnowledgeBaseContentVersion.model_validate(
        {
            **_content().model_dump(exclude={"manifest", "manifest_hash"}),
            "manifest": [
                _content()
                .manifest[0]
                .model_copy(
                    update={
                        "content_hash": digest,
                        "display_name": "ledger.xlsx",
                    }
                )
            ],
        }
    )
    monkeypatch.setattr(versions, "get_content_version", lambda _kb, _id: content)
    monkeypatch.setenv("FF_V2_ENHANCED_XLSX_NORMALIZATION", "true")
    vectors = InMemoryVectorStore(
        SimpleNamespace(
            fingerprint="fake:embedding-v1",
            embed_documents=lambda texts: [[1.0] for _ in texts],
            embed_query=lambda _text: [1.0],
        )
    )
    ingestion = IngestionService(
        build_parser_router(Settings(_env_file=None)),
        vectors,
        InMemoryTableFactRepository(),
        collection="compatibility",
    )
    builder, _, artifacts = _builder(
        tmp_path,
        version_store=versions,
        blob_store=_BlobStore(payload),
        vectors=vectors,
        ingestion_service=ingestion,
    )

    if review_range:
        with pytest.raises(HTTPException) as raised:
            _invoke(lambda: _build_candidate_for_api(builder, content))
        assert raised.value.status_code == 409
        assert raised.value.detail["code"] == "KNOWLEDGE_BASE_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED"
        assert "ledger.xlsx" in raised.value.detail["message"]
        assert f"台账!{review_range}" in raised.value.detail["message"]
        assert "人工确认" in raised.value.detail["message"]
        index = versions.document_indexes[0]
        assert index.status == "failed" and index.chunk_count == 0
        assert index.failure_code == "DOCUMENT_INDEX_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED"
        with pytest.raises(CandidateIndexBuildError, match="CANDIDATE_INDEX_ARTIFACT_UNREADABLE"):
            artifacts.get_document_index_artifact("kb-1", "document-index-server")
        assert versions.active_release_id == "active-before-build"
        return

    result = _build(builder, content)
    assert result.document_index_version.status == "ready"
    _, collection = artifacts.resolve_document_index_artifact("kb-1", "document-index-server")
    records = vectors.list_by_file(collection, "doc-1", kb_id="kb-1")
    assert {record.metadata["source_span"]: record.text for record in records} == {
        (f"台账:r{sheet_row - 1}" if isinstance(sheet_row, int) else f"台账!{sheet_row}"): (
            f"table_title: {titles[sheet_row]}\n" if sheet_row in titles else ""
        )
        + (f"headers: {headers}\nrow: {row}" if headers else f"row: {row}")
        for sheet_row, (headers, row) in expected.items()
    }
    assert len({record.metadata["table_id"] for record in records}) == table_count
    assert result.document_artifact.chunk_count == len(expected)


def test_empty_content_version_builds_ready_zero_artifacts_and_restarts_from_disk(
    tmp_path: Path,
) -> None:
    builder, versions, artifacts = _builder(tmp_path)

    result = _build(builder, _empty_content())
    restarted = FileSystemKnowledgeBaseCandidateIndexArtifactStore(
        tmp_path / "artifacts",
        vector_store=builder.vector_store,
    )

    assert result.document_index_version.chunk_count == 0
    assert result.table_fact_index_version.fact_count == 0
    assert restarted.get_document_index_artifact("kb-1", "document-index-server") == (
        result.document_artifact
    )
    assert restarted.get_table_fact_index_artifact("kb-1", "table-fact-index-server") == (
        result.table_fact_artifact
    )
    assert versions.active_release_id == "active-before-build"


def test_build_surface_rejects_manifest_drift_and_hides_server_owned_fields(
    tmp_path: Path,
) -> None:
    builder, versions, _artifacts = _builder(tmp_path)
    with pytest.raises(ValueError, match="CONTENT_VERSION_BINDING_MISMATCH"):
        builder.build(
            kb_id="kb-1",
            content_version_id="content-1",
            expected_content_manifest_hash="0" * 64,
            authorization=_AUTHORIZATION,
            expected_state=_EXPECTED_STATE,
        )
    parameters = inspect.signature(KnowledgeBaseCandidateIndexBuilder.build).parameters
    for name in (
        "document_index_version_id",
        "table_fact_index_version_id",
        "index_version",
        "embedding_fingerprint",
        "retain_until",
    ):
        assert name not in parameters
    assert versions.document_indexes == []


def test_reinspection_detects_vector_artifact_drift_without_exposing_backend_ref(
    tmp_path: Path,
) -> None:
    vectors = _VectorStore()
    builder, _versions, artifacts = _builder(tmp_path, vectors=vectors)
    result = _build(builder, _content())
    collection = next(iter(vectors.records))
    vectors.records[collection][0].text = "tampered evidence"

    with pytest.raises(ValueError, match="DOCUMENT_INDEX_ARTIFACT_HASH_MISMATCH"):
        artifacts.get_document_index_artifact("kb-1", "document-index-server")
    assert "backend_ref" not in result.document_artifact.model_dump()


@pytest.mark.parametrize(
    ("case", "expected_code"),
    [
        ("revision_hash", "MANIFEST_REVISION_MISMATCH"),
        ("blob_hash", "REVISION_BLOB_HASH_DRIFT"),
        ("partial", "DOCUMENT_INDEX_PARTIAL_EMBEDDING"),
        ("unknown", "DOCUMENT_INDEX_UNKNOWN_DOCUMENT"),
        ("outside_fact", "TABLE_FACT_INDEX_UNKNOWN_DOCUMENT"),
    ],
)
def test_candidate_index_failures_are_terminal_and_never_change_active_pointer(
    tmp_path: Path,
    case: str,
    expected_code: str,
) -> None:
    versions = _VersionStore(revision_hash="b" * 64) if case == "revision_hash" else _VersionStore()
    blob_store = _BlobStore(b"drift") if case == "blob_hash" else _BlobStore()
    vectors = _VectorStore(partial=case == "partial", unknown_document=case == "unknown")
    builder, versions, _artifacts = _builder(
        tmp_path,
        version_store=versions,
        blob_store=blob_store,
        vectors=vectors,
        outside_fact=case == "outside_fact",
    )

    with pytest.raises(ValueError, match=expected_code):
        _build(builder, _content())

    assert versions.document_indexes[-1].status == "failed"
    assert versions.document_indexes[-1].failure_code == expected_code
    assert versions.table_indexes[-1].status == "failed"
    assert versions.table_indexes[-1].failure_code == expected_code
    assert versions.active_release_id == "active-before-build"


class _SequenceClock:
    def __init__(self, *values: datetime) -> None:
        self._values = iter(values)

    def __call__(self) -> datetime:
        return next(self._values)


def test_candidate_build_uses_injected_clock_for_deadline(tmp_path: Path) -> None:
    builder, versions, _artifacts = _builder(
        tmp_path,
        clock=_SequenceClock(_NOW, _NOW + timedelta(hours=4, microseconds=1)),
    )

    with pytest.raises(ValueError, match="CANDIDATE_INDEX_BUILD_DEADLINE_EXCEEDED"):
        _build(builder, _content())

    assert versions.document_indexes[-1].status == "failed"
    assert versions.table_indexes[-1].status == "failed"
    assert versions.document_indexes[-1].created_at == _NOW


class _FailFirstAtomicPairStore(_VersionStore):
    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    def add_candidate_index_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseCandidateIndexPairCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ):
        if candidate.status == "ready" and not self.failed:
            self.failed = True
            raise RuntimeError("forced second-row transaction failure")
        return super().add_candidate_index_candidate(
            kb_id,
            candidate,
            authorization=authorization,
            expected_state=expected_state,
        )


def test_atomic_pair_failure_never_leaves_a_single_ready_terminal(tmp_path: Path) -> None:
    versions = _FailFirstAtomicPairStore()
    builder, versions, _artifacts = _builder(tmp_path, version_store=versions)

    with pytest.raises(RuntimeError, match="forced second-row transaction failure"):
        _build(builder, _content())

    assert versions.document_indexes == []
    assert versions.table_indexes == []


def test_sqlite_pair_writer_rolls_back_document_when_table_insert_conflicts(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'atomic-pair.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteKnowledgeBaseVersionStore(sessions)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    versions = _VersionStore()
    store.add_document("kb-1", versions.document)
    store.add_revision("kb-1", versions.revision)
    store.add_content_version("kb-1", _content())
    existing_table = KnowledgeBaseTableFactIndexVersion(
        table_fact_index_version_id="existing-table-index",
        kb_id="kb-1",
        content_version_id="content-1",
        version=99,
        status="ready",
        content_manifest_hash=_content().manifest_hash,
        artifact_hash="e" * 64,
        fact_count=0,
        created_at=_NOW,
        ready_at=_NOW,
        retain_until=_RETAIN,
    )
    store.add_table_fact_index_version("kb-1", existing_table)
    document = KnowledgeBaseDocumentIndexVersion(
        document_index_version_id="document-pair-rollback",
        kb_id="kb-1",
        content_version_id="content-1",
        version=99,
        status="ready",
        content_manifest_hash=_content().manifest_hash,
        artifact_hash="d" * 64,
        embedding_fingerprint="fake:embedding-v1",
        chunk_count=1,
        created_at=_NOW,
        ready_at=_NOW,
        retain_until=_RETAIN,
    )
    conflicting_table = existing_table.model_copy(
        update={"table_fact_index_version_id": "table-pair-conflict"}
    )

    with pytest.raises(KnowledgeBaseVersionStoreConflict, match="candidate index pair"):
        store.add_candidate_index_versions("kb-1", document, conflicting_table)

    assert store.get_document_index_version("kb-1", "document-pair-rollback") is None
    assert store.get_table_fact_index_version("kb-1", "existing-table-index") == existing_table


def test_descriptor_publish_is_create_once_and_conflict_preserves_winner(tmp_path: Path) -> None:
    builder, _versions, artifacts = _builder(tmp_path)
    result = _build(builder, _content())
    conflicting = result.document_artifact.model_copy(update={"artifact_hash": "f" * 64})
    vector_inspection = builder.vector_store.inspect_collection(
        next(iter(builder.vector_store.records))
    )

    with pytest.raises(ValueError, match="CANDIDATE_INDEX_ARTIFACT_CONFLICT"):
        artifacts.write_document_index_artifact(
            document_index_version_id="document-index-server",
            inspection=conflicting,
            vector_inspection=vector_inspection,
        )

    assert artifacts.get_document_index_artifact("kb-1", "document-index-server") == (
        result.document_artifact
    )


def test_concurrent_descriptor_publish_has_one_immutable_winner(tmp_path: Path) -> None:
    builder, _versions, artifacts = _builder(tmp_path)
    result = _build(builder, _content())
    first = result.document_artifact
    second = first.model_copy(update={"smoke_document_ids": ()})
    vector_inspection = builder.vector_store.inspect_collection(
        next(iter(builder.vector_store.records))
    )
    barrier = threading.Barrier(2)

    def publish(inspection) -> str:
        barrier.wait()
        try:
            artifacts.write_document_index_artifact(
                document_index_version_id="document-index-concurrent",
                inspection=inspection,
                vector_inspection=vector_inspection,
            )
        except CandidateIndexBuildError as exc:
            assert exc.code == "CANDIDATE_INDEX_ARTIFACT_CONFLICT"
            return "conflict"
        return "published"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(publish, (first, second)))

    assert sorted(outcomes) == ["conflict", "published"]
    assert artifacts.get_document_index_artifact("kb-1", "document-index-concurrent") in {
        first,
        second,
    }
