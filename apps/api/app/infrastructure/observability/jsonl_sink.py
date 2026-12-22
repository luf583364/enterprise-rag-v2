"""Append-only JSONL observability sink."""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.domain.observability.span import SpanRecord


class JsonlSink:
    def __init__(self, log_dir: Path | str, *, durable: bool = False) -> None:
        self.durable = durable
        self.build_id: str | None = None
        self._log_dir = Path(log_dir)
        self._log_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._queries_path = self._log_dir / "queries.jsonl"
        self._audit_path = self._log_dir / "audit.jsonl"
        self._spans_path = self._log_dir / "spans.jsonl"

    def record_query(self, record: QueryLogRecord) -> None:
        self._append(self._queries_path, record.model_dump(mode="json"), durable=self.durable)

    def record_audit(self, record: AuditRecord) -> None:
        self._append(self._audit_path, record.model_dump(mode="json"), durable=True)

    def record_span(self, record: SpanRecord) -> None:
        payload = record.model_dump(mode="json", exclude={"build_id"})
        if self.build_id is not None:
            payload["build_id"] = self.build_id
        self._append(self._spans_path, payload, durable=self.durable)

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
        # The final append replaces the pending anchor in read projections only.
        records = list({record.request_id: record for record in records}.values())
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
        records = list({(record.trace_id, record.span_id): record for record in records}.values())
        if request_id is not None:
            records = [record for record in records if record.trace_id == request_id]
        records.sort(key=lambda record: record.start_ts)
        return records[-_normalize_limit(limit) :]

    def read_request_audit(self, request_id: str) -> list[AuditRecord]:
        # Filter before limiting: unrelated newer requests cannot hide retained audit facts.
        return [
            AuditRecord.model_validate(item)
            for item in self._read_tail(self._audit_path)
            if item.get("request_id") == request_id
        ]

    def read_request_spans(self, request_id: str) -> list[SpanRecord]:
        return [
            SpanRecord.model_validate(item)
            for item in self._read_tail(self._spans_path)
            if item.get("trace_id") == request_id
        ]

    def _append(self, path: Path, payload: dict[str, Any], *, durable: bool = False) -> None:
        encoded = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
            "utf-8"
        )
        with self._lock:
            with path.open("a+b") as handle:
                if handle.tell():
                    handle.seek(-1, os.SEEK_END)
                    if handle.read(1) != b"\n":
                        raise OSError("diagnostic log has an incomplete tail; repair required")
                handle.write(encoded)
                if durable:
                    handle.flush()
                    os.fsync(handle.fileno())

    def _read_tail(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        items: list[dict[str, Any]] = []
        with self._lock:
            content = path.read_bytes()
        if content and not content.endswith(b"\n"):
            # A torn append must not hide earlier records or become an acknowledged outcome.
            logging.getLogger(__name__).warning("Incomplete diagnostic tail in %s", path.name)
            content = content[: content.rfind(b"\n") + 1]
        for line in content.decode("utf-8").splitlines():
            if line.strip():
                items.append(json.loads(line))
        return items


def _normalize_limit(limit: int) -> int:
    return min(max(limit, 1), 1000)
