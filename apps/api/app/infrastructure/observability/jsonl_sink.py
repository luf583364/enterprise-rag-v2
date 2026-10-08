"""Append-only JSONL observability sink."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.domain.observability.span import SpanRecord


class JsonlSink:
    def __init__(self, log_dir: Path | str) -> None:
        self._log_dir = Path(log_dir)
        self._log_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._queries_path = self._log_dir / "queries.jsonl"
        self._audit_path = self._log_dir / "audit.jsonl"
        self._spans_path = self._log_dir / "spans.jsonl"

    def record_query(self, record: QueryLogRecord) -> None:
        self._append(self._queries_path, record.model_dump(mode="json"))

    def record_audit(self, record: AuditRecord) -> None:
        self._append(self._audit_path, record.model_dump(mode="json"), durable=True)

    def record_span(self, record: SpanRecord) -> None:
        self._append(self._spans_path, record.model_dump(mode="json"))

    def read_queries(
        self,
        *,
        limit: int = 100,
        since: str | None = None,
        actor_id: str | None = None,
    ) -> list[QueryLogRecord]:
        records = [
            QueryLogRecord.model_validate(item) for item in self._read_tail(self._queries_path)
        ]
        if since:
            records = [record for record in records if record.ts >= since]
        if actor_id is not None:
            records = [record for record in records if record.actor_id == actor_id]
        records.sort(key=lambda record: record.ts)
        return records[-_normalize_limit(limit) :]

    def read_query(self, *, request_id: str) -> QueryLogRecord | None:
        for item in reversed(self._read_tail(self._queries_path)):
            if item.get("request_id") == request_id:
                return QueryLogRecord.model_validate(item)
        return None

    def read_query_actors(self) -> list[dict[str, str | None]]:
        actors: dict[str, dict[str, str | None]] = {}
        for item in sorted(
            self._read_tail(self._queries_path), key=lambda item: item.get("ts", "")
        ):
            if item.get("actor_id"):
                actors[item["actor_id"]] = {
                    key: item.get(key)
                    for key in (
                        "actor_id",
                        "actor_username",
                        "actor_display_name",
                        "actor_department",
                    )
                }
        return sorted(
            actors.values(), key=lambda actor: actor["actor_username"] or actor["actor_id"] or ""
        )

    def read_audit(self, *, limit: int = 100) -> list[AuditRecord]:
        records = [AuditRecord.model_validate(item) for item in self._read_tail(self._audit_path)]
        return records[-_normalize_limit(limit) :]

    def read_spans(self, request_id: str | None = None, *, limit: int = 1000) -> list[SpanRecord]:
        records = [SpanRecord.model_validate(item) for item in self._read_tail(self._spans_path)]
        if request_id is not None:
            records = [record for record in records if record.trace_id == request_id]
        records.sort(key=lambda record: record.start_ts)
        return records[-_normalize_limit(limit) :]

    def _append(self, path: Path, payload: dict[str, Any], *, durable: bool = False) -> None:
        with self._lock:
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
                handle.write("\n")
                if durable:
                    handle.flush()
                    os.fsync(handle.fileno())

    def _read_tail(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        items: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                items.append(json.loads(line))
        return items


def _normalize_limit(limit: int) -> int:
    return min(max(limit, 1), 1000)
