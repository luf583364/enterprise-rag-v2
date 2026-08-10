"""P8: per-KB index versions.

Versioning laws:
- rebuild creates a new version and a new collection;
- exactly one active version per KB;
- KBs with no version rows fall back to the legacy shared collection.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from app.domain.observability.models import utc_now_iso
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import IndexVersionRow

LEGACY_COLLECTION = "kb_default"


class EmbeddingFingerprintMismatch(RuntimeError):
    pass


def collection_name(kb_id: str, version: int) -> str:
    """Naming law: kb_{kb_id}_v{n}."""
    return f"kb_{kb_id}_v{version}"


def staging_collection_name(kb_id: str) -> str:
    return f"kb_{kb_id}_staging"


class IndexVersionRegistry:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def create_version(self, kb_id: str, *, embedding_fingerprint: str = "") -> dict[str, Any]:
        """Create the next building version for a KB and return it as a dict."""
        with self._sessions() as session:
            latest = session.scalar(
                select(func.max(IndexVersionRow.version)).where(IndexVersionRow.kb_id == kb_id)
            )
            version = int(latest or 0) + 1
            row = IndexVersionRow(
                index_id=f"{kb_id}-v{version}",
                kb_id=kb_id,
                version=version,
                collection=collection_name(kb_id, version),
                status="building",
                embedding_fingerprint=embedding_fingerprint,
                chunk_count=0,
                validation_json=None,
                created_at=utc_now_iso(),
                activated_at=None,
            )
            session.add(row)
            session.commit()
            return _row_dict(row)

    def mark_ready(
        self, index_id: str, *, chunk_count: int, validation: dict[str, Any] | None = None
    ) -> None:
        """Move a building version to ready and persist its validation report."""
        with self._sessions() as session:
            row = session.get(IndexVersionRow, index_id)
            if row is None:
                raise KeyError(index_id)
            if row.status != "building":
                raise ValueError(f"cannot mark {row.status} index ready")
            row.status = "ready"
            row.chunk_count = int(chunk_count)
            row.validation_json = validation
            session.commit()

    def mark_failed(self, index_id: str, *, error: str) -> None:
        """Record a failed immutable build without making it query-visible."""
        with self._sessions() as session:
            row = session.get(IndexVersionRow, index_id)
            if row is None:
                raise KeyError(index_id)
            if row.status != "building":
                raise ValueError(f"cannot mark {row.status} index failed")
            row.status = "failed"
            row.validation_json = {"error": error}
            session.commit()

    def activate(self, index_id: str) -> None:
        """Activate a ready version and retire any prior active version for the KB."""
        with self._sessions() as session:
            row = session.get(IndexVersionRow, index_id)
            if row is None:
                raise KeyError(index_id)
            if row.status != "ready":
                raise ValueError(f"cannot activate {row.status} index")
            active_rows = session.scalars(
                select(IndexVersionRow).where(
                    IndexVersionRow.kb_id == row.kb_id,
                    IndexVersionRow.status == "active",
                )
            ).all()
            for active in active_rows:
                active.status = "retired"
            row.status = "active"
            row.activated_at = utc_now_iso()
            session.commit()

    def active_collection(self, kb_id: str) -> str:
        """Return active collection for the KB, or kb_default for legacy KBs."""
        active = self.active_version(kb_id)
        return str(active["collection"]) if active is not None else LEGACY_COLLECTION

    def ingestion_collection(self, kb_id: str) -> str:
        """Choose a query-visible target until versioned publishing is enabled.

        Legacy KBs have no activatable index row, so writing them to staging
        would make a ``ready`` upload permanently invisible to retrieval. Once
        a KB owns an active immutable version, direct uploads remain isolated
        in staging until the governed rebuild/activation workflow publishes it.
        """

        if self.active_version(kb_id) is None:
            return LEGACY_COLLECTION
        return staging_collection_name(kb_id)

    def assert_embedding_compatible(self, kb_id: str, current_fingerprint: str) -> None:
        """Reject querying a version produced by another embedding space.

        Legacy versions with an empty fingerprint stay readable. Every newly
        rebuilt version is fingerprinted by the controlled rebuild command.
        """

        self.resolve_active_version(kb_id, current_fingerprint=current_fingerprint)

    def resolve_active_version(
        self,
        kb_id: str,
        *,
        current_fingerprint: str,
    ) -> dict[str, Any] | None:
        """Resolve and validate the exact active version for one query."""

        active = self.active_version(kb_id)
        if active is None:
            return None
        expected = str(active.get("embedding_fingerprint") or "")
        if expected and expected != current_fingerprint:
            raise EmbeddingFingerprintMismatch(
                "活动索引的 embedding fingerprint 与当前提供方不一致；"
                "请使用当前 embedding 配置重建并激活索引。"
            )
        return active

    def list(self, kb_id: str) -> list[dict[str, Any]]:
        """All versions for a KB, newest first."""
        with self._sessions() as session:
            rows = session.scalars(
                select(IndexVersionRow)
                .where(IndexVersionRow.kb_id == kb_id)
                .order_by(IndexVersionRow.version.desc())
            ).all()
            return [_row_dict(row) for row in rows]

    def active_version(self, kb_id: str) -> dict[str, Any] | None:
        """Return the active version row, or None when this is a legacy KB."""
        with self._sessions() as session:
            row = session.scalars(
                select(IndexVersionRow)
                .where(IndexVersionRow.kb_id == kb_id, IndexVersionRow.status == "active")
                .order_by(IndexVersionRow.version.desc())
                .limit(1)
            ).first()
            return _row_dict(row) if row is not None else None


def _row_dict(row: IndexVersionRow) -> dict[str, Any]:
    return {
        "index_id": row.index_id,
        "kb_id": row.kb_id,
        "version": row.version,
        "collection": row.collection,
        "status": row.status,
        "embedding_fingerprint": row.embedding_fingerprint,
        "chunk_count": row.chunk_count,
        "validation_json": row.validation_json,
        "created_at": row.created_at,
        "activated_at": row.activated_at,
    }
