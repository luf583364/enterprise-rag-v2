"""SQLite-backed bad-case store (P0-4 skeleton).

Contract owner: Claude (docs/decisions/p0_p4_alignment_plan.md §P0-4).
Implementation: Codex — replace NotImplementedError bodies, keep signatures.

Drop-in for domain.observability.badcase.BadCaseStore (same 3 public methods).
The isolation gate stays in the domain: promote() MUST call
domain.observability.badcase.assert_isolated(query, frozen_eval_texts) and let
IsolationBlocked propagate — persistence must not weaken iron law #6 (frozen
eval isolation, Jaccard >= 0.8 blocks).
"""

from __future__ import annotations

from app.domain.observability.badcase import BadCaseRecord
from app.infrastructure.persistence.db import SessionFactory


class SqliteBadCaseStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def capture_pending(
        self, *, query: str, label: str = "", metadata: dict | None = None
    ) -> BadCaseRecord:
        """Insert a pending BadCaseRow (uuid case_id, created_at now, status
        pending). Return the pydantic record — same shape as the in-memory
        store so /api/observability/badcases needs no changes."""
        raise NotImplementedError("P0-4: Codex implements")

    def list(self, *, status: str | None = None) -> list[BadCaseRecord]:
        """Newest first; optional status filter (pending|promoted)."""
        raise NotImplementedError("P0-4: Codex implements")

    def promote(self, case_id: str, *, frozen_eval_texts: list[str]) -> BadCaseRecord:
        """assert_isolated first (IsolationBlocked propagates untouched), then
        flip status→promoted + set promoted_at. KeyError when case_id absent
        (matches in-memory store, which the route maps to 404)."""
        raise NotImplementedError("P0-4: Codex implements")
