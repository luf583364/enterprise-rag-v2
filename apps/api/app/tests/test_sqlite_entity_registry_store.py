from __future__ import annotations

import pytest
from sqlalchemy import select

from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    EntityRegistryStoreConflict,
    SqliteEntityRegistryStore,
    StoredEntityRegistryRelease,
)
from app.infrastructure.persistence.tables import EntityRegistryReleaseRow
from app.infrastructure.persistence.tables import EntityRegistryAuditRow

_NOW = "2026-08-13T08:00:00+00:00"


def test_drafts_use_optimistic_revision_and_keep_an_audit_trail() -> None:
    store, sessions = _store()

    first = store.save_draft(
        entity_id="product_pp",
        draft_json={"entity_id": "product_pp", "canonical_name": "PP"},
        enabled=True,
        expected_revision=None,
        actor_id="admin-1",
        now=_NOW,
    )
    second = store.save_draft(
        entity_id="product_pp",
        draft_json={"entity_id": "product_pp", "canonical_name": "聚丙烯"},
        enabled=True,
        expected_revision=1,
        actor_id="admin-1",
        now="2026-08-13T08:01:00+00:00",
    )

    assert first.revision == 1
    assert second.revision == 2
    with pytest.raises(EntityRegistryStoreConflict, match="revision"):
        store.save_draft(
            entity_id="product_pp",
            draft_json={"entity_id": "product_pp"},
            enabled=True,
            expected_revision=1,
            actor_id="admin-1",
            now="2026-08-13T08:02:00+00:00",
        )
    with sessions() as session:
        assert session.scalars(select(EntityRegistryAuditRow)).all()


def test_release_insert_pointer_switch_and_audit_are_atomic() -> None:
    store, _sessions = _store()
    draft = store.save_draft(
        entity_id="product_pp",
        draft_json={"entity_id": "product_pp"},
        enabled=True,
        expected_revision=None,
        actor_id="admin-1",
        now=_NOW,
    )
    release = _release("release-1", version=1, key="publish-1")

    published, pointer = store.publish_and_activate(
        release=release,
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
    )

    assert pointer.active_release_id == "release-1"
    assert published.release_version == 1
    assert pointer.entity_content_version == "entity-registry-v1"
    assert store.get_release("release-1") == release
    with pytest.raises(EntityRegistryStoreConflict, match="pointer"):
        store.publish_and_activate(
            release=_release("release-2", version=2, key="publish-2"),
            expected_draft_revisions={draft.entity_id: draft.revision},
            expected_active_release_id=None,
        )
    assert store.get_release("release-2") is None


def test_activation_rolls_back_by_switching_only_the_runtime_pointer() -> None:
    store, _sessions = _store()
    draft = store.save_draft(
        entity_id="product_pp",
        draft_json={"entity_id": "product_pp"},
        enabled=True,
        expected_revision=None,
        actor_id="admin-1",
        now=_NOW,
    )
    store.publish_and_activate(
        release=_release("release-1", version=1, key="publish-1"),
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
    )
    store.publish_and_activate(
        release=_release("release-2", version=2, key="publish-2"),
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id="release-1",
    )

    pointer = store.activate_release(
        release_id="release-1",
        expected_active_release_id="release-2",
        actor_id="admin-2",
        now="2026-08-13T09:00:00+00:00",
        reason="approved rollback",
    )

    assert pointer.active_release_id == "release-1"
    assert [release.release_id for release in store.list_releases()] == ["release-1", "release-2"]


def test_release_version_is_allocated_inside_the_publish_transaction() -> None:
    store, sessions = _store()
    draft = store.save_draft(
        entity_id="product_pp",
        draft_json={"entity_id": "product_pp"},
        enabled=True,
        expected_revision=None,
        actor_id="admin-1",
        now=_NOW,
    )
    store.publish_and_activate(
        release=_release("release-1", version=1, key="publish-1"),
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
    )
    # Model a different writer consuming the next release version before this
    # writer reaches its INSERT. The store allocates the next version after
    # BEGIN IMMEDIATE, so it does not leak a SQLite unique-key exception.
    with sessions.begin() as session:
        session.add(
            EntityRegistryReleaseRow(
                release_id="release-other",
                release_version=2,
                content_sha256="f" * 64,
                entity_content_version="other-v2",
                snapshot_json={"entities": []},
                idempotency_key="other-key",
                published_at=_NOW,
                published_by="admin-2",
                change_summary="other",
            )
        )

    release, pointer = store.publish_and_activate(
        release=_release("release-2", version=2, key="publish-2"),
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id="release-1",
    )
    assert release.release_version == 3
    assert pointer.active_release_id == "release-2"


def _store() -> tuple[SqliteEntityRegistryStore, object]:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    return SqliteEntityRegistryStore(sessions), sessions


def _release(release_id: str, *, version: int, key: str) -> StoredEntityRegistryRelease:
    return StoredEntityRegistryRelease(
        release_id=release_id,
        release_version=version,
        content_sha256=f"{version:064x}",
        entity_content_version="entity-registry-v1",
        snapshot_json={"entities": [{"entity_id": "product_pp"}]},
        idempotency_key=key,
        published_at=_NOW,
        published_by="admin-1",
        change_summary="safe change summary",
    )
