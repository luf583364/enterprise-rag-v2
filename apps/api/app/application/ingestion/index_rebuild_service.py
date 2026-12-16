"""P8-2 index rebuild orchestration.

Rebuilds a KB's enabled raw files into a new immutable collection and leaves
activation as an explicit follow-up step.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from app.application.ingestion.ingestion_service import (
    IngestionArtifactBindingV1,
    IngestionService,
    candidate_source_suffix,
)
from app.application.knowledge_base.knowledge_base_model_task_scope import (
    KnowledgeBaseDocumentModelScopeFactory,
    KnowledgeBaseDocumentModelTaskV1,
    KnowledgeBaseDocumentSourceBindingV1,
)
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.base import XlsxTableBoundaryReview
from app.domain.knowledge_base.documents import KnowledgeBaseContentVersion
from app.domain.knowledge_base.index_registry import (
    DocumentIndexArtifactInspectionV1,
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
    ModelAccessEmbeddingSnapshotBindingV1,
    TableFactIndexArtifactInspectionV1,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseCandidateIndexPairCandidate,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.table_facts.models import TableFact
from app.infrastructure.vector.base import VectorCollectionArtifactInspection
from app.infrastructure.embedding.base import PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX

_FACT_ARTIFACT_SCHEMA_VERSION = "table-facts-artifact.v1"
_CANDIDATE_DOCUMENT_ARTIFACT_SCHEMA = "knowledge-base-document-index-artifact.v1"
_CANDIDATE_TABLE_ARTIFACT_SCHEMA = "knowledge-base-table-fact-index-artifact.v1"
_CANDIDATE_DOCUMENT_DESCRIPTOR_SCHEMA = "candidate-document-index-descriptor.v1"
_CANDIDATE_TABLE_DESCRIPTOR_SCHEMA = "candidate-table-fact-index-descriptor.v1"
_MAX_CANDIDATE_BUILD_DURATION = timedelta(hours=4)
_CANDIDATE_RETENTION = timedelta(days=360)
DEFAULT_KNOWLEDGE_BASE_CANDIDATE_ARTIFACT_RELATIVE_ROOT = Path(
    "data/knowledge_base_candidate_indexes"
)


def default_knowledge_base_candidate_artifact_root() -> Path:
    """Single repository-local root for Batch3 immutable descriptors."""

    return (
        Path(__file__).resolve().parents[5]
        / DEFAULT_KNOWLEDGE_BASE_CANDIDATE_ARTIFACT_RELATIVE_ROOT
    )


class IndexRebuildService:
    def __init__(
        self,
        *,
        registry: Any,
        ingestion_service: IngestionService,
        vector_store: Any,
        jobs: Any,
        file_store: Any,
        embedding_fingerprint: str = "",
    ) -> None:
        self._registry = registry
        self._ingestion = ingestion_service
        self._vector_store = vector_store
        self._jobs = jobs
        self._file_store = file_store
        self._embedding_fingerprint = embedding_fingerprint

    def rebuild(self, kb_id: str, *, embedding_fingerprint: str | None = None) -> dict[str, Any]:
        fingerprint = (
            self._embedding_fingerprint if embedding_fingerprint is None else embedding_fingerprint
        )
        enabled_jobs = [job for job in self._jobs.values() if job.kb_id == kb_id and job.enabled]
        if not enabled_jobs:
            raise ValueError(f"knowledge base {kb_id!r} has no enabled files")
        missing_files = [
            job.file_id
            for job in enabled_jobs
            if self._file_store.path_for_file(job.kb_id, job.file_id) is None
        ]
        if missing_files:
            raise ValueError(f"raw files missing for enabled file ids: {', '.join(missing_files)}")

        old_collection = self._registry.active_collection(kb_id)
        version = self._registry.create_version(kb_id, embedding_fingerprint=fingerprint)
        new_collection = version["collection"]

        per_file: dict[str, int] = {}
        sample_queries: list[str] = []
        total_chunks = 0
        pending_facts: list[TableFact] = []
        artifact_path: Path | None = None
        try:
            for existing in enabled_jobs:
                path = self._file_store.path_for_file(existing.kb_id, existing.file_id)
                assert path is not None
                job = IngestionJob(
                    job_id=existing.job_id,
                    kb_id=existing.kb_id,
                    file_id=existing.file_id,
                    file_name=existing.file_name,
                    content_type=existing.content_type,
                    content_hash=existing.content_hash,
                    knowledge_metadata=dict(existing.knowledge_metadata),
                    enabled=existing.enabled,
                    created_at=existing.created_at,
                    updated_at=existing.updated_at,
                )

                def _log(current: IngestionJob) -> None:
                    self._jobs[job.job_id] = current
                    appender = getattr(self._jobs, "append_log", None)
                    if appender is not None:
                        appender(
                            job.job_id,
                            current.status.value,
                            f"rebuild {version['index_id']}",
                        )

                result = self._ingestion.ingest(
                    job,
                    str(path),
                    collection=new_collection,
                    publish_facts=False,
                    on_stage=_log,
                )
                if result.chunk_count <= 0:
                    reason = str(getattr(result, "error", "") or job.error or "").strip()
                    if reason:
                        raise ValueError(reason)
                    raise ValueError(f"rebuild produced no chunks for file {existing.file_id}")
                pending_facts.extend(getattr(result, "unpublished_facts", []))
                self._jobs[job.job_id] = job
                per_file[existing.file_id] = result.chunk_count
                total_chunks += result.chunk_count
                records = self._vector_store.list_by_file(
                    new_collection, existing.file_id, kb_id=kb_id
                )
                sample_queries.extend(_sample_text(record.text) for record in records[:2])

            sample_query_hits = [
                {
                    "query": query,
                    "old_hits": len(
                        self._vector_store.query(
                            old_collection,
                            query,
                            top_k=5,
                            where={"kb_id": kb_id, "enabled": True},
                        )
                    ),
                    "new_hits": len(
                        self._vector_store.query(
                            new_collection,
                            query,
                            top_k=5,
                            where={"kb_id": kb_id, "enabled": True},
                        )
                    ),
                }
                for query in sample_queries[:3]
                if query
            ]
            if not sample_query_hits or any(item["new_hits"] <= 0 for item in sample_query_hits):
                raise ValueError(
                    "REBUILD_RETRIEVAL_VERIFICATION_FAILED: new index returned zero sample hits"
                )
            report = {
                "embedding_fingerprint": fingerprint,
                "enabled_file_count": len(enabled_jobs),
                "rebuilt_file_count": len(per_file),
                "per_file_chunk_counts": per_file,
                "sample_query_hits": sample_query_hits,
                "source_snapshot": [
                    {
                        "job_id": job.job_id,
                        "file_id": job.file_id,
                        "content_hash": job.content_hash,
                        "raw_sha256": hashlib.sha256(
                            self._file_store.read(job.kb_id, job.file_id) or b""
                        ).hexdigest(),
                        "enabled": job.enabled,
                    }
                    for job in sorted(enabled_jobs, key=lambda item: (item.file_id, item.job_id))
                ],
            }
            artifact_path = self._fact_artifact_path(version, enabled_jobs)
            report["table_facts_artifact"] = _write_fact_artifact(
                artifact_path,
                index_id=version["index_id"],
                kb_id=kb_id,
                facts=pending_facts,
            )
            self._registry.mark_ready(
                version["index_id"],
                chunk_count=total_chunks,
                validation=report,
            )
        except Exception as exc:
            if artifact_path is not None:
                artifact_path.unlink(missing_ok=True)
            self._registry.mark_failed(version["index_id"], error=str(exc))
            for existing in enabled_jobs:
                self._jobs[existing.job_id] = existing
            raise
        return next(
            row for row in self._registry.list(kb_id) if row["index_id"] == version["index_id"]
        )

    def activate(self, version: dict[str, Any]) -> dict[str, Any]:
        """Publish the version-bound facts and activate its vector collection together."""
        index_id = str(version["index_id"])
        kb_id = str(version["kb_id"])
        current = next(
            (row for row in self._registry.list(kb_id) if row["index_id"] == index_id),
            None,
        )
        if current is None:
            raise KeyError(index_id)
        if current["status"] != "ready":
            raise ValueError(f"cannot activate {current['status']} index")
        artifact = (current.get("validation_json") or {}).get("table_facts_artifact")
        if not isinstance(artifact, dict):
            raise ValueError("ready index is missing its table-facts artifact")
        snapshot = (current.get("validation_json") or {}).get("source_snapshot")
        if not isinstance(snapshot, list) or not snapshot:
            raise ValueError("ready index is missing its source snapshot")
        pending_jobs = self._validate_source_snapshot(kb_id, snapshot)
        facts = _read_fact_artifact(
            self._fact_artifact_path(current, pending_jobs),
            artifact=artifact,
            index_id=index_id,
            kb_id=kb_id,
        )
        snapshot_file_ids = {job.file_id for job in pending_jobs}
        if any(fact.file_id not in snapshot_file_ids for fact in facts):
            raise ValueError("table-facts artifact contains a file outside the source snapshot")
        publication = self._ingestion.publish_table_facts(kb_id=kb_id, facts=facts)
        try:
            for job in pending_jobs:
                ready = job.model_copy(deep=True)
                ready.status = IngestionStatus.ready
                ready.stage = IngestionStatus.ready.value
                ready.progress = 100
                ready.error = None
                self._jobs[ready.job_id] = ready
            self._registry.activate(index_id)
        except Exception as exc:
            rollback_errors: list[str] = []
            for job in pending_jobs:
                try:
                    self._jobs[job.job_id] = job
                except Exception as job_exc:
                    rollback_errors.append(f"job {job.job_id}: {job_exc}")
            try:
                publication.rollback()
            except Exception as fact_exc:
                rollback_errors.append(f"facts: {fact_exc}")
            if rollback_errors:
                raise RuntimeError(
                    f"{exc}; ACTIVATION_ROLLBACK_FAILED: {'; '.join(rollback_errors)}"
                ) from exc
            raise
        return next(row for row in self._registry.list(kb_id) if row["index_id"] == index_id)

    def _enabled_jobs(self, kb_id: str) -> list[IngestionJob]:
        return [job for job in self._jobs.values() if job.kb_id == kb_id and job.enabled]

    def _validate_source_snapshot(
        self,
        kb_id: str,
        snapshot: list[dict[str, Any]],
    ) -> list[IngestionJob]:
        current_by_file = {
            job.file_id: job for job in self._jobs.values() if job.kb_id == kb_id and job.enabled
        }
        if set(current_by_file) != {str(item.get("file_id") or "") for item in snapshot}:
            raise ValueError("INDEX_SOURCE_SNAPSHOT_DRIFT: enabled file set changed")
        matched: list[IngestionJob] = []
        for item in snapshot:
            file_id = str(item.get("file_id") or "")
            job = current_by_file[file_id]
            expected_raw_hash = str(item.get("raw_sha256") or "")
            raw = self._file_store.read(kb_id, file_id)
            raw_hash = hashlib.sha256(raw).hexdigest() if raw is not None else ""
            if (
                job.job_id != item.get("job_id")
                or job.content_hash != item.get("content_hash")
                or item.get("enabled") is not True
                or not job.enabled
                or job.status is not IngestionStatus.pending_activation
                or raw is None
                or not expected_raw_hash
                or raw_hash != expected_raw_hash
            ):
                raise ValueError(f"INDEX_SOURCE_SNAPSHOT_DRIFT: file {file_id} changed")
            matched.append(job.model_copy(deep=True))
        return matched

    def _fact_artifact_path(
        self,
        version: dict[str, Any],
        jobs: list[IngestionJob],
    ) -> Path:
        if not jobs:
            raise ValueError(f"knowledge base {version['kb_id']!r} has no enabled files")
        raw_path = self._file_store.path_for_file(jobs[0].kb_id, jobs[0].file_id)
        if raw_path is None:
            raise ValueError("cannot resolve raw root for table-facts artifact")
        root = (raw_path.parents[1].parent / "index_versions").resolve()
        artifact_dir = hashlib.sha256(str(version["index_id"]).encode("utf-8")).hexdigest()
        target = (root / artifact_dir / "table_facts.json").resolve()
        if root not in target.parents:
            raise ValueError("table-facts artifact escaped its controlled root")
        return target


def _sample_text(text: str) -> str:
    compact = " ".join(str(text or "").split())
    return " ".join(compact.split()[:8])


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _write_fact_artifact(
    path: Path,
    *,
    index_id: str,
    kb_id: str,
    facts: list[TableFact],
) -> dict[str, Any]:
    payload = {
        "schema_version": _FACT_ARTIFACT_SCHEMA_VERSION,
        "index_id": index_id,
        "kb_id": kb_id,
        "facts": [fact.model_dump(mode="json") for fact in facts],
    }
    encoded = _canonical_json(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_bytes(encoded)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    artifact_dir = hashlib.sha256(index_id.encode("utf-8")).hexdigest()
    return {
        "schema_version": payload["schema_version"],
        "ref": f"index_versions/{artifact_dir}/table_facts.json",
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "count": len(facts),
    }


def _read_fact_artifact(
    path: Path,
    *,
    artifact: dict[str, Any],
    index_id: str,
    kb_id: str,
) -> list[TableFact]:
    if artifact.get("schema_version") != _FACT_ARTIFACT_SCHEMA_VERSION:
        raise ValueError("unsupported table-facts artifact descriptor schema")
    artifact_dir = hashlib.sha256(index_id.encode("utf-8")).hexdigest()
    expected_ref = f"index_versions/{artifact_dir}/table_facts.json"
    if str(artifact.get("ref") or "") != expected_ref:
        raise ValueError("table-facts artifact reference does not match the index version")
    encoded = path.read_bytes()
    if hashlib.sha256(encoded).hexdigest() != artifact.get("sha256"):
        raise ValueError("table-facts artifact checksum mismatch")
    payload = json.loads(encoded.decode("utf-8"))
    if payload.get("schema_version") != _FACT_ARTIFACT_SCHEMA_VERSION:
        raise ValueError("unsupported table-facts artifact payload schema")
    if payload.get("index_id") != index_id or payload.get("kb_id") != kb_id:
        raise ValueError("table-facts artifact identity mismatch")
    facts = [TableFact.model_validate(item) for item in payload.get("facts", [])]
    if len(facts) != int(artifact.get("count", -1)):
        raise ValueError("table-facts artifact count mismatch")
    if any(fact.kb_id != kb_id for fact in facts):
        raise ValueError("table-facts artifact contains another knowledge base")
    if len({fact.fact_id for fact in facts}) != len(facts):
        raise ValueError("table-facts artifact contains duplicate fact ids")
    return facts


class CandidateIndexBuildError(ValueError):
    """Typed fail-closed candidate build error safe for persisted failure_code."""

    def __init__(
        self,
        code: str,
        *,
        ocr_pages: tuple[int, ...] = (),
        xlsx_boundary_review: XlsxTableBoundaryReview | None = None,
        document_name: str | None = None,
        document_id: str | None = None,
    ) -> None:
        self.code = code
        self.ocr_pages = ocr_pages
        self.document_name = document_name
        self.document_id = document_id
        self.xlsx_boundary_review = xlsx_boundary_review
        super().__init__(code)


class KnowledgeBaseCandidateIndexArtifactReader(Protocol):
    """Re-open immutable candidate artifacts by logical version identity."""

    def get_document_index_artifact(
        self,
        kb_id: str,
        document_index_version_id: str,
    ) -> DocumentIndexArtifactInspectionV1: ...

    def get_document_chunk_counts(
        self,
        kb_id: str,
        document_index_version_id: str,
    ) -> dict[str, int]: ...

    def get_table_fact_index_artifact(
        self,
        kb_id: str,
        table_fact_index_version_id: str,
    ) -> TableFactIndexArtifactInspectionV1: ...

    def resolve_document_index_artifact(
        self,
        kb_id: str,
        document_index_version_id: str,
    ) -> tuple[DocumentIndexArtifactInspectionV1, str]: ...

    def resolve_table_fact_index_artifact(
        self,
        kb_id: str,
        table_fact_index_version_id: str,
    ) -> tuple[TableFactIndexArtifactInspectionV1, tuple[TableFact, ...]]: ...


class KnowledgeBaseCandidateIndexBuildResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document_index_version: KnowledgeBaseDocumentIndexVersion
    table_fact_index_version: KnowledgeBaseTableFactIndexVersion
    document_artifact: DocumentIndexArtifactInspectionV1
    table_fact_artifact: TableFactIndexArtifactInspectionV1


class FileSystemKnowledgeBaseCandidateIndexArtifactStore(KnowledgeBaseCandidateIndexArtifactReader):
    """Server-only descriptors; physical backend refs never enter safe DTOs."""

    def __init__(self, root: Path | str, *, vector_store: Any) -> None:
        self._root = Path(root).resolve()
        self._vector_store = vector_store

    def write_document_index_artifact(
        self,
        *,
        document_index_version_id: str,
        inspection: DocumentIndexArtifactInspectionV1,
        vector_inspection: VectorCollectionArtifactInspection,
    ) -> None:
        payload = {
            "schema_version": _CANDIDATE_DOCUMENT_DESCRIPTOR_SCHEMA,
            "kb_id": inspection.kb_id,
            "document_index_version_id": document_index_version_id,
            "backend_ref": vector_inspection.backend_ref,
            "inspection": inspection.model_dump(mode="json"),
        }
        _write_candidate_descriptor(
            self._artifact_path("document", document_index_version_id),
            payload,
        )

    def write_table_fact_index_artifact(
        self,
        *,
        table_fact_index_version_id: str,
        inspection: TableFactIndexArtifactInspectionV1,
        facts: list[TableFact],
    ) -> None:
        payload = {
            "schema_version": _CANDIDATE_TABLE_DESCRIPTOR_SCHEMA,
            "kb_id": inspection.kb_id,
            "table_fact_index_version_id": table_fact_index_version_id,
            "inspection": inspection.model_dump(mode="json"),
            "facts": [fact.model_dump(mode="json") for fact in facts],
        }
        _write_candidate_descriptor(
            self._artifact_path("table", table_fact_index_version_id),
            payload,
        )

    def get_document_index_artifact(
        self,
        kb_id: str,
        document_index_version_id: str,
    ) -> DocumentIndexArtifactInspectionV1:
        return self.resolve_document_index_artifact(kb_id, document_index_version_id)[0]

    def get_document_chunk_counts(
        self,
        kb_id: str,
        document_index_version_id: str,
    ) -> dict[str, int]:
        inspection, _, vector_inspection = self._read_verified_document_index_artifact(
            kb_id,
            document_index_version_id,
        )
        counts = {document_id: 0 for document_id in inspection.document_ids}
        for record in vector_inspection.records:
            if record.document_id is None or record.document_id not in counts:
                raise CandidateIndexBuildError("DOCUMENT_INDEX_UNKNOWN_DOCUMENT")
            counts[record.document_id] += 1
        return dict(sorted(counts.items()))

    def resolve_document_index_artifact(
        self,
        kb_id: str,
        document_index_version_id: str,
    ) -> tuple[DocumentIndexArtifactInspectionV1, str]:
        inspection, backend_ref, _ = self._read_verified_document_index_artifact(
            kb_id,
            document_index_version_id,
        )
        return inspection, backend_ref

    def _read_verified_document_index_artifact(
        self,
        kb_id: str,
        document_index_version_id: str,
    ) -> tuple[
        DocumentIndexArtifactInspectionV1,
        str,
        VectorCollectionArtifactInspection,
    ]:
        payload = _read_candidate_descriptor(
            self._artifact_path("document", document_index_version_id)
        )
        if (
            payload.get("schema_version") != _CANDIDATE_DOCUMENT_DESCRIPTOR_SCHEMA
            or payload.get("kb_id") != kb_id
            or payload.get("document_index_version_id") != document_index_version_id
        ):
            raise CandidateIndexBuildError("DOCUMENT_INDEX_ARTIFACT_IDENTITY_MISMATCH")
        backend_ref = payload.get("backend_ref")
        if not isinstance(backend_ref, str) or not backend_ref:
            raise CandidateIndexBuildError("DOCUMENT_INDEX_BACKEND_REF_INVALID")
        inspection = DocumentIndexArtifactInspectionV1.model_validate(payload.get("inspection"))
        vector_inspection = self._vector_store.inspect_collection(backend_ref)
        rebuilt = _document_artifact_inspection(
            kb_id=inspection.kb_id,
            content_version_id=inspection.content_version_id,
            content_manifest_hash=inspection.content_manifest_hash,
            vector_inspection=vector_inspection,
            expected_document_ids=set(inspection.document_ids),
            smoke_document_ids=inspection.smoke_document_ids,
            validate_bindings=False,
            expected_embedding_fingerprint=inspection.embedding_fingerprint,
            model_access_embedding_snapshot=inspection.model_access_embedding_snapshot,
        )
        if rebuilt != inspection:
            raise CandidateIndexBuildError("DOCUMENT_INDEX_ARTIFACT_HASH_MISMATCH")
        return inspection, backend_ref, vector_inspection

    def get_table_fact_index_artifact(
        self,
        kb_id: str,
        table_fact_index_version_id: str,
    ) -> TableFactIndexArtifactInspectionV1:
        return self.resolve_table_fact_index_artifact(kb_id, table_fact_index_version_id)[0]

    def resolve_table_fact_index_artifact(
        self,
        kb_id: str,
        table_fact_index_version_id: str,
    ) -> tuple[TableFactIndexArtifactInspectionV1, tuple[TableFact, ...]]:
        payload = _read_candidate_descriptor(
            self._artifact_path("table", table_fact_index_version_id)
        )
        if (
            payload.get("schema_version") != _CANDIDATE_TABLE_DESCRIPTOR_SCHEMA
            or payload.get("kb_id") != kb_id
            or payload.get("table_fact_index_version_id") != table_fact_index_version_id
        ):
            raise CandidateIndexBuildError("TABLE_FACT_INDEX_ARTIFACT_IDENTITY_MISMATCH")
        inspection = TableFactIndexArtifactInspectionV1.model_validate(payload.get("inspection"))
        facts = [TableFact.model_validate(item) for item in payload.get("facts", [])]
        rebuilt = _table_fact_artifact_inspection(
            kb_id=inspection.kb_id,
            content_version_id=inspection.content_version_id,
            content_manifest_hash=inspection.content_manifest_hash,
            facts=facts,
            expected_document_ids=set(inspection.document_ids),
        )
        if rebuilt != inspection:
            raise CandidateIndexBuildError("TABLE_FACT_INDEX_ARTIFACT_HASH_MISMATCH")
        return inspection, tuple(facts)

    def archive_artifact(self, kind: str, version_id: str) -> Path:
        return self._artifact_path(kind, version_id)

    def _artifact_path(self, kind: str, version_id: str) -> Path:
        if kind not in {"document", "table"}:
            raise ValueError("unsupported candidate artifact kind")
        digest = hashlib.sha256(version_id.encode("utf-8")).hexdigest()
        # Every variable path component is either allowlisted or a fixed SHA-256
        # digest. Keep containment lexical here: resolving a not-yet-created path
        # while another thread creates its parent is racy on Windows and can
        # intermittently produce a false PATH_ESCAPE result.
        path = self._root / kind / digest / "artifact.json"
        try:
            path.relative_to(self._root)
        except ValueError as exc:
            raise CandidateIndexBuildError("CANDIDATE_ARTIFACT_PATH_ESCAPE") from exc
        if path == self._root:
            raise CandidateIndexBuildError("CANDIDATE_ARTIFACT_PATH_ESCAPE")
        return path


class KnowledgeBaseCandidateIndexBuilder:
    """Build document and table-fact candidates without changing an active pointer."""

    def __init__(
        self,
        *,
        version_store: Any,
        blob_store: Any,
        ingestion_service: Any,
        vector_store: Any,
        artifact_store: FileSystemKnowledgeBaseCandidateIndexArtifactStore,
        id_factory: Callable[[str], str],
        embedding_fingerprint: str,
        model_access_embedding_snapshot: ModelAccessEmbeddingSnapshotBindingV1 | None = None,
        resolve_embedding_snapshot_fingerprint: Callable[
            [ModelAccessEmbeddingSnapshotBindingV1], str
        ]
        | None = None,
        document_model_scope_factory: KnowledgeBaseDocumentModelScopeFactory | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._versions = version_store
        self._blobs = blob_store
        self._ingestion = ingestion_service
        self._vector_store = vector_store
        self._artifacts = artifact_store
        self._id_factory = id_factory
        if (
            not isinstance(embedding_fingerprint, str)
            or not embedding_fingerprint.strip()
            or len(embedding_fingerprint) > 256
        ):
            raise ValueError("candidate embedding fingerprint must be a non-empty server value")
        self._embedding_fingerprint = embedding_fingerprint.strip()
        if (
            model_access_embedding_snapshot is not None
            and model_access_embedding_snapshot.embedding_fingerprint != self._embedding_fingerprint
        ):
            raise ValueError("candidate model snapshot does not match embedding fingerprint")
        if self._embedding_fingerprint.startswith(PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX) and (
            model_access_embedding_snapshot is None
            or resolve_embedding_snapshot_fingerprint is None
        ):
            raise ValueError("published candidate embeddings require an immutable model snapshot")
        self._model_access_embedding_snapshot = model_access_embedding_snapshot
        self._resolve_embedding_snapshot_fingerprint = resolve_embedding_snapshot_fingerprint
        self._document_model_scope_factory = document_model_scope_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def vector_store(self) -> Any:
        """Expose the injected server adapter for restart-oriented composition tests."""
        return self._vector_store

    def build(
        self,
        *,
        kb_id: str,
        content_version_id: str,
        expected_content_manifest_hash: str,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseCandidateIndexBuildResult:
        content_version = self._versions.get_content_version(kb_id, content_version_id)
        if (
            content_version is None
            or content_version.kb_id != kb_id
            or content_version.content_version_id != content_version_id
            or content_version.manifest_hash != expected_content_manifest_hash
        ):
            raise CandidateIndexBuildError("CONTENT_VERSION_BINDING_MISMATCH")
        document_index_version_id = self._id_factory("document-index")
        table_fact_index_version_id = self._id_factory("table-fact-index")
        started_at = self._clock()
        _require_aware_candidate_time(started_at, "started_at")
        retain_until = started_at + _MAX_CANDIDATE_BUILD_DURATION + _CANDIDATE_RETENTION
        if content_version.status != "ready":
            raise CandidateIndexBuildError("CONTENT_VERSION_NOT_READY")
        persisted_content = self._versions.get_content_version(
            content_version.kb_id,
            content_version.content_version_id,
        )
        if persisted_content != content_version:
            raise CandidateIndexBuildError("CONTENT_VERSION_BINDING_MISMATCH")

        collection = _candidate_collection_name(
            document_index_version_id,
            content_version.manifest_hash,
        )
        try:
            self._require_embedding_snapshot_ready()
            revisions = self._validate_manifest(content_version)
            facts = self._build_documents(
                content_version=content_version,
                revisions=revisions,
                collection=collection,
                document_index_version_id=document_index_version_id,
                created_at=started_at,
                authorization=authorization,
                expected_state=expected_state,
            )
            expected_ids = {item.document_id for item in content_version.manifest if item.enabled}
            vector_inspection = self._vector_store.inspect_collection(collection)
            smoke_ids = self._smoke_documents(
                collection,
                expected_ids,
                kb_id=kb_id,
                content_version=content_version,
                authorization=authorization,
                expected_state=expected_state,
            )
            document_artifact = _document_artifact_inspection(
                kb_id=content_version.kb_id,
                content_version_id=content_version.content_version_id,
                content_manifest_hash=content_version.manifest_hash,
                vector_inspection=vector_inspection,
                expected_document_ids=expected_ids,
                smoke_document_ids=smoke_ids,
                validate_bindings=True,
                expected_embedding_fingerprint=self._embedding_fingerprint,
                model_access_embedding_snapshot=self._model_access_embedding_snapshot,
                manifest_by_document={
                    item.document_id: item for item in content_version.manifest if item.enabled
                },
            )
            table_artifact = _table_fact_artifact_inspection(
                kb_id=content_version.kb_id,
                content_version_id=content_version.content_version_id,
                content_manifest_hash=content_version.manifest_hash,
                facts=facts,
                expected_document_ids=expected_ids,
            )
            self._artifacts.write_document_index_artifact(
                document_index_version_id=document_index_version_id,
                inspection=document_artifact,
                vector_inspection=vector_inspection,
            )
            self._artifacts.write_table_fact_index_artifact(
                table_fact_index_version_id=table_fact_index_version_id,
                inspection=table_artifact,
                facts=facts,
            )
            ready_at = self._clock()
            _require_aware_candidate_time(ready_at, "ready_at")
            if ready_at < started_at or ready_at - started_at > _MAX_CANDIDATE_BUILD_DURATION:
                raise CandidateIndexBuildError("CANDIDATE_INDEX_BUILD_DEADLINE_EXCEEDED")
            if retain_until < ready_at + _CANDIDATE_RETENTION:
                raise CandidateIndexBuildError("CANDIDATE_INDEX_RETENTION_TOO_SHORT")
            document_version = KnowledgeBaseDocumentIndexVersion(
                document_index_version_id=document_index_version_id,
                kb_id=content_version.kb_id,
                content_version_id=content_version.content_version_id,
                version=1,
                status="ready",
                content_manifest_hash=content_version.manifest_hash,
                artifact_hash=document_artifact.artifact_hash,
                embedding_fingerprint=self._embedding_fingerprint,
                chunk_count=document_artifact.chunk_count,
                created_at=started_at,
                ready_at=ready_at,
                retain_until=retain_until,
            )
            table_version = KnowledgeBaseTableFactIndexVersion(
                table_fact_index_version_id=table_fact_index_version_id,
                kb_id=content_version.kb_id,
                content_version_id=content_version.content_version_id,
                version=1,
                status="ready",
                content_manifest_hash=content_version.manifest_hash,
                artifact_hash=table_artifact.artifact_hash,
                fact_count=table_artifact.fact_count,
                created_at=started_at,
                ready_at=ready_at,
                retain_until=retain_until,
            )
        except Exception as exc:
            code = (
                exc.code
                if isinstance(exc, CandidateIndexBuildError)
                else "CANDIDATE_INDEX_BUILD_FAILED"
            )
            self._persist_failed(
                content_version=content_version,
                document_index_version_id=document_index_version_id,
                table_fact_index_version_id=table_fact_index_version_id,
                created_at=started_at,
                retain_until=retain_until,
                failure_code=code,
                authorization=authorization,
                expected_state=expected_state,
            )
            if isinstance(exc, CandidateIndexBuildError):
                raise
            raise CandidateIndexBuildError(code) from exc

        # The adapter owns one transaction for both terminal rows. If that
        # transaction fails, only isolated orphan artifacts remain for Batch 7
        # GC; never attempt two best-effort terminal writes here.
        candidate = KnowledgeBaseCandidateIndexPairCandidate(
            document_index_version_id=document_version.document_index_version_id,
            table_fact_index_version_id=table_version.table_fact_index_version_id,
            kb_id=content_version.kb_id,
            content_version_id=content_version.content_version_id,
            status="ready",
            content_manifest_hash=content_version.manifest_hash,
            document_artifact_hash=document_version.artifact_hash,
            embedding_fingerprint=self._embedding_fingerprint,
            chunk_count=document_version.chunk_count,
            table_fact_artifact_hash=table_version.artifact_hash,
            fact_count=table_version.fact_count,
            created_at=started_at,
            ready_at=ready_at,
            retain_until=retain_until,
        )
        persisted_document, persisted_table = self._versions.add_candidate_index_candidate(
            content_version.kb_id,
            candidate,
            authorization=authorization,
            expected_state=expected_state,
        )
        return KnowledgeBaseCandidateIndexBuildResult(
            document_index_version=persisted_document,
            table_fact_index_version=persisted_table,
            document_artifact=document_artifact,
            table_fact_artifact=table_artifact,
        )

    def _require_embedding_snapshot_ready(self) -> None:
        binding = self._model_access_embedding_snapshot
        if binding is None:
            return
        resolver = self._resolve_embedding_snapshot_fingerprint
        if resolver is None:
            raise CandidateIndexBuildError("CANDIDATE_EMBEDDING_SNAPSHOT_UNAVAILABLE")
        try:
            current = str(resolver(binding) or "").strip()
        except Exception as exc:
            raise CandidateIndexBuildError("CANDIDATE_EMBEDDING_SNAPSHOT_UNAVAILABLE") from exc
        if current != binding.embedding_fingerprint:
            raise CandidateIndexBuildError("CANDIDATE_EMBEDDING_SNAPSHOT_MISMATCH")

    def _validate_manifest(self, content_version: KnowledgeBaseContentVersion) -> dict[str, Any]:
        revisions: dict[str, Any] = {}
        for item in content_version.manifest:
            document = self._versions.get_document(content_version.kb_id, item.document_id)
            revision = self._versions.get_revision(content_version.kb_id, item.revision_id)
            if (
                document is None
                or revision is None
                or document.kb_id != content_version.kb_id
                or document.document_id != item.document_id
                or revision.kb_id != content_version.kb_id
                or revision.document_id != item.document_id
                or revision.revision_id != item.revision_id
                or revision.revision_number != item.revision_number
                or revision.content_hash != item.content_hash
            ):
                raise CandidateIndexBuildError("MANIFEST_REVISION_MISMATCH")
            if item.enabled and (document.tombstoned_at is not None or document.emergency_disabled):
                raise CandidateIndexBuildError("MANIFEST_DOCUMENT_NOT_ADMISSIBLE")
            revisions[item.document_id] = revision
        return revisions

    def _build_documents(
        self,
        *,
        content_version: KnowledgeBaseContentVersion,
        revisions: dict[str, Any],
        collection: str,
        document_index_version_id: str,
        created_at: datetime,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> list[TableFact]:
        facts: list[TableFact] = []
        with tempfile.TemporaryDirectory(prefix="kb-candidate-") as temporary:
            temporary_root = Path(temporary)
            for ordinal, item in enumerate(content_version.manifest):
                if not item.enabled:
                    continue
                revision = revisions[item.document_id]
                payload = self._blobs.read_revision_blob(
                    content_version.kb_id,
                    revision.storage_ref,
                    expected_content_hash=item.content_hash,
                )
                if hashlib.sha256(payload).hexdigest() != item.content_hash:
                    raise CandidateIndexBuildError("REVISION_BLOB_HASH_DRIFT")
                suffix = candidate_source_suffix(item.display_name)
                path = temporary_root / f"source-{ordinal}{suffix}"
                path.write_bytes(payload)
                job = IngestionJob(
                    job_id=f"candidate-{hashlib.sha256(f'{document_index_version_id}:{item.revision_id}'.encode()).hexdigest()}",
                    kb_id=content_version.kb_id,
                    file_id=item.document_id,
                    file_name=item.display_name,
                    content_type=revision.media_type,
                    content_hash=item.content_hash,
                    enabled=True,
                    created_at=created_at,
                    updated_at=created_at,
                )
                task = KnowledgeBaseDocumentModelTaskV1(
                    kb_id=content_version.kb_id,
                    content_version_id=content_version.content_version_id,
                    content_manifest_hash=content_version.manifest_hash,
                    document_id=item.document_id,
                    revision_id=item.revision_id,
                    source=KnowledgeBaseDocumentSourceBindingV1(
                        kind="document",
                        source_id=item.document_id,
                        version=item.revision_id,
                        content_hash=item.content_hash,
                    ),
                    authorization=authorization,
                    expected_state=expected_state,
                )
                scope = (
                    nullcontext()
                    if self._document_model_scope_factory is None
                    else self._document_model_scope_factory(task)
                )
                with scope:
                    result = self._ingestion.ingest(
                        job,
                        str(path),
                        collection=collection,
                        publish_facts=False,
                        artifact_binding=IngestionArtifactBindingV1(
                            kb_id=content_version.kb_id,
                            document_id=item.document_id,
                            revision_id=item.revision_id,
                            revision_number=item.revision_number,
                            revision_content_hash=item.content_hash,
                            content_version_id=content_version.content_version_id,
                            content_manifest_hash=content_version.manifest_hash,
                        ),
                    )
                result_job = getattr(result, "job", job)
                if getattr(result_job, "status", None) == IngestionStatus.needs_ocr:
                    raise CandidateIndexBuildError(
                        "DOCUMENT_INDEX_OCR_INCOMPLETE",
                        ocr_pages=getattr(result, "ocr_pages", ()),
                        document_name=item.display_name,
                        document_id=item.document_id,
                    )
                if getattr(result, "text_decode_failed", False):
                    raise CandidateIndexBuildError("DOCUMENT_INDEX_TEXT_DECODE_FAILED")
                if review := getattr(result, "xlsx_boundary_review", None):
                    raise CandidateIndexBuildError(
                        "DOCUMENT_INDEX_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED",
                        xlsx_boundary_review=review,
                    )
                if getattr(result_job, "status", None) not in {
                    IngestionStatus.pending_activation,
                    IngestionStatus.ready,
                }:
                    raise CandidateIndexBuildError(
                        "DOCUMENT_INDEX_INGESTION_FAILED",
                        document_name=item.display_name,
                        document_id=item.document_id,
                    )
                if int(getattr(result, "chunk_count", 0)) <= 0:
                    raise CandidateIndexBuildError("DOCUMENT_INDEX_EMPTY_DOCUMENT")
                error = str(getattr(result, "error", "") or "")
                if error:
                    raise CandidateIndexBuildError("DOCUMENT_INDEX_INGESTION_FAILED")
                facts.extend(
                    fact.model_copy(deep=True) for fact in getattr(result, "unpublished_facts", [])
                )
        return facts

    def _smoke_documents(
        self,
        collection: str,
        expected_ids: set[str],
        *,
        kb_id: str,
        content_version: KnowledgeBaseContentVersion,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> tuple[str, ...]:
        manifest = {item.document_id: item for item in content_version.manifest if item.enabled}
        passed: list[str] = []
        for document_id in sorted(expected_ids):
            records = self._vector_store.list_by_file(collection, document_id, kb_id=kb_id)
            if not records:
                raise CandidateIndexBuildError("DOCUMENT_INDEX_MISSING_DOCUMENT")
            query = _sample_text(records[0].text)
            item = manifest[document_id]
            task = KnowledgeBaseDocumentModelTaskV1(
                kb_id=content_version.kb_id,
                content_version_id=content_version.content_version_id,
                content_manifest_hash=content_version.manifest_hash,
                document_id=item.document_id,
                revision_id=item.revision_id,
                source=KnowledgeBaseDocumentSourceBindingV1(
                    kind="document",
                    source_id=item.document_id,
                    version=item.revision_id,
                    content_hash=item.content_hash,
                ),
                authorization=authorization,
                expected_state=expected_state,
            )
            scope = (
                nullcontext()
                if self._document_model_scope_factory is None
                else self._document_model_scope_factory(task)
            )
            with scope:
                hits = self._vector_store.query(
                    collection,
                    query,
                    top_k=5,
                    where={"document_id": document_id, "enabled": True},
                )
            if not hits or any(
                hit.record.metadata.get("document_id") != document_id for hit in hits
            ):
                raise CandidateIndexBuildError("DOCUMENT_INDEX_SMOKE_FAILED")
            passed.append(document_id)
        return tuple(passed)

    def _persist_failed(
        self,
        *,
        content_version: KnowledgeBaseContentVersion,
        document_index_version_id: str,
        table_fact_index_version_id: str,
        created_at: datetime,
        retain_until: datetime,
        failure_code: str,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> None:
        existing_document = self._versions.get_document_index_version(
            content_version.kb_id,
            document_index_version_id,
        )
        existing_table = self._versions.get_table_fact_index_version(
            content_version.kb_id,
            table_fact_index_version_id,
        )
        if existing_document is not None or existing_table is not None:
            return
        failed = KnowledgeBaseCandidateIndexPairCandidate(
            document_index_version_id=document_index_version_id,
            table_fact_index_version_id=table_fact_index_version_id,
            kb_id=content_version.kb_id,
            content_version_id=content_version.content_version_id,
            status="failed",
            content_manifest_hash=content_version.manifest_hash,
            embedding_fingerprint=self._embedding_fingerprint,
            chunk_count=0,
            fact_count=0,
            created_at=created_at,
            retain_until=retain_until,
            failure_code=failure_code,
        )
        self._versions.add_candidate_index_candidate(
            content_version.kb_id,
            failed,
            authorization=authorization,
            expected_state=expected_state,
        )


class FrozenEmbeddingSnapshotRuntime(Protocol):
    binding: ModelAccessEmbeddingSnapshotBindingV1


class FrozenEmbeddingSnapshotResolver(Protocol):
    def resolve(
        self,
        snapshot_id: str,
        network_mode: str,
    ) -> FrozenEmbeddingSnapshotRuntime: ...


class FrozenSnapshotCandidateIndexBuilderFactory:
    """Create one candidate builder pinned to one immutable model release."""

    def __init__(
        self,
        *,
        version_store: Any,
        blob_store: Any,
        ingestion_service: Any,
        vector_store: Any,
        artifact_store: FileSystemKnowledgeBaseCandidateIndexArtifactStore,
        id_factory: Callable[[str], str],
        snapshot_resolver: FrozenEmbeddingSnapshotResolver,
        document_model_scope_factory_for_snapshot: Callable[
            [ModelAccessEmbeddingSnapshotBindingV1, FrozenEmbeddingSnapshotRuntime],
            KnowledgeBaseDocumentModelScopeFactory,
        ],
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._kwargs = {
            "version_store": version_store,
            "blob_store": blob_store,
            "ingestion_service": ingestion_service,
            "vector_store": vector_store,
            "artifact_store": artifact_store,
            "id_factory": id_factory,
            "clock": clock,
        }
        self._snapshots = snapshot_resolver
        self._scope_factory = document_model_scope_factory_for_snapshot

    def create(
        self,
        *,
        model_access_snapshot_id: str,
        network_mode: Literal["intranet", "connected"],
    ) -> KnowledgeBaseCandidateIndexBuilder:
        snapshot = self._snapshots.resolve(model_access_snapshot_id, network_mode)
        binding = snapshot.binding
        scope_factory = self._scope_factory(binding, snapshot)
        if not callable(scope_factory):
            raise CandidateIndexBuildError("CANDIDATE_EMBEDDING_SCOPE_UNAVAILABLE")

        def current_fingerprint(
            expected: ModelAccessEmbeddingSnapshotBindingV1,
        ) -> str:
            current = self._snapshots.resolve(
                expected.model_access_snapshot_id,
                expected.network_mode,
            ).binding
            if (
                current.model_entry_id != expected.model_entry_id
                or current.model_revision != expected.model_revision
            ):
                raise CandidateIndexBuildError("CANDIDATE_EMBEDDING_SNAPSHOT_MISMATCH")
            return current.embedding_fingerprint

        return KnowledgeBaseCandidateIndexBuilder(
            **self._kwargs,
            embedding_fingerprint=binding.embedding_fingerprint,
            model_access_embedding_snapshot=binding,
            resolve_embedding_snapshot_fingerprint=current_fingerprint,
            document_model_scope_factory=scope_factory,
        )


def _document_artifact_inspection(
    *,
    kb_id: str,
    content_version_id: str,
    content_manifest_hash: str,
    vector_inspection: VectorCollectionArtifactInspection,
    expected_document_ids: set[str],
    smoke_document_ids: tuple[str, ...],
    validate_bindings: bool,
    expected_embedding_fingerprint: str | None = None,
    model_access_embedding_snapshot: ModelAccessEmbeddingSnapshotBindingV1 | None = None,
    manifest_by_document: dict[str, Any] | None = None,
) -> DocumentIndexArtifactInspectionV1:
    records = vector_inspection.records
    document_ids = {record.document_id for record in records if record.document_id}
    unknown = document_ids - expected_document_ids
    if unknown:
        raise CandidateIndexBuildError("DOCUMENT_INDEX_UNKNOWN_DOCUMENT")
    if len(records) != sum(record.embedded for record in records):
        raise CandidateIndexBuildError("DOCUMENT_INDEX_PARTIAL_EMBEDDING")
    if records and document_ids != expected_document_ids:
        raise CandidateIndexBuildError("DOCUMENT_INDEX_MISSING_DOCUMENT")
    if not records and expected_document_ids:
        raise CandidateIndexBuildError("DOCUMENT_INDEX_MISSING_DOCUMENT")
    record_fingerprints = {
        record.embedding_fingerprint
        for record in records
        if record.embedding_fingerprint is not None
    }
    if len(record_fingerprints) > 1:
        raise CandidateIndexBuildError("DOCUMENT_INDEX_EMBEDDING_FINGERPRINT_MISMATCH")
    artifact_embedding_fingerprint = next(iter(record_fingerprints), None)
    if model_access_embedding_snapshot is not None:
        if (
            any(record.embedding_fingerprint is None for record in records)
            or artifact_embedding_fingerprint
            != model_access_embedding_snapshot.embedding_fingerprint
            or expected_embedding_fingerprint
            != model_access_embedding_snapshot.embedding_fingerprint
        ):
            raise CandidateIndexBuildError("DOCUMENT_INDEX_EMBEDDING_FINGERPRINT_MISMATCH")
        artifact_embedding_fingerprint = model_access_embedding_snapshot.embedding_fingerprint
    elif (
        expected_embedding_fingerprint is not None
        and artifact_embedding_fingerprint is not None
        and artifact_embedding_fingerprint != expected_embedding_fingerprint
    ):
        raise CandidateIndexBuildError("DOCUMENT_INDEX_EMBEDDING_FINGERPRINT_MISMATCH")
    if validate_bindings:
        manifest = manifest_by_document or {}
        for record in records:
            item = manifest.get(record.document_id)
            if (
                item is None
                or record.kb_id != kb_id
                or record.revision_id != item.revision_id
                or record.revision_number != item.revision_number
                or record.revision_content_hash != item.content_hash
                or record.content_version_id != content_version_id
                or record.content_manifest_hash != content_manifest_hash
                or record.enabled is not True
            ):
                raise CandidateIndexBuildError("DOCUMENT_INDEX_BINDING_MISMATCH")
    record_payloads = []
    for record in records:
        payload = record.model_dump(mode="json")
        if record.embedding_fingerprint is None:
            # Preserve hashes for descriptors written before per-row fingerprints existed.
            payload.pop("embedding_fingerprint", None)
        record_payloads.append(payload)
    artifact_payload: dict[str, Any] = {
        "schema_version": _CANDIDATE_DOCUMENT_ARTIFACT_SCHEMA,
        "kb_id": kb_id,
        "content_version_id": content_version_id,
        "content_manifest_hash": content_manifest_hash,
        "records": record_payloads,
    }
    if artifact_embedding_fingerprint is not None:
        artifact_payload["embedding_fingerprint"] = artifact_embedding_fingerprint
    if model_access_embedding_snapshot is not None:
        artifact_payload["model_access_embedding_snapshot"] = (
            model_access_embedding_snapshot.model_dump(mode="json")
        )
    artifact_hash = canonical_sha256(artifact_payload)
    return DocumentIndexArtifactInspectionV1(
        kb_id=kb_id,
        content_version_id=content_version_id,
        content_manifest_hash=content_manifest_hash,
        artifact_hash=artifact_hash,
        chunk_count=len(records),
        embedded_chunk_count=sum(record.embedded for record in records),
        embedding_fingerprint=artifact_embedding_fingerprint,
        model_access_embedding_snapshot=model_access_embedding_snapshot,
        chunk_ids=tuple(sorted(record.record_id for record in records)),
        document_ids=tuple(sorted(document_ids)),
        unknown_document_ids=tuple(sorted(unknown)),
        smoke_document_ids=tuple(sorted(smoke_document_ids)),
    )


def _table_fact_artifact_inspection(
    *,
    kb_id: str,
    content_version_id: str,
    content_manifest_hash: str,
    facts: list[TableFact],
    expected_document_ids: set[str],
) -> TableFactIndexArtifactInspectionV1:
    if len({fact.fact_id for fact in facts}) != len(facts):
        raise CandidateIndexBuildError("TABLE_FACT_INDEX_DUPLICATE_FACT")
    document_ids = {fact.file_id for fact in facts}
    unknown = document_ids - expected_document_ids
    if any(fact.kb_id != kb_id for fact in facts):
        unknown.update(fact.file_id for fact in facts if fact.kb_id != kb_id)
    if unknown:
        raise CandidateIndexBuildError("TABLE_FACT_INDEX_UNKNOWN_DOCUMENT")
    artifact_hash = canonical_sha256(
        {
            "schema_version": _CANDIDATE_TABLE_ARTIFACT_SCHEMA,
            "kb_id": kb_id,
            "content_version_id": content_version_id,
            "content_manifest_hash": content_manifest_hash,
            "facts": [
                fact.model_dump(mode="json")
                for fact in sorted(facts, key=lambda item: item.fact_id)
            ],
        }
    )
    return TableFactIndexArtifactInspectionV1(
        kb_id=kb_id,
        content_version_id=content_version_id,
        content_manifest_hash=content_manifest_hash,
        artifact_hash=artifact_hash,
        fact_count=len(facts),
        document_ids=tuple(sorted(document_ids)),
        unknown_document_ids=tuple(sorted(unknown)),
    )


def _candidate_collection_name(
    document_index_version_id: str,
    content_manifest_hash: str,
) -> str:
    binding = f"{document_index_version_id}:{content_manifest_hash}".encode("utf-8")
    return f"kb_release_{hashlib.sha256(binding).hexdigest()}"


def _require_aware_candidate_time(value: datetime, field_name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise CandidateIndexBuildError(f"CANDIDATE_INDEX_{field_name.upper()}_INVALID")


def _write_candidate_descriptor(path: Path, payload: dict[str, Any]) -> None:
    encoded = _canonical_json(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() == encoded:
            return
        raise CandidateIndexBuildError("CANDIDATE_INDEX_ARTIFACT_CONFLICT")
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=".candidate-",
        suffix=".tmp",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(file_descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != encoded:
                raise CandidateIndexBuildError("CANDIDATE_INDEX_ARTIFACT_CONFLICT")
        except OSError as exc:
            if path.exists():
                if path.read_bytes() != encoded:
                    raise CandidateIndexBuildError("CANDIDATE_INDEX_ARTIFACT_CONFLICT") from exc
            else:
                raise CandidateIndexBuildError("CANDIDATE_INDEX_ARTIFACT_PUBLISH_FAILED") from exc
    finally:
        temporary.unlink(missing_ok=True)


def _read_candidate_descriptor(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CandidateIndexBuildError("CANDIDATE_INDEX_ARTIFACT_UNREADABLE") from exc
    if not isinstance(payload, dict):
        raise CandidateIndexBuildError("CANDIDATE_INDEX_ARTIFACT_INVALID")
    return payload
