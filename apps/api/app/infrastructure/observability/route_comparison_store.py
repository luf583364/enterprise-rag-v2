"""Append-only JSONL store for safe QR-10 comparison records."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from app.domain.query_routing.comparison import RoutePlanComparisonRecord


class JsonlRouteComparisonStore:
    def __init__(self, log_dir: Path | str) -> None:
        directory = Path(log_dir)
        directory.mkdir(parents=True, exist_ok=True)
        self._path = directory / "route_comparisons.jsonl"
        self._lock = threading.Lock()

    def append(self, record: RoutePlanComparisonRecord) -> None:
        payload = record.model_dump(mode="json")
        with self._lock:
            with self._path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
                handle.write("\n")

    def read(self) -> list[RoutePlanComparisonRecord]:
        if not self._path.exists():
            return []
        return [
            RoutePlanComparisonRecord.model_validate_json(line)
            for line in self._path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
