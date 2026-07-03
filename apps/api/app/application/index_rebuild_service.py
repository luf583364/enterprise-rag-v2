"""P8-2 index rebuild orchestration.

Rebuilds a KB's enabled raw files into a new immutable collection and leaves
activation as an explicit follow-up step.
"""

from __future__ import annotations

from typing import Any

from app.application.ingestion_service import IngestionService
from app.domain.ingestion.models import IngestionJob


class IndexRebuildService:
    def __init__(
        self,
        *,
        registry: Any,
        ingestion_service: IngestionService,
        vector_store: Any,
        jobs: Any,
        file_store: Any,
    ) -> None:
        self._registry = registry
        self._ingestion = ingestion_service
        self._vector_store = vector_store
        self._jobs = jobs
        self._file_store = file_store

    def rebuild(self, kb_id: str, *, embedding_fingerprint: str = "") -> dict[str, Any]:
        old_collection = self._registry.active_collection(kb_id)
        version = self._registry.create_version(kb_id, embedding_fingerprint=embedding_fingerprint)
        new_collection = version["collection"]

        per_file: dict[str, int] = {}
        sample_queries: list[str] = []
        total_chunks = 0
        for existing in [job for job in self._jobs.values() if job.kb_id == kb_id and job.enabled]:
            path = self._file_store.path_for_file(existing.kb_id, existing.file_id)
            if path is None:
                continue
            job = IngestionJob(
                job_id=existing.job_id,
                kb_id=existing.kb_id,
                file_id=existing.file_id,
                file_name=existing.file_name,
                content_type=existing.content_type,
                enabled=existing.enabled,
            )

            def _log(current: IngestionJob) -> None:
                self._jobs[job.job_id] = current
                appender = getattr(self._jobs, "append_log", None)
                if appender is not None:
                    appender(job.job_id, current.status.value, f"rebuild {version['index_id']}")

            result = self._ingestion.ingest(
                job,
                str(path),
                collection=new_collection,
                on_stage=_log,
            )
            per_file[existing.file_id] = result.chunk_count
            total_chunks += result.chunk_count
            records = self._vector_store.list_by_file(new_collection, existing.file_id)
            sample_queries.extend(_sample_text(record.text) for record in records[:2])

        report = {
            "per_file_chunk_counts": per_file,
            "sample_query_hits": [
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
            ],
        }
        self._registry.mark_ready(version["index_id"], chunk_count=total_chunks, validation=report)
        return next(
            row for row in self._registry.list(kb_id) if row["index_id"] == version["index_id"]
        )


def _sample_text(text: str) -> str:
    compact = " ".join(str(text or "").split())
    return " ".join(compact.split()[:8])
