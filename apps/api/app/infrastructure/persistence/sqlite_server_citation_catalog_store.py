"""Private immutable persistence for reproducible server Citation lineage."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.domain.agent_run.delivery_ports import (
    SERVER_CITATION_CATALOG_SCHEMA_VERSION,
    ServerCitationCatalogEntryV1,
    ServerCitationCatalogV1,
)
from app.domain.agent_run.delivery_v1 import CitationCatalogV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import PrivateServerCitationCatalogRow

_PAYLOAD_KEYS = {
    "schema_version",
    "public_catalog",
    "lineages",
    "created_at",
    "retain_until",
}


class ServerCitationCatalogStoreConflict(ValueError):
    """A bundle identity already exists with different private content."""


class SqliteServerCitationCatalogStore:
    """Store private lineage without exposing raw payload-shaped read methods."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def put(self, catalog: ServerCitationCatalogV1) -> None:
        existing = self.get(catalog.catalog_id)
        if existing is not None:
            _require_exact(existing, catalog)
            return
        bundle = catalog.public_catalog.evidence_bundle_ref
        with self._sessions() as session:
            session.add(
                PrivateServerCitationCatalogRow(
                    catalog_id=catalog.catalog_id,
                    schema_version=catalog.schema_version,
                    evidence_bundle_id=bundle.artifact_id,
                    evidence_bundle_revision=bundle.revision,
                    evidence_bundle_hash=bundle.artifact_hash,
                    catalog_hash=catalog.catalog_hash,
                    created_at=catalog.created_at.isoformat(),
                    retain_until=catalog.retain_until.isoformat(),
                    payload_json=_private_payload(catalog),
                )
            )
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                raced = self.get(catalog.catalog_id)
                if raced is None:
                    raced = self.get_for_evidence_bundle(bundle)
                if raced is None:
                    raise
                _require_exact(raced, catalog)

    def get(self, catalog_id: str) -> ServerCitationCatalogV1 | None:
        with self._sessions() as session:
            row = session.get(PrivateServerCitationCatalogRow, catalog_id)
            return _restore(row) if row is not None else None

    def get_for_evidence_bundle(
        self,
        evidence_bundle_ref: ArtifactRef,
    ) -> ServerCitationCatalogV1 | None:
        with self._sessions() as session:
            row = session.scalar(
                select(PrivateServerCitationCatalogRow).where(
                    PrivateServerCitationCatalogRow.evidence_bundle_id
                    == evidence_bundle_ref.artifact_id,
                    PrivateServerCitationCatalogRow.evidence_bundle_revision
                    == evidence_bundle_ref.revision,
                    PrivateServerCitationCatalogRow.evidence_bundle_hash
                    == evidence_bundle_ref.artifact_hash,
                )
            )
            return _restore(row) if row is not None else None


def _private_payload(catalog: ServerCitationCatalogV1) -> dict[str, Any]:
    return {
        "schema_version": catalog.schema_version,
        "public_catalog": catalog.public_catalog.model_dump(mode="json"),
        "lineages": [
            {
                "evidence_id": entry.citation.evidence_id,
                "knowledge_base_lineage": (
                    entry.knowledge_base_lineage.model_dump(mode="json")
                    if entry.knowledge_base_lineage is not None
                    else None
                ),
            }
            for entry in catalog.entries
        ],
        "created_at": catalog.created_at.isoformat(),
        "retain_until": catalog.retain_until.isoformat(),
    }


def _restore(row: PrivateServerCitationCatalogRow) -> ServerCitationCatalogV1:
    payload = row.payload_json
    if not isinstance(payload, dict) or set(payload) != _PAYLOAD_KEYS:
        raise ValueError("private server Citation catalog payload is invalid")
    if payload["schema_version"] != SERVER_CITATION_CATALOG_SCHEMA_VERSION:
        raise ValueError("private server Citation catalog schema mismatch")
    public_catalog = CitationCatalogV1.model_validate(payload["public_catalog"])
    lineage_payloads = payload["lineages"]
    if not isinstance(lineage_payloads, list) or len(lineage_payloads) != len(public_catalog.items):
        raise ValueError("private server Citation catalog lineage closure mismatch")
    entries: list[ServerCitationCatalogEntryV1] = []
    for citation, lineage_payload in zip(public_catalog.items, lineage_payloads, strict=True):
        if not isinstance(lineage_payload, dict) or set(lineage_payload) != {
            "evidence_id",
            "knowledge_base_lineage",
        }:
            raise ValueError("private server Citation lineage payload is invalid")
        if lineage_payload["evidence_id"] != citation.evidence_id:
            raise ValueError("private server Citation evidence binding mismatch")
        raw_lineage = lineage_payload["knowledge_base_lineage"]
        lineage = (
            KnowledgeBaseEvidenceLineageV1.model_validate(raw_lineage)
            if raw_lineage is not None
            else None
        )
        entries.append(
            ServerCitationCatalogEntryV1(
                citation=citation,
                knowledge_base_lineage=lineage,
            )
        )
    catalog = ServerCitationCatalogV1(
        schema_version=str(payload["schema_version"]),
        public_catalog=public_catalog,
        entries=tuple(entries),
        created_at=_aware_datetime(payload["created_at"], "created_at"),
        retain_until=_aware_datetime(payload["retain_until"], "retain_until"),
    )
    bundle = public_catalog.evidence_bundle_ref
    if (
        row.catalog_id != catalog.catalog_id
        or row.catalog_hash != catalog.catalog_hash
        or row.schema_version != catalog.schema_version
        or row.evidence_bundle_id != bundle.artifact_id
        or row.evidence_bundle_revision != bundle.revision
        or row.evidence_bundle_hash != bundle.artifact_hash
        or row.created_at != catalog.created_at.isoformat()
        or row.retain_until != catalog.retain_until.isoformat()
    ):
        raise ValueError("private server Citation catalog row binding mismatch")
    return catalog


def _aware_datetime(value: object, field_name: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"private server Citation catalog {field_name} is invalid")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"private server Citation catalog {field_name} must be timezone-aware")
    return parsed


def _require_exact(
    existing: ServerCitationCatalogV1,
    proposed: ServerCitationCatalogV1,
) -> None:
    if existing != proposed or existing.catalog_hash != proposed.catalog_hash:
        raise ServerCitationCatalogStoreConflict(
            f"private server Citation catalog conflict for {proposed.catalog_id}"
        )
