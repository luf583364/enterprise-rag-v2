"""SQLite persistence primitives for the versioned Entity Registry v1.

This adapter deliberately stores only safe, logical JSON snapshots. Domain
validation and the public API are introduced in later batches; this layer owns
transactional durability, optimistic revisions and immutable releases only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.persistence.db import SessionFactory
from app.domain.entity_registry.associations import AssociationDefinition, AssociationDraft
from app.infrastructure.persistence.tables import (
    EntityRegistryAuditRow,
    EntityRegistryAssociationDraftRow,
    EntityRegistryDraftRow,
    EntityRegistryReleaseRow,
    EntityRegistryRuntimePointerRow,
)

_POINTER_ID = "entity_registry_v1"


class EntityRegistryStoreConflict(RuntimeError):
    """A durable revision, pointer, release, or idempotency conflict."""


class EntityRegistryStoreNotFound(RuntimeError):
    """A requested draft or immutable release does not exist."""


@dataclass(frozen=True)
class StoredEntityRegistryDraft:
    entity_id: str
    revision: int
    enabled: bool
    draft_json: dict[str, Any]
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class StoredEntityRegistryRelease:
    release_id: str
    release_version: int
    content_sha256: str
    entity_content_version: str
    snapshot_json: dict[str, Any]
    idempotency_key: str
    published_at: str
    published_by: str
    change_summary: str


@dataclass(frozen=True)
class StoredEntityRegistryRuntimePointer:
    active_release_id: str | None
    active_release_version: int | None
    entity_content_version: str | None
    updated_at: str
    updated_by: str


class SqliteEntityRegistryStore:
    """Transaction-safe registry persistence; it has no Query Routing imports."""

    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def get_draft(self, entity_id: str) -> StoredEntityRegistryDraft | None:
        with self._sessions() as session:
            row = session.get(EntityRegistryDraftRow, entity_id)
            return _draft(row) if row is not None else None

    def list_associations(self) -> tuple[AssociationDraft, ...]:
        with self._sessions() as session:
            return tuple(
                AssociationDraft(
                    definition=AssociationDefinition.model_validate(row.definition_json),
                    revision=row.revision,
                    updated_at=row.updated_at,
                    updated_by=row.updated_by,
                )
                for row in session.scalars(
                    select(EntityRegistryAssociationDraftRow).order_by(
                        EntityRegistryAssociationDraftRow.association_id
                    )
                ).all()
            )

    def save_association(
        self,
        definition: AssociationDefinition,
        *,
        expected_revision: int | None,
        actor_id: str,
        now: str,
    ) -> AssociationDraft:
        with self._sessions() as session:
            _begin_immediate(session)
            row = session.get(EntityRegistryAssociationDraftRow, definition.association_id)
            if (row.revision if row is not None else None) != expected_revision:
                raise EntityRegistryStoreConflict("association draft revision conflict")
            revision = expected_revision + 1 if expected_revision is not None else 1
            if row is None:
                row = EntityRegistryAssociationDraftRow(association_id=definition.association_id)
                session.add(row)
            row.revision, row.definition_json = revision, definition.model_dump(mode="json")
            row.updated_at, row.updated_by = now, actor_id
            _audit(
                session,
                action="association_saved",
                actor_id=actor_id,
                entity_id=None,
                release_id=None,
                detail_json={
                    "association_id": definition.association_id,
                    "revision": revision,
                    "definition_hash": definition.content_hash,
                },
                created_at=now,
            )
            session.commit()
            return AssociationDraft(
                definition=definition, revision=revision, updated_at=now, updated_by=actor_id
            )

    def list_drafts(self) -> list[StoredEntityRegistryDraft]:
        with self._sessions() as session:
            rows = session.scalars(
                select(EntityRegistryDraftRow).order_by(EntityRegistryDraftRow.entity_id)
            ).all()
            return [_draft(row) for row in rows]

    def save_draft(
        self,
        *,
        entity_id: str,
        draft_json: dict[str, Any],
        enabled: bool,
        expected_revision: int | None,
        actor_id: str,
        now: str,
    ) -> StoredEntityRegistryDraft:
        """Create or revision-checked update a mutable draft and audit it."""

        with self._sessions() as session:
            _begin_immediate(session)
            row = session.get(EntityRegistryDraftRow, entity_id)
            if row is None:
                if expected_revision is not None:
                    session.rollback()
                    raise EntityRegistryStoreConflict("draft revision conflict")
                row = EntityRegistryDraftRow(
                    entity_id=entity_id,
                    revision=1,
                    enabled=enabled,
                    draft_json=dict(draft_json),
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                action = "draft_created"
            else:
                if expected_revision != row.revision:
                    session.rollback()
                    raise EntityRegistryStoreConflict("draft revision conflict")
                row.revision += 1
                row.enabled = enabled
                row.draft_json = dict(draft_json)
                row.updated_at = now
                action = "draft_updated"
            _audit(
                session,
                action=action,
                actor_id=actor_id,
                entity_id=entity_id,
                release_id=None,
                detail_json={"revision": row.revision},
                created_at=now,
            )
            session.commit()
            return _draft(row)

    def get_release(self, release_id: str) -> StoredEntityRegistryRelease | None:
        with self._sessions() as session:
            row = session.get(EntityRegistryReleaseRow, release_id)
            return _release(row) if row is not None else None

    def find_release_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> StoredEntityRegistryRelease | None:
        with self._sessions() as session:
            row = session.scalar(
                select(EntityRegistryReleaseRow).where(
                    EntityRegistryReleaseRow.idempotency_key == idempotency_key
                )
            )
            return _release(row) if row is not None else None

    def list_releases(self) -> list[StoredEntityRegistryRelease]:
        with self._sessions() as session:
            rows = session.scalars(
                select(EntityRegistryReleaseRow).order_by(EntityRegistryReleaseRow.release_version)
            ).all()
            return [_release(row) for row in rows]

    def get_runtime_pointer(self) -> StoredEntityRegistryRuntimePointer | None:
        with self._sessions() as session:
            row = session.get(EntityRegistryRuntimePointerRow, _POINTER_ID)
            return _pointer(row) if row is not None else None

    def publish_and_activate(
        self,
        *,
        release: StoredEntityRegistryRelease,
        expected_draft_revisions: dict[str, int],
        expected_active_release_id: str | None,
        expected_association_revisions: dict[str, int] | None = None,
    ) -> tuple[StoredEntityRegistryRelease, StoredEntityRegistryRuntimePointer]:
        """Insert one immutable release and move the pointer in one transaction."""

        with self._sessions() as session:
            _begin_immediate(session)
            _assert_draft_revisions(session, expected_draft_revisions)
            if expected_association_revisions is not None:
                actual = dict(
                    session.execute(
                        select(
                            EntityRegistryAssociationDraftRow.association_id,
                            EntityRegistryAssociationDraftRow.revision,
                        )
                    ).all()
                )
                if actual != expected_association_revisions:
                    raise EntityRegistryStoreConflict("association draft revisions changed")
            pointer = session.get(EntityRegistryRuntimePointerRow, _POINTER_ID)
            current_release_id = pointer.active_release_id if pointer is not None else None
            if current_release_id != expected_active_release_id:
                session.rollback()
                raise EntityRegistryStoreConflict("active release pointer conflict")
            existing = session.get(EntityRegistryReleaseRow, release.release_id)
            if existing is not None:
                session.rollback()
                raise EntityRegistryStoreConflict("release already exists")
            same_idempotency = session.scalar(
                select(EntityRegistryReleaseRow).where(
                    EntityRegistryReleaseRow.idempotency_key == release.idempotency_key
                )
            )
            if same_idempotency is not None:
                session.rollback()
                raise EntityRegistryStoreConflict("release idempotency conflict")
            next_release_version = (
                int(
                    session.scalar(
                        select(EntityRegistryReleaseRow.release_version)
                        .order_by(EntityRegistryReleaseRow.release_version.desc())
                        .limit(1)
                    )
                    or 0
                )
                + 1
            )
            release = StoredEntityRegistryRelease(
                release_id=release.release_id,
                release_version=next_release_version,
                content_sha256=release.content_sha256,
                entity_content_version=release.entity_content_version,
                snapshot_json=release.snapshot_json,
                idempotency_key=release.idempotency_key,
                published_at=release.published_at,
                published_by=release.published_by,
                change_summary=release.change_summary,
            )
            session.add(
                EntityRegistryReleaseRow(
                    release_id=release.release_id,
                    release_version=release.release_version,
                    content_sha256=release.content_sha256,
                    entity_content_version=release.entity_content_version,
                    snapshot_json=dict(release.snapshot_json),
                    idempotency_key=release.idempotency_key,
                    published_at=release.published_at,
                    published_by=release.published_by,
                    change_summary=release.change_summary,
                )
            )
            pointer = _set_pointer(
                session,
                pointer=pointer,
                release=release,
                updated_at=release.published_at,
                updated_by=release.published_by,
            )
            _audit(
                session,
                action="release_published",
                actor_id=release.published_by,
                entity_id=None,
                release_id=release.release_id,
                detail_json={"release_version": release.release_version},
                created_at=release.published_at,
            )
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise EntityRegistryStoreConflict("release publish conflict") from exc
            return release, _pointer(pointer)

    def activate_release(
        self,
        *,
        release_id: str,
        expected_active_release_id: str | None,
        actor_id: str,
        now: str,
        reason: str,
    ) -> StoredEntityRegistryRuntimePointer:
        """Atomically activate a historical immutable snapshot (rollback)."""

        with self._sessions() as session:
            _begin_immediate(session)
            release_row = session.get(EntityRegistryReleaseRow, release_id)
            if release_row is None:
                session.rollback()
                raise EntityRegistryStoreNotFound("release not found")
            pointer = session.get(EntityRegistryRuntimePointerRow, _POINTER_ID)
            current_release_id = pointer.active_release_id if pointer is not None else None
            if current_release_id != expected_active_release_id:
                session.rollback()
                raise EntityRegistryStoreConflict("active release pointer conflict")
            pointer = _set_pointer(
                session,
                pointer=pointer,
                release=_release(release_row),
                updated_at=now,
                updated_by=actor_id,
            )
            _audit(
                session,
                action="release_activated",
                actor_id=actor_id,
                entity_id=None,
                release_id=release_id,
                detail_json={"reason": reason},
                created_at=now,
            )
            session.commit()
            return _pointer(pointer)


def _begin_immediate(session: Any) -> None:
    session.execute(text("BEGIN IMMEDIATE"))


def _assert_draft_revisions(session: Any, expected: dict[str, int]) -> None:
    actual = {
        row.entity_id: row.revision for row in session.scalars(select(EntityRegistryDraftRow)).all()
    }
    if actual != expected:
        session.rollback()
        raise EntityRegistryStoreConflict("draft revision conflict")


def _set_pointer(
    session: Any,
    *,
    pointer: EntityRegistryRuntimePointerRow | None,
    release: StoredEntityRegistryRelease,
    updated_at: str,
    updated_by: str,
) -> EntityRegistryRuntimePointerRow:
    if pointer is None:
        pointer = EntityRegistryRuntimePointerRow(
            pointer_id=_POINTER_ID,
            active_release_id=release.release_id,
            active_release_version=release.release_version,
            entity_content_version=release.entity_content_version,
            updated_at=updated_at,
            updated_by=updated_by,
        )
        session.add(pointer)
    else:
        pointer.active_release_id = release.release_id
        pointer.active_release_version = release.release_version
        pointer.entity_content_version = release.entity_content_version
        pointer.updated_at = updated_at
        pointer.updated_by = updated_by
    return pointer


def _audit(
    session: Any,
    *,
    action: str,
    actor_id: str,
    entity_id: str | None,
    release_id: str | None,
    detail_json: dict[str, Any],
    created_at: str,
) -> None:
    session.add(
        EntityRegistryAuditRow(
            audit_id=f"entity-audit-{uuid4().hex}",
            action=action,
            actor_id=actor_id,
            entity_id=entity_id,
            release_id=release_id,
            detail_json=dict(detail_json),
            created_at=created_at,
        )
    )


def _draft(row: EntityRegistryDraftRow) -> StoredEntityRegistryDraft:
    return StoredEntityRegistryDraft(
        entity_id=row.entity_id,
        revision=row.revision,
        enabled=row.enabled,
        draft_json=dict(row.draft_json),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _release(row: EntityRegistryReleaseRow) -> StoredEntityRegistryRelease:
    return StoredEntityRegistryRelease(
        release_id=row.release_id,
        release_version=row.release_version,
        content_sha256=row.content_sha256,
        entity_content_version=row.entity_content_version,
        snapshot_json=dict(row.snapshot_json),
        idempotency_key=row.idempotency_key,
        published_at=row.published_at,
        published_by=row.published_by,
        change_summary=row.change_summary,
    )


def _pointer(row: EntityRegistryRuntimePointerRow) -> StoredEntityRegistryRuntimePointer:
    return StoredEntityRegistryRuntimePointer(
        active_release_id=row.active_release_id,
        active_release_version=row.active_release_version,
        entity_content_version=row.entity_content_version,
        updated_at=row.updated_at,
        updated_by=row.updated_by,
    )
