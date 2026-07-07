"""In-memory jobs store (P1-1). Dict-compatible (same as the raw `dict` it
replaces — `container.jobs[id] = job`, `.get`, `.values`, `.pop`, `len()`,
`in` all still work via the `dict` base) plus the `append_log`/`read_logs`
pair the async upload pipeline needs, matching
`infrastructure.persistence.sqlite_registry.SqliteIngestionJobStore` so
`api/documents.py` never has to branch on persistence backend."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.domain.ingestion.models import IngestionJob, IngestionStatus


class InMemoryIngestionJobStore(dict[str, IngestionJob]):
    def __init__(self) -> None:
        super().__init__()
        self._logs: dict[str, list[dict[str, str]]] = {}

    def append_log(self, job_id: str, stage: str, message: str) -> None:
        self._logs.setdefault(job_id, []).append(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "stage": stage,
                "message": message,
            }
        )

    def read_logs(self, job_id: str, *, limit: int = 200) -> list[dict[str, str]]:
        return list(self._logs.get(job_id, []))[:limit]

    def find_by_content_hash(self, kb_id: str, content_hash: str) -> IngestionJob | None:
        for job in self.values():
            if (
                job.kb_id == kb_id
                and job.content_hash == content_hash
                and job.status != IngestionStatus.failed
            ):
                return job
        return None

    def pop(self, job_id: str, default: Any = None) -> IngestionJob | Any:
        self._logs.pop(job_id, None)
        return super().pop(job_id, default)
