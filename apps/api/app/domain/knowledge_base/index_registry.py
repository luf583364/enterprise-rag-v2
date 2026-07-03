"""P8: per-KB index versions (skeleton — Codex implements, signatures frozen).

Background (P6 reconciliation §7c): `KnowledgeBase.collection_name` was never
consumed — ingestion and retrieval both hardcode the shared "kb_default"
collection and rely on metadata filters. P8-0 fixes the routing seam
(RetrievalPlanner gains a collection_resolver; write paths resolve through
this registry), P8-1 makes versions first-class.

Versioning laws:
- A rebuild is a NEW version with a NEW collection — an existing collection
  is never overwritten (that's what makes "why did recall change after the
  rebuild" answerable, and what makes rollback free).
- Exactly one `active` version per KB. `active_collection` falls back to
  LEGACY_COLLECTION for KBs with no version rows, so pre-P8 data keeps
  working with zero migration (read-time compatibility, no backfill script).
- Retired versions keep their rows AND their collections (rollback assets);
  physical cleanup is a deliberate later action, not part of activate.
"""

from __future__ import annotations

from typing import Any

from app.infrastructure.persistence.db import SessionFactory

LEGACY_COLLECTION = "kb_default"


def collection_name(kb_id: str, version: int) -> str:
    """Naming law: kb_{kb_id}_v{n}. Pinned by the P8 gate — exporters,
    manifests, and debugging all rely on this being predictable."""
    return f"kb_{kb_id}_v{version}"


class IndexVersionRegistry:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def create_version(self, kb_id: str, *, embedding_fingerprint: str = "") -> dict[str, Any]:
        """Next version number for this kb (max existing + 1, starting at 1),
        status='building', collection per collection_name(). Returns the row
        as a dict {index_id, kb_id, version, collection, status, ...}."""
        raise NotImplementedError("P8-1 Codex")

    def mark_ready(
        self, index_id: str, *, chunk_count: int, validation: dict[str, Any] | None = None
    ) -> None:
        """building → ready, persist chunk_count + validation report JSON.
        KeyError for unknown index_id; ValueError for illegal transition."""
        raise NotImplementedError("P8-1 Codex")

    def activate(self, index_id: str) -> None:
        """ready → active, atomically retiring the previously active version
        of the SAME kb (exactly-one-active invariant). Sets activated_at.
        KeyError unknown; ValueError when status isn't 'ready'."""
        raise NotImplementedError("P8-1 Codex")

    def active_collection(self, kb_id: str) -> str:
        """The active version's collection, or LEGACY_COLLECTION when this KB
        has no version rows (pre-P8 data). This is the resolver the read/write
        paths inject into RetrievalPlanner (P8-0)."""
        raise NotImplementedError("P8-0 Codex")

    def list(self, kb_id: str) -> list[dict[str, Any]]:
        """All versions for a KB, newest first."""
        raise NotImplementedError("P8-1 Codex")
