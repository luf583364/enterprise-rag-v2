"""P7-2 evidence store (skeleton — Codex implements, signatures frozen).

Persists what the model actually saw per request (EvidenceRow). Fire-and-
forget from the chat path (iron law #9: evidence is NOT outbox class) — a
failed save never breaks a chat response. Items are CitationItem-shaped
dicts (the whitelist the SSE contract already enforces: preview text, page,
score — never raw paths or full chunk bodies).
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.infrastructure.persistence.db import SessionFactory


def content_hash(preview_texts: list[str]) -> str:
    """sha256 over the ordered evidence preview texts — order matters (rank
    changes are evidence changes)."""
    joined = "\x1e".join(preview_texts)
    return "sha256:" + hashlib.sha256(joined.encode("utf-8")).hexdigest()


def result_hash(answer_text: str) -> str:
    return "sha256:" + hashlib.sha256(answer_text.encode("utf-8")).hexdigest()


class SqliteEvidenceStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def save(
        self,
        *,
        request_id: str,
        release_id: str | None,
        kb_id: str | None,
        standalone_query: str,
        items: list[dict[str, Any]],
        answer_text: str,
    ) -> None:
        """Upsert by request_id (a request has exactly one final pack).
        Computes content_hash from items' preview_text in order and
        result_hash from answer_text using the module helpers above."""
        raise NotImplementedError("P7-2 Codex")

    def get(self, request_id: str) -> dict[str, Any] | None:
        """{request_id, release_id, kb_id, standalone_query, content_hash,
        result_hash, items, created_at} or None."""
        raise NotImplementedError("P7-2 Codex")
