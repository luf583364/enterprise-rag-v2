"""P8: per-KB index versions.

Versioning laws:
- rebuild creates a new version and a new collection;
- exactly one active version per KB;
- KBs with no version rows fall back to the legacy shared collection.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator
from sqlalchemy import func, select

from app.domain.knowledge_base.documents import KnowledgeBaseId
from app.domain.observability.models import utc_now_iso
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import IndexVersionRow
from app.domain.model_access.embedding_snapshots import ModelAccessEmbeddingSnapshotBindingV1

LEGACY_COLLECTION = "kb_default"
LEGACY_INDEX_SCHEMA = "legacy-index-version.v0"


class KnowledgeBaseDocumentIndexVersion(ContractModel):
    """Safe release-facing projection of a document index build.

    Physical backend and collection references remain infrastructure-only.
    """

    schema_version: Literal["knowledge-base-document-index-version.v1"] = (
        "knowledge-base-document-index-version.v1"
    )
    document_index_version_id: ContractId
    kb_id: KnowledgeBaseId
    content_version_id: ContractId
    version: int = Field(ge=1)
    status: Literal["building", "ready", "failed"]
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    embedding_fingerprint: NonEmptyStr = Field(max_length=256)
    chunk_count: int = Field(ge=0)
    created_at: datetime
    ready_at: datetime | None = None
    retain_until: datetime
    failure_code: NonEmptyStr | None = Field(default=None, max_length=128)

    @field_validator("created_at", "ready_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            field_name = getattr(info, "field_name", "timestamp")
            raise ValueError(f"{field_name} must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _state_is_complete(self) -> "KnowledgeBaseDocumentIndexVersion":
        if self.status == "ready":
            if self.ready_at is None or self.artifact_hash is None:
                raise ValueError("ready document index requires ready_at and artifact_hash")
            if self.failure_code is not None:
                raise ValueError("ready document index cannot carry failure_code")
        elif self.status == "failed":
            if self.failure_code is None:
                raise ValueError("failed document index requires failure_code")
            if self.ready_at is not None:
                raise ValueError("failed document index cannot carry ready_at")
        elif self.ready_at is not None or self.failure_code is not None:
            raise ValueError("building document index cannot be ready or failed")
        baseline = self.ready_at or self.created_at
        if self.retain_until < baseline:
            raise ValueError("retain_until cannot precede the document index baseline")
        return self

    @property
    def contract_hash(self) -> str:
        return canonical_sha256(self)


class KnowledgeBaseTableFactIndexVersion(ContractModel):
    """Safe release-facing projection of a versioned table-fact artifact."""

    schema_version: Literal["knowledge-base-table-fact-index-version.v1"] = (
        "knowledge-base-table-fact-index-version.v1"
    )
    table_fact_index_version_id: ContractId
    kb_id: KnowledgeBaseId
    content_version_id: ContractId
    version: int = Field(ge=1)
    status: Literal["building", "ready", "failed"]
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    fact_count: int = Field(ge=0)
    created_at: datetime
    ready_at: datetime | None = None
    retain_until: datetime
    failure_code: NonEmptyStr | None = Field(default=None, max_length=128)

    @field_validator("created_at", "ready_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            field_name = getattr(info, "field_name", "timestamp")
            raise ValueError(f"{field_name} must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _state_is_complete(self) -> "KnowledgeBaseTableFactIndexVersion":
        if self.status == "ready":
            if self.ready_at is None or self.artifact_hash is None:
                raise ValueError("ready table-fact index requires ready_at and artifact_hash")
            if self.failure_code is not None:
                raise ValueError("ready table-fact index cannot carry failure_code")
        elif self.status == "failed":
            if self.failure_code is None:
                raise ValueError("failed table-fact index requires failure_code")
            if self.ready_at is not None:
                raise ValueError("failed table-fact index cannot carry ready_at")
        elif self.ready_at is not None or self.failure_code is not None:
            raise ValueError("building table-fact index cannot be ready or failed")
        baseline = self.ready_at or self.created_at
        if self.retain_until < baseline:
            raise ValueError("retain_until cannot precede the table-fact index baseline")
        return self

    @property
    def contract_hash(self) -> str:
        return canonical_sha256(self)


class DocumentIndexArtifactInspectionV1(ContractModel):
    """Safe, immutable facts needed to validate one candidate document artifact."""

    schema_version: Literal["document-index-artifact-inspection.v1"] = (
        "document-index-artifact-inspection.v1"
    )
    kb_id: KnowledgeBaseId
    content_version_id: ContractId
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    chunk_count: int = Field(ge=0)
    embedded_chunk_count: int = Field(ge=0)
    embedding_fingerprint: NonEmptyStr | None = Field(default=None, max_length=256)
    model_access_embedding_snapshot: ModelAccessEmbeddingSnapshotBindingV1 | None = None
    chunk_ids: tuple[ContractId, ...] = ()
    document_ids: tuple[ContractId, ...] = ()
    unknown_document_ids: tuple[ContractId, ...] = ()
    smoke_document_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _inspection_is_canonical(self) -> "DocumentIndexArtifactInspectionV1":
        if self.embedded_chunk_count > self.chunk_count:
            raise ValueError("embedded chunk count cannot exceed chunk count")
        if (
            self.model_access_embedding_snapshot is not None
            and self.model_access_embedding_snapshot.embedding_fingerprint
            != self.embedding_fingerprint
        ):
            raise ValueError("model-access snapshot must match the artifact embedding fingerprint")
        for field_name in (
            "chunk_ids",
            "document_ids",
            "unknown_document_ids",
            "smoke_document_ids",
        ):
            values = getattr(self, field_name)
            if values != tuple(sorted(set(values))):
                raise ValueError(f"{field_name} must be sorted and unique")
        if not set(self.smoke_document_ids).issubset(self.document_ids):
            raise ValueError("smoke document IDs must belong to the artifact")
        return self


class TableFactIndexArtifactInspectionV1(ContractModel):
    """Safe, immutable facts needed to validate one candidate table-fact artifact."""

    schema_version: Literal["table-fact-index-artifact-inspection.v1"] = (
        "table-fact-index-artifact-inspection.v1"
    )
    kb_id: KnowledgeBaseId
    content_version_id: ContractId
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    fact_count: int = Field(ge=0)
    document_ids: tuple[ContractId, ...] = ()
    unknown_document_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _inspection_is_canonical(self) -> "TableFactIndexArtifactInspectionV1":
        for field_name in ("document_ids", "unknown_document_ids"):
            values = getattr(self, field_name)
            if values != tuple(sorted(set(values))):
                raise ValueError(f"{field_name} must be sorted and unique")
        return self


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
                schema_version=LEGACY_INDEX_SCHEMA,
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
            _require_legacy_index_row(row)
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
            _require_legacy_index_row(row)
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
            _require_legacy_index_row(row)
            if row.status != "ready":
                raise ValueError(f"cannot activate {row.status} index")
            active_rows = session.scalars(
                select(IndexVersionRow).where(
                    IndexVersionRow.kb_id == row.kb_id,
                    IndexVersionRow.schema_version == LEGACY_INDEX_SCHEMA,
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
                .where(
                    IndexVersionRow.kb_id == kb_id,
                    IndexVersionRow.schema_version == LEGACY_INDEX_SCHEMA,
                )
                .order_by(IndexVersionRow.version.desc())
            ).all()
            return [_row_dict(row) for row in rows]

    def active_version(self, kb_id: str) -> dict[str, Any] | None:
        """Return the active version row, or None when this is a legacy KB."""
        with self._sessions() as session:
            row = session.scalars(
                select(IndexVersionRow)
                .where(
                    IndexVersionRow.kb_id == kb_id,
                    IndexVersionRow.schema_version == LEGACY_INDEX_SCHEMA,
                    IndexVersionRow.status == "active",
                )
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


def _require_legacy_index_row(row: IndexVersionRow) -> None:
    if row.schema_version != LEGACY_INDEX_SCHEMA:
        raise ValueError("release index schema cannot be mutated by the legacy index registry")
