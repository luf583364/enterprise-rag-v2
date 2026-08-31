"""Read-only knowledge-base runtime projection for the operations console.

The service intentionally distinguishes the active retrieval collection from
physically stored historical/staging rows.  A completed ingestion job is not
considered healthy when its chunks are absent from the active collection.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from app.domain.ingestion.models import IngestionStatus
from app.domain.knowledge_base.index_registry import staging_collection_name
from app.domain.observability.models import utc_now_iso
from app.schemas.console import (
    KnowledgeBaseCollectionStat,
    KnowledgeBaseRuntimeDocument,
    KnowledgeBaseRuntimeIndex,
    KnowledgeBaseRuntimeItem,
    KnowledgeBaseRuntimeKpis,
    KnowledgeBaseRuntimeSnapshot,
)

_WORKING = {
    IngestionStatus.uploaded.value,
    IngestionStatus.parsing.value,
    IngestionStatus.chunked.value,
    IngestionStatus.indexed.value,
}
_FAILED = {IngestionStatus.failed.value, IngestionStatus.needs_ocr.value}
_QUERYABLE_HEALTH = {"ready", "partial_ready", "stale"}
_ATTENTION_STATES = {"failed", "missing", "index_unavailable"}


class KnowledgeBaseRuntimeService:
    def __init__(
        self,
        *,
        kb_registry: Any,
        job_store: Any,
        vector_store: Any,
        index_registry: Any | None,
        default_collection: str,
        persistence_backend: str,
        embedding_model: str,
        embedding_fingerprint: str,
    ) -> None:
        self._kbs = kb_registry
        self._jobs = job_store
        self._vectors = vector_store
        self._indexes = index_registry
        self._default_collection = default_collection
        self._persistence_backend = persistence_backend
        self._embedding_model = embedding_model
        self._embedding_fingerprint = embedding_fingerprint

    def build(self) -> KnowledgeBaseRuntimeSnapshot:
        jobs = list(self._jobs.values())
        items = [self._build_kb(kb, jobs) for kb in self._kbs.list()]
        return KnowledgeBaseRuntimeSnapshot(
            generated_at=utc_now_iso(),
            persistence_backend=self._persistence_backend,
            embedding_model=self._embedding_model,
            embedding_fingerprint=self._embedding_fingerprint,
            kpis=KnowledgeBaseRuntimeKpis(
                total_knowledge_bases=len(items),
                healthy_knowledge_bases=sum(item.health in _QUERYABLE_HEALTH for item in items),
                indexing_knowledge_bases=sum(item.health == "indexing" for item in items),
                attention_documents=sum(item.attention_file_count for item in items),
            ),
            knowledge_bases=items,
        )

    def _build_kb(self, kb: Any, all_jobs: list[Any]) -> KnowledgeBaseRuntimeItem:
        kb_jobs = [job for job in all_jobs if job.kb_id == kb.kb_id]
        versions = self._index_versions(kb.kb_id)
        active_collection = self._active_collection(kb.kb_id)
        staging_collection = staging_collection_name(kb.kb_id)
        candidates = _candidate_collections(
            default_collection=self._default_collection,
            registry_collection=kb.collection_name,
            active_collection=active_collection,
            staging_collection=staging_collection,
            versions=versions,
        )
        documents = [
            self._build_document(
                job,
                candidates=candidates,
                active_collection=active_collection,
                staging_collection=staging_collection,
                versions=versions,
                registry_collection=kb.collection_name,
            )
            for job in kb_jobs
        ]
        documents.sort(key=lambda item: (item.updated_at, item.file_id), reverse=True)
        active_version = next(
            (version for version in versions if str(version.get("status")) == "active"),
            None,
        )
        health = _health(documents, active_version=active_version)
        latest_update = max((item.updated_at for item in documents), default=None)
        ready_count = sum(item.status == IngestionStatus.ready.value for item in documents)
        processing_count = sum(item.data_state == "processing" for item in documents)
        attention_count = sum(item.data_state in _ATTENTION_STATES for item in documents)
        active_chunks = sum(item.active_chunk_count for item in documents)
        stored_chunks = sum(item.stored_chunk_count for item in documents)
        unique_chunks = sum(item.unique_chunk_count for item in documents)
        return KnowledgeBaseRuntimeItem(
            kb_id=kb.kb_id,
            name=kb.name,
            owner_actor_id=getattr(kb, "owner_actor_id", None),
            owner_display_name=getattr(kb, "owner_display_name", None),
            registry_collection=kb.collection_name,
            active_collection=active_collection,
            staging_collection=staging_collection,
            health=health,
            health_note=_health_note(
                health,
                file_count=len(documents),
                active_chunks=active_chunks,
                attention_count=attention_count,
                processing_count=processing_count,
            ),
            file_count=len(documents),
            ready_file_count=ready_count,
            processing_file_count=processing_count,
            attention_file_count=attention_count,
            active_chunk_count=active_chunks,
            stored_chunk_count=stored_chunks,
            unique_chunk_count=unique_chunks,
            created_at=_iso(getattr(kb, "created_at", None)),
            updated_at=latest_update or _iso(getattr(kb, "updated_at", None)),
            documents=documents,
            indexes=[KnowledgeBaseRuntimeIndex.model_validate(version) for version in versions],
        )

    def _build_document(
        self,
        job: Any,
        *,
        candidates: list[str],
        active_collection: str,
        staging_collection: str,
        versions: list[dict[str, Any]],
        registry_collection: str,
    ) -> KnowledgeBaseRuntimeDocument:
        records_by_collection: dict[str, list[Any]] = {}
        collection_error: str | None = None
        for collection in candidates:
            try:
                records = list(
                    self._vectors.list_by_file(collection, job.file_id, kb_id=job.kb_id)
                )
            except Exception as exc:  # vector availability is health data, not a page crash.
                records = []
                collection_error = str(exc) or exc.__class__.__name__
            if records:
                records_by_collection[collection] = records

        stats = [
            KnowledgeBaseCollectionStat(
                collection=collection,
                chunk_count=len(records),
                roles=_collection_roles(
                    collection,
                    active_collection=active_collection,
                    staging_collection=staging_collection,
                    registry_collection=registry_collection,
                    versions=versions,
                    default_collection=self._default_collection,
                ),
            )
            for collection, records in records_by_collection.items()
        ]
        active_count = len(records_by_collection.get(active_collection, []))
        stored_count = sum(len(records) for records in records_by_collection.values())
        unique_count = len(
            {
                getattr(record, "id", "")
                for records in records_by_collection.values()
                for record in records
            }
        )
        status = _status_value(job)
        data_state = _document_state(
            status=status,
            active_count=active_count,
            stored_count=stored_count,
            collection_count=len(records_by_collection),
            collection_error=collection_error,
        )
        return KnowledgeBaseRuntimeDocument(
            job_id=job.job_id,
            file_id=job.file_id,
            filename=job.file_name,
            content_type=job.content_type,
            content_hash=getattr(job, "content_hash", None),
            status=status,
            stage=job.stage,
            progress=job.progress,
            enabled=job.enabled,
            error=job.error,
            created_at=_iso(job.created_at) or "",
            updated_at=_iso(job.updated_at) or "",
            active_chunk_count=active_count,
            stored_chunk_count=stored_count,
            unique_chunk_count=unique_count,
            collection_stats=stats,
            data_state=data_state,
            retrievable=(
                job.enabled and status == IngestionStatus.ready.value and active_count > 0
            ),
        )

    def _active_collection(self, kb_id: str) -> str:
        if self._indexes is None:
            return self._default_collection
        return str(self._indexes.active_collection(kb_id))

    def _index_versions(self, kb_id: str) -> list[dict[str, Any]]:
        if self._indexes is None:
            return []
        return list(self._indexes.list(kb_id))


def _candidate_collections(
    *,
    default_collection: str,
    registry_collection: str,
    active_collection: str,
    staging_collection: str,
    versions: Iterable[dict[str, Any]],
) -> list[str]:
    return list(
        dict.fromkeys(
            [
                active_collection,
                staging_collection,
                registry_collection,
                default_collection,
                *[str(version["collection"]) for version in versions],
            ]
        )
    )


def _collection_roles(
    collection: str,
    *,
    active_collection: str,
    staging_collection: str,
    registry_collection: str,
    versions: list[dict[str, Any]],
    default_collection: str,
) -> list[str]:
    roles: list[str] = []
    if collection == active_collection:
        roles.append("active")
    if collection == staging_collection:
        roles.append("staging")
    if collection == registry_collection:
        roles.append("registry")
    if collection == default_collection:
        roles.append("legacy")
    if any(collection == str(version["collection"]) for version in versions):
        roles.append("version")
    return roles


def _document_state(
    *,
    status: str,
    active_count: int,
    stored_count: int,
    collection_count: int,
    collection_error: str | None = None,
) -> str:
    if collection_error:
        return "index_unavailable"
    if status in _FAILED:
        return "failed"
    if status in _WORKING:
        return "processing"
    if stored_count == 0:
        return "missing"
    if active_count == 0:
        return "staged_only"
    if collection_count > 1:
        return "multi_collection"
    return "active"


def _health(
    documents: list[KnowledgeBaseRuntimeDocument],
    *,
    active_version: dict[str, Any] | None = None,
) -> str:
    if not documents:
        return "empty"
    if any(item.data_state == "index_unavailable" for item in documents):
        return "index_unavailable"

    active_chunks = sum(item.active_chunk_count for item in documents)
    stored_chunks = sum(item.stored_chunk_count for item in documents)
    has_processing = any(item.data_state == "processing" for item in documents)
    has_failed = any(item.data_state == "failed" for item in documents)
    has_attention = any(item.data_state in _ATTENTION_STATES for item in documents)
    has_staged_only = any(item.data_state == "staged_only" for item in documents)

    if active_chunks > 0:
        if has_processing or has_failed or has_attention or has_staged_only:
            return "partial_ready"
        if _active_index_is_stale(documents, active_version):
            return "stale"
        return "ready"
    if stored_chunks > 0:
        return "staging_only"
    if has_failed or has_attention:
        return "needs_attention"
    if has_processing:
        return "indexing"
    return "no_vectors"


def _health_note(
    health: str,
    *,
    file_count: int,
    active_chunks: int,
    attention_count: int,
    processing_count: int,
) -> str:
    if health == "ready":
        return f"{file_count} 个文件 · 活动 Chunk {active_chunks}"
    if health == "partial_ready":
        return f"{file_count} 个文件 · 部分可检索 · 活动 Chunk {active_chunks}"
    if health == "needs_attention":
        return f"{attention_count} 个文档需处理 · 活动 Chunk {active_chunks}"
    if health == "indexing":
        return f"{processing_count} 个文档处理中 · 活动 Chunk {active_chunks}"
    if health == "staging_only":
        return f"{file_count} 个文件 · 索引待激活 · 活动 Chunk {active_chunks}"
    if health == "no_vectors":
        return f"{file_count} 个文件 · 暂无可用向量"
    if health == "index_unavailable":
        return f"{file_count} 个文件 · 索引服务不可用"
    if health == "stale":
        return f"{file_count} 个文件 · 索引待更新 · 活动 Chunk {active_chunks}"
    if health == "empty":
        return f"{file_count} 个文件 · 空知识库"
    return f"{file_count} 个文件 · 活动 Chunk {active_chunks}"


def _active_index_is_stale(
    documents: list[KnowledgeBaseRuntimeDocument],
    active_version: dict[str, Any] | None,
) -> bool:
    if active_version is None:
        return False
    activated_at = _parse_datetime(active_version.get("activated_at"))
    if activated_at is None:
        return False
    document_updates = [
        parsed for item in documents if (parsed := _parse_datetime(item.updated_at)) is not None
    ]
    latest_document_update = max(document_updates, default=None)
    if latest_document_update is None:
        return False
    return latest_document_update > activated_at


def _status_value(job: Any) -> str:
    status = getattr(job, "status", "")
    return str(getattr(status, "value", status))


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _parse_datetime(value: Any) -> datetime | None:
    text = _iso(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
