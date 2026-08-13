"""P8-2 index rebuild orchestration.

Rebuilds a KB's enabled raw files into a new immutable collection and leaves
activation as an explicit follow-up step.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.application.ingestion_service import IngestionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.table_facts.models import TableFact

_FACT_ARTIFACT_SCHEMA_VERSION = "table-facts-artifact.v1"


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
                    reason = str(getattr(result, "error", "") or "").strip()
                    if reason:
                        raise ValueError(reason)
                    raise ValueError(f"rebuild produced no chunks for file {existing.file_id}")
                pending_facts.extend(getattr(result, "unpublished_facts", []))
                self._jobs[job.job_id] = job
                per_file[existing.file_id] = result.chunk_count
                total_chunks += result.chunk_count
                records = self._vector_store.list_by_file(new_collection, existing.file_id)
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
            if not sample_query_hits or any(
                item["new_hits"] <= 0 for item in sample_query_hits
            ):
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
            job.file_id: job
            for job in self._jobs.values()
            if job.kb_id == kb_id and job.enabled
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
