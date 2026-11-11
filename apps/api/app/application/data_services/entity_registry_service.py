"""Application orchestration for the versioned Entity Registry v1.

It composes the pure validator with the SQLite persistence port. It does not
read business data, invoke an LLM, resolve a query, issue a ScopeGrant, or
modify Query Routing. Runtime wiring belongs to later batches.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Callable
from uuid import uuid4

from app.domain.entity_registry.models import (
    EntityAlias,
    EntityDraft,
    EntityRegistrySnapshot,
    EntityRegistryValidationResult,
    EntityRegistryValidationIssue,
    EntitySourceBinding,
)
from app.domain.entity_registry.associations import AssociationDefinition, AssociationDraft
from app.domain.entity_registry.ports import (
    ApprovedEntityRegistryFields,
    ApprovedEntityRegistrySources,
)
from app.domain.entity_registry.validation import validate_entity_registry_snapshot
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    EntityRegistryStoreConflict,
    EntityRegistryStoreNotFound,
    SqliteEntityRegistryStore,
    StoredEntityRegistryDraft,
    StoredEntityRegistryRelease,
    StoredEntityRegistryRuntimePointer,
)


class EntityRegistryConflict(RuntimeError):
    """A stale draft, no-change publication, or conflicting idempotency key."""


class EntityRegistryNotFound(RuntimeError):
    """A requested registry draft or release does not exist."""


class EntityRegistryPublishBlocked(RuntimeError):
    """Publication was blocked by deterministic domain validation."""

    def __init__(self, validation: EntityRegistryValidationResult) -> None:
        super().__init__("entity registry publication is blocked by validation")
        self.validation = validation


@dataclass(frozen=True)
class EntityDraftChange:
    """Server-safe editable fields. Identity, revision and timestamps are owned here."""

    entity_id: str
    canonical_name: str
    entity_type: str
    aliases: tuple[EntityAlias, ...]
    source_bindings: tuple[EntitySourceBinding, ...]
    enabled: bool


@dataclass(frozen=True)
class EntityRegistryPublishResult:
    release: StoredEntityRegistryRelease
    runtime_pointer: StoredEntityRegistryRuntimePointer
    idempotent_replay: bool


@dataclass(frozen=True)
class EntityRegistryPublicationPreview:
    validation: EntityRegistryValidationResult
    active_release_id: str | None
    active_release_version: int | None
    added_entity_ids: tuple[str, ...]
    changed_entity_ids: tuple[str, ...]
    removed_entity_ids: tuple[str, ...]
    changed_association_ids: tuple[str, ...] = ()
    association_revisions: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class EntityRegistryBindingSource:
    """One enabled system source and whether it has a reviewed binding field."""

    source_id: str
    display_name: str
    source_type: str
    binding_enabled: bool


class EntityRegistryService:
    def __init__(
        self,
        *,
        store: SqliteEntityRegistryStore,
        sources: ApprovedEntityRegistrySources,
        fields: ApprovedEntityRegistryFields,
        clock: Callable[[], datetime] | None = None,
        associations_enabled: bool = False,
        association_validator: Callable[[AssociationDefinition], tuple[str, ...]] | None = None,
    ) -> None:
        self._store = store
        self._sources = sources
        self._fields = fields
        self._clock = clock or (lambda: datetime.now(UTC))
        self.associations_enabled = associations_enabled
        self.association_validator = association_validator

    def list_associations(self) -> tuple[AssociationDraft, ...]:
        return self._store.list_associations() if self.associations_enabled else ()

    def save_association(
        self, definition: AssociationDefinition, *, expected_revision: int | None, actor_id: str
    ) -> AssociationDraft:
        if not self.associations_enabled:
            raise EntityRegistryConflict("association management is disabled")
        try:
            return self._store.save_association(
                definition,
                expected_revision=expected_revision,
                actor_id=_nonempty(actor_id, "actor id"),
                now=_now_iso(self._clock),
            )
        except EntityRegistryStoreConflict as exc:
            raise EntityRegistryConflict(str(exc)) from exc

    def active_associations(self) -> tuple[AssociationDraft, ...]:
        return self.active_snapshot().associations

    def active_snapshot(self) -> EntityRegistrySnapshot:
        if not self.associations_enabled:
            return EntityRegistrySnapshot(entities=())
        pointer = self.runtime_state()
        if pointer is None or not pointer.active_release_id:
            return EntityRegistrySnapshot(entities=())
        release = self.get_release(pointer.active_release_id)
        if release is None or (
            release.entity_content_version != pointer.entity_content_version
            or release.release_version != pointer.active_release_version
        ):
            raise EntityRegistryConflict("active association release unavailable")
        snapshot = EntityRegistrySnapshot.model_validate(release.snapshot_json)
        if _runtime_snapshot_hash(snapshot) != release.content_sha256:
            raise EntityRegistryConflict("active association release integrity check failed")
        return snapshot

    def create_draft(self, change: EntityDraftChange, *, actor_id: str) -> EntityDraft:
        if self._store.get_draft(change.entity_id) is not None:
            raise EntityRegistryConflict("entity draft already exists")
        return self._save(change, expected_revision=None, actor_id=actor_id)

    def update_draft(
        self,
        change: EntityDraftChange,
        *,
        expected_revision: int,
        actor_id: str,
    ) -> EntityDraft:
        if self._store.get_draft(change.entity_id) is None:
            raise EntityRegistryNotFound("entity draft not found")
        return self._save(change, expected_revision=expected_revision, actor_id=actor_id)

    def get_draft(self, entity_id: str) -> EntityDraft | None:
        stored = self._store.get_draft(entity_id)
        return _draft_from_stored(stored) if stored is not None else None

    def list_drafts(self) -> tuple[EntityDraft, ...]:
        return tuple(_draft_from_stored(item) for item in self._store.list_drafts())

    def approved_binding_fields(self) -> tuple[object, ...]:
        """Project reviewed logical field choices without exposing DB topology."""

        return self._fields.approved_fields()

    def binding_sources(self) -> tuple[EntityRegistryBindingSource, ...]:
        """Return all enabled system sources, not only bindable database fields.

        Knowledge sources are intentionally visible here so the administration
        UI mirrors the system source catalog.  They remain non-bindable until a
        separate, owner-approved document entity-binding contract exists.
        """

        approved_source_ids = {item.source_id for item in self._fields.approved_fields()}
        return tuple(
            EntityRegistryBindingSource(
                source_id=source.source_id,
                display_name=source.display_name,
                source_type=source.source_type,
                binding_enabled=source.source_id in approved_source_ids,
            )
            for source in self._sources.enabled_sources()
        )

    def validate_current_drafts(self) -> EntityRegistryValidationResult:
        return self._validate_snapshot(self._current_snapshot())

    def preview_publication(self) -> EntityRegistryPublicationPreview:
        snapshot = self._current_snapshot()
        pointer = self._store.get_runtime_pointer()
        active = (
            self._store.get_release(pointer.active_release_id)
            if pointer and pointer.active_release_id
            else None
        )
        active_entities = _runtime_entities(active.snapshot_json) if active is not None else {}
        current_entities = _runtime_entities(snapshot.model_dump(mode="json"))
        active_ids = set(active_entities)
        current_ids = set(current_entities)
        old_associations = (
            {
                item.definition.association_id: item.definition.content_hash
                for item in EntityRegistrySnapshot.model_validate(active.snapshot_json).associations
            }
            if active
            else {}
        )
        new_associations = {
            item.definition.association_id: item.definition.content_hash
            for item in snapshot.associations
        }
        return EntityRegistryPublicationPreview(
            validation=self._validate_snapshot(snapshot),
            active_release_id=pointer.active_release_id if pointer is not None else None,
            active_release_version=pointer.active_release_version if pointer is not None else None,
            added_entity_ids=tuple(sorted(current_ids - active_ids)),
            changed_entity_ids=tuple(
                sorted(
                    entity_id
                    for entity_id in current_ids & active_ids
                    if current_entities[entity_id] != active_entities[entity_id]
                )
            ),
            removed_entity_ids=tuple(sorted(active_ids - current_ids)),
            changed_association_ids=tuple(
                sorted(
                    key
                    for key in old_associations.keys() | new_associations.keys()
                    if old_associations.get(key) != new_associations.get(key)
                )
            ),
            association_revisions={
                item.definition.association_id: item.revision for item in snapshot.associations
            },
        )

    def get_release(self, release_id: str) -> StoredEntityRegistryRelease | None:
        return self._store.get_release(release_id)

    def list_releases(self) -> tuple[StoredEntityRegistryRelease, ...]:
        return tuple(self._store.list_releases())

    def runtime_state(self) -> StoredEntityRegistryRuntimePointer | None:
        return self._store.get_runtime_pointer()

    def publish(
        self,
        *,
        expected_draft_revisions: dict[str, int],
        expected_active_release_id: str | None,
        idempotency_key: str,
        actor_id: str,
        expected_association_revisions: dict[str, int] | None = None,
    ) -> EntityRegistryPublishResult:
        idempotency_key = _nonempty(idempotency_key, "idempotency key")
        actor_id = _nonempty(actor_id, "actor id")
        snapshot = self._current_snapshot()
        actual_associations = {
            item.definition.association_id: item.revision for item in snapshot.associations
        }
        if actual_associations != (expected_association_revisions or {}):
            raise EntityRegistryConflict("association revisions do not match the publish request")
        _assert_exact_draft_revisions(snapshot, expected_draft_revisions)
        content_sha256 = _runtime_snapshot_hash(snapshot)
        entity_content_version = f"entity-registry.sha256:{content_sha256}"
        existing = self._store.find_release_by_idempotency_key(idempotency_key)
        if existing is not None:
            if existing.content_sha256 != content_sha256:
                raise EntityRegistryConflict("idempotency key belongs to a different snapshot")
            pointer = self._store.get_runtime_pointer()
            if pointer is None or pointer.active_release_id != existing.release_id:
                raise EntityRegistryConflict("idempotent release is no longer active")
            return EntityRegistryPublishResult(
                release=existing,
                runtime_pointer=pointer,
                idempotent_replay=True,
            )
        validation = self._validate_snapshot(snapshot)
        if not validation.valid:
            raise EntityRegistryPublishBlocked(validation)

        pointer = self._store.get_runtime_pointer()
        if pointer is not None and pointer.active_release_id != expected_active_release_id:
            raise EntityRegistryConflict("active release pointer conflict")
        if pointer is not None and pointer.entity_content_version == entity_content_version:
            raise EntityRegistryConflict("registry has no publishable changes")

        now = _now_iso(self._clock)
        release = StoredEntityRegistryRelease(
            release_id=f"entity-release-{uuid4().hex}",
            release_version=0,
            content_sha256=content_sha256,
            entity_content_version=entity_content_version,
            snapshot_json=snapshot.model_dump(mode="json"),
            idempotency_key=idempotency_key,
            published_at=now,
            published_by=actor_id,
            change_summary=_change_summary(snapshot),
        )
        try:
            release, runtime_pointer = self._store.publish_and_activate(
                release=release,
                expected_draft_revisions=dict(expected_draft_revisions),
                expected_active_release_id=expected_active_release_id,
                expected_association_revisions=actual_associations
                if self.associations_enabled
                else None,
            )
        except EntityRegistryStoreConflict as exc:
            raise EntityRegistryConflict(str(exc)) from exc
        return EntityRegistryPublishResult(
            release=release,
            runtime_pointer=runtime_pointer,
            idempotent_replay=False,
        )

    def activate_release(
        self,
        *,
        release_id: str,
        expected_active_release_id: str | None,
        actor_id: str,
        reason: str,
    ) -> StoredEntityRegistryRuntimePointer:
        try:
            return self._store.activate_release(
                release_id=release_id,
                expected_active_release_id=expected_active_release_id,
                actor_id=_nonempty(actor_id, "actor id"),
                now=_now_iso(self._clock),
                reason=_nonempty(reason, "activation reason"),
            )
        except EntityRegistryStoreNotFound as exc:
            raise EntityRegistryNotFound(str(exc)) from exc
        except EntityRegistryStoreConflict as exc:
            raise EntityRegistryConflict(str(exc)) from exc

    def _save(
        self,
        change: EntityDraftChange,
        *,
        expected_revision: int | None,
        actor_id: str,
    ) -> EntityDraft:
        now = _now_iso(self._clock)
        # Validate model shape now; source/field publication approval remains a
        # separate explicit operation so a draft can be fixed before publishing.
        change = _validated_change(change)
        stored_existing = self._store.get_draft(change.entity_id)
        created_at = stored_existing.created_at if stored_existing is not None else now
        payload = EntityDraft(
            entity_id=change.entity_id,
            revision=(stored_existing.revision + 1 if stored_existing is not None else 1),
            canonical_name=change.canonical_name,
            entity_type=change.entity_type,
            aliases=change.aliases,
            source_bindings=change.source_bindings,
            enabled=change.enabled,
            created_at=created_at,
            updated_at=now,
        )
        try:
            stored = self._store.save_draft(
                entity_id=payload.entity_id,
                draft_json=payload.model_dump(mode="json"),
                enabled=payload.enabled,
                expected_revision=expected_revision,
                actor_id=_nonempty(actor_id, "actor id"),
                now=now,
            )
        except EntityRegistryStoreConflict as exc:
            raise EntityRegistryConflict(str(exc)) from exc
        return _draft_from_stored(stored)

    def _current_snapshot(self) -> EntityRegistrySnapshot:
        if not self.associations_enabled:
            pointer = self.runtime_state()
            active = (
                self.get_release(pointer.active_release_id)
                if pointer and pointer.active_release_id
                else None
            )
            if active and active.snapshot_json.get("associations"):
                raise EntityRegistryConflict(
                    "enable association management before editing this release"
                )
        return EntityRegistrySnapshot(
            entities=self.list_drafts(), associations=self.list_associations()
        )

    def _validate_snapshot(
        self, snapshot: EntityRegistrySnapshot
    ) -> EntityRegistryValidationResult:
        validation = validate_entity_registry_snapshot(
            snapshot, sources=self._sources, fields=self._fields
        )
        issues = list(validation.blocking_issues)
        warnings = list(validation.warnings)
        entity_ids = {item.entity_id for item in snapshot.entities if item.enabled}
        for item in snapshot.associations:
            definition = item.definition
            if definition.state == "disabled":
                continue
            codes = []
            if definition.state != "confirmed":
                warnings.append(
                    EntityRegistryValidationIssue(
                        code="ASSOCIATION_CONFIRMATION_REQUIRED",
                        path=f"associations.{definition.association_id}",
                        message="候选尚未确认，不参与执行。",
                    )
                )
                continue
            if definition.document_scope and definition.document_scope.entity_id not in entity_ids:
                codes.append("ASSOCIATION_ENTITY_UNAVAILABLE")
            codes.extend(
                self.association_validator(definition)
                if self.association_validator
                else ("ASSOCIATION_VALIDATOR_UNAVAILABLE",)
            )
            issues.extend(
                EntityRegistryValidationIssue(
                    code=code,
                    path=f"associations.{definition.association_id}",
                    message="关联尚未满足发布条件，请检查依据、来源版本和对象范围。",
                )
                for code in codes
            )
        return EntityRegistryValidationResult(
            valid=not issues, blocking_issues=tuple(issues), warnings=tuple(warnings)
        )


def _validated_change(change: EntityDraftChange) -> EntityDraftChange:
    # Reuse strict domain field constraints without accepting server-managed
    # revision/timestamp values from a caller.
    probe = EntityDraft(
        entity_id=change.entity_id,
        revision=1,
        canonical_name=change.canonical_name,
        entity_type=change.entity_type,
        aliases=change.aliases,
        source_bindings=change.source_bindings,
        enabled=change.enabled,
        created_at="pending",
        updated_at="pending",
    )
    return EntityDraftChange(
        entity_id=probe.entity_id,
        canonical_name=probe.canonical_name,
        entity_type=probe.entity_type,
        aliases=probe.aliases,
        source_bindings=probe.source_bindings,
        enabled=probe.enabled,
    )


def _draft_from_stored(stored: StoredEntityRegistryDraft) -> EntityDraft:
    draft = EntityDraft.model_validate(stored.draft_json)
    if (
        draft.entity_id != stored.entity_id
        or draft.revision != stored.revision
        or draft.enabled != stored.enabled
        or draft.created_at != stored.created_at
        or draft.updated_at != stored.updated_at
    ):
        raise EntityRegistryConflict("stored entity draft integrity check failed")
    return draft


def _assert_exact_draft_revisions(
    snapshot: EntityRegistrySnapshot,
    expected: dict[str, int],
) -> None:
    actual = {draft.entity_id: draft.revision for draft in snapshot.entities}
    if actual != expected:
        raise EntityRegistryConflict("draft revisions do not match the publish request")


def _change_summary(snapshot: EntityRegistrySnapshot) -> str:
    enabled = sum(1 for entity in snapshot.entities if entity.enabled)
    summary = f"发布 {len(snapshot.entities)} 个实体草稿，其中 {enabled} 个启用。"
    return summary + (
        f"关联定义 {len(snapshot.associations)} 项。" if snapshot.associations else ""
    )


def _runtime_entities(payload: dict) -> dict[str, dict]:
    """Project semantic runtime content; revisions and timestamps are audit-only."""

    entities = payload.get("entities", [])
    return {
        str(entity["entity_id"]): {
            "entity_id": entity["entity_id"],
            "canonical_name": entity["canonical_name"],
            "entity_type": entity["entity_type"],
            "aliases": entity["aliases"],
            "source_bindings": entity["source_bindings"],
            "enabled": entity["enabled"],
        }
        for entity in entities
    }


def _runtime_snapshot_hash(snapshot: EntityRegistrySnapshot) -> str:
    payload = {"entities": list(_runtime_entities(snapshot.model_dump(mode="json")).values())}
    if snapshot.associations:
        payload["associations"] = [
            item.definition.model_dump(mode="json") for item in snapshot.associations
        ]
    return canonical_sha256(payload)


def _now_iso(clock: Callable[[], datetime]) -> str:
    value = clock()
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("entity registry clock must return a timezone-aware datetime")
    return value.isoformat()


def _nonempty(value: str, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{label} is required")
    return normalized
