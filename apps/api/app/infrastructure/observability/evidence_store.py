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

from app.domain.observability.models import sanitize_answer_preview, utc_now_iso
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import EvidenceRow

_CITATION_KEYS = {
    "citation_id",
    "source_type",
    "file_id",
    "file_name",
    "page",
    "table_id",
    "score",
    "source_span",
    "preview_text",
}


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
        safe_items = [_safe_citation_item(item) for item in items]
        previews = [str(item.get("preview_text") or "") for item in safe_items]
        with self._sessions() as session:
            existing = session.get(EvidenceRow, request_id)
            row = existing or EvidenceRow(request_id=request_id)
            row.release_id = release_id
            row.kb_id = kb_id
            row.standalone_query = sanitize_answer_preview(standalone_query, max_chars=1000)
            row.content_hash = content_hash(previews)
            row.result_hash = result_hash(answer_text)
            row.items_json = safe_items
            row.created_at = utc_now_iso()
            session.add(row)
            session.commit()

    def get(self, request_id: str) -> dict[str, Any] | None:
        """{request_id, release_id, kb_id, standalone_query, content_hash,
        result_hash, items, created_at} or None."""
        with self._sessions() as session:
            row = session.get(EvidenceRow, request_id)
            if row is None:
                return None
            return {
                "request_id": row.request_id,
                "release_id": row.release_id,
                "kb_id": row.kb_id,
                "standalone_query": row.standalone_query,
                "content_hash": row.content_hash,
                "result_hash": row.result_hash,
                "items": list(row.items_json or []),
                "created_at": row.created_at,
            }


def _safe_citation_item(item: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key in _CITATION_KEYS:
        if key not in item:
            continue
        value = item[key]
        if isinstance(value, str):
            safe[key] = sanitize_answer_preview(value, max_chars=1000)
        else:
            safe[key] = value
    return safe
