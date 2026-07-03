"""P10-1: content-addressed dataset registry (skeleton — Codex implements).

Versioning is by content, not by intent: register() hashes the file bytes;
identical bytes → the same existing version_id comes back (idempotent), new
bytes → next version. The frozen behavior set is registered as
frozen-v2-behavior@v1 at first use so experiments can pin a dataset_version
instead of a bare path (P10-1 wires ExperimentRun.dataset_version through the
contract mirror checklist).

Annotation support (P10-2): a dataset case MAY carry
`relevant_ids: list[str]` — the chunk/fact ids a correct retrieval should
surface for that query. Cases with annotations get REAL Recall@5/10 / MRR /
nDCG computed; cases without keep the ratified 0.0 placeholder, and the run
reports `annotated_ratio` so nobody mistakes partial coverage for full
(iron law #11).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.infrastructure.persistence.db import SessionFactory


def count_annotated(cases: list[dict[str, Any]]) -> int:
    """Cases carrying a non-empty relevant_ids list."""
    return sum(1 for case in cases if case.get("relevant_ids"))


class DatasetRegistry:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def register(self, dataset_id: str, path: str | Path) -> str:
        """Content-address the file at `path`: same sha256 already registered
        under this dataset_id → return that version_id unchanged (idempotent);
        new content → insert DatasetVersionRow with version = max + 1 and
        return '{dataset_id}@v{n}'. Records size + annotated_count."""
        raise NotImplementedError("P10-1 Codex")

    def get(self, version_id: str) -> dict[str, Any] | None:
        """Row as dict, or None."""
        raise NotImplementedError("P10-1 Codex")

    def list(self, dataset_id: str | None = None) -> list[dict[str, Any]]:
        """Newest first, optionally filtered by dataset_id."""
        raise NotImplementedError("P10-1 Codex")

    def load_cases(self, version_id: str) -> list[dict[str, Any]]:
        """Parse the registered file's JSONL into case dicts. KeyError for an
        unknown version_id; a registered-but-missing file is a hard error
        (FileNotFoundError) — a dataset that can't be re-read is a broken
        reproducibility promise, not an empty result."""
        raise NotImplementedError("P10-1 Codex")
