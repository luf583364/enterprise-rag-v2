from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.application.data_services.entity_registry_service import (
    EntityDraftChange,
    EntityRegistryConflict,
    EntityRegistryPublishBlocked,
    EntityRegistryService,
)
from app.application.data_services.entity_registry_approval_catalog import (
    ApprovedEntityRegistryField,
)
from app.domain.entity_registry.models import EntityAlias, EntitySourceBinding
from app.domain.entity_registry.ports import EnabledEntityRegistrySource
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_entity_registry_store import SqliteEntityRegistryStore


class _Sources:
    def is_source_enabled(self, source_id: str) -> bool:
        return source_id == "source-sales"

    def enabled_sources(self) -> tuple[EnabledEntityRegistrySource, ...]:
        return (
            EnabledEntityRegistrySource(
                source_id="source-sales",
                display_name="销售数据源",
                source_type="analytics",
            ),
            EnabledEntityRegistrySource(
                source_id="knowledge-default",
                display_name="企业知识库",
                source_type="knowledge",
            ),
        )


class _Fields:
    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        return (source_id, logical_field_ref) == ("source-sales", "sales.product_code")

    def approved_fields(self) -> tuple[ApprovedEntityRegistryField, ...]:
        return (
            ApprovedEntityRegistryField(
                source_id="source-sales",
                logical_field_ref="sales.product_code",
                display_name="产品编码",
            ),
        )


_NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)


def test_create_update_and_validate_draft_without_publishing() -> None:
    service = _service()
    created = service.create_draft(_change("product_pp"), actor_id="admin-1")
    updated = service.update_draft(
        _change("product_pp", aliases=("PP", "聚丙烯")),
        expected_revision=created.revision,
        actor_id="admin-1",
    )

    assert created.revision == 1
    assert updated.revision == 2
    assert service.validate_current_drafts().valid
    assert service._store.get_runtime_pointer() is None


def test_binding_sources_show_the_enabled_catalog_but_keep_unapproved_sources_unbindable() -> None:
    service = _service()

    assert [item.__dict__ for item in service.binding_sources()] == [
        {
            "source_id": "source-sales",
            "display_name": "销售数据源",
            "source_type": "analytics",
            "binding_enabled": True,
        },
        {
            "source_id": "knowledge-default",
            "display_name": "企业知识库",
            "source_type": "knowledge",
            "binding_enabled": False,
        },
    ]


def test_publish_is_idempotent_and_never_republishes_changed_drafts() -> None:
    service = _service()
    draft = service.create_draft(_change("product_pp"), actor_id="admin-1")

    first = service.publish(
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-1",
        actor_id="admin-1",
    )
    replay = service.publish(
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-1",
        actor_id="admin-1",
    )

    assert not first.idempotent_replay
    assert replay.idempotent_replay
    assert replay.release.release_id == first.release.release_id
    assert first.runtime_pointer.entity_content_version == first.release.entity_content_version

    changed = service.update_draft(
        _change("product_pp", aliases=("PP", "聚丙烯")),
        expected_revision=draft.revision,
        actor_id="admin-1",
    )
    with pytest.raises(EntityRegistryConflict, match="different snapshot"):
        service.publish(
            expected_draft_revisions={changed.entity_id: changed.revision},
            expected_active_release_id=first.release.release_id,
            idempotency_key="publish-1",
            actor_id="admin-1",
        )


def test_preview_and_runtime_hash_ignore_draft_revision_and_timestamp_only_changes() -> None:
    service = _service()
    first_draft = service.create_draft(_change("product_pp"), actor_id="admin-1")
    first = service.publish(
        expected_draft_revisions={"product_pp": first_draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-1",
        actor_id="admin-1",
    )
    updated = service.update_draft(
        _change("product_pp"),
        expected_revision=first_draft.revision,
        actor_id="admin-1",
    )

    preview = service.preview_publication()
    assert preview.changed_entity_ids == ()
    with pytest.raises(EntityRegistryConflict, match="no publishable changes"):
        service.publish(
            expected_draft_revisions={"product_pp": updated.revision},
            expected_active_release_id=first.release.release_id,
            idempotency_key="publish-no-semantic-change",
            actor_id="admin-1",
        )


def test_idempotent_replay_after_activation_change_is_an_explicit_conflict() -> None:
    service = _service()
    first_draft = service.create_draft(_change("product_pp"), actor_id="admin-1")
    first = service.publish(
        expected_draft_revisions={"product_pp": first_draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-1",
        actor_id="admin-1",
    )
    second_draft = service.update_draft(
        _change("product_pp", aliases=("PP", "聚丙烯")),
        expected_revision=first_draft.revision,
        actor_id="admin-1",
    )
    second = service.publish(
        expected_draft_revisions={"product_pp": second_draft.revision},
        expected_active_release_id=first.release.release_id,
        idempotency_key="publish-2",
        actor_id="admin-1",
    )

    assert second.runtime_pointer.active_release_id == second.release.release_id
    with pytest.raises(EntityRegistryConflict, match="different snapshot"):
        service.publish(
            expected_draft_revisions={"product_pp": second_draft.revision},
            expected_active_release_id=first.release.release_id,
            idempotency_key="publish-1",
            actor_id="admin-1",
        )


def test_validation_failure_and_stale_revision_cannot_change_active_release() -> None:
    service = _service()
    draft = service.create_draft(
        _change("product_pp", source_id="unapproved-source"), actor_id="admin-1"
    )

    with pytest.raises(EntityRegistryPublishBlocked) as exc_info:
        service.publish(
            expected_draft_revisions={draft.entity_id: draft.revision},
            expected_active_release_id=None,
            idempotency_key="publish-blocked",
            actor_id="admin-1",
        )
    assert not exc_info.value.validation.valid
    assert service._store.get_runtime_pointer() is None

    with pytest.raises(EntityRegistryConflict, match="draft revisions"):
        service.publish(
            expected_draft_revisions={draft.entity_id: draft.revision + 1},
            expected_active_release_id=None,
            idempotency_key="publish-stale",
            actor_id="admin-1",
        )


def test_rollback_reactivates_historical_release_without_mutating_it() -> None:
    service = _service()
    first_draft = service.create_draft(_change("product_pp"), actor_id="admin-1")
    first = service.publish(
        expected_draft_revisions={"product_pp": first_draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-1",
        actor_id="admin-1",
    )
    second_draft = service.update_draft(
        _change("product_pp", aliases=("PP", "聚丙烯")),
        expected_revision=first_draft.revision,
        actor_id="admin-1",
    )
    second = service.publish(
        expected_draft_revisions={"product_pp": second_draft.revision},
        expected_active_release_id=first.release.release_id,
        idempotency_key="publish-2",
        actor_id="admin-1",
    )

    pointer = service.activate_release(
        release_id=first.release.release_id,
        expected_active_release_id=second.release.release_id,
        actor_id="admin-2",
        reason="approved rollback",
    )

    assert pointer.active_release_id == first.release.release_id
    assert service._store.get_release(first.release.release_id) == first.release


def _service() -> EntityRegistryService:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    return EntityRegistryService(
        store=SqliteEntityRegistryStore(make_session_factory(engine)),
        sources=_Sources(),
        fields=_Fields(),
        clock=lambda: _NOW,
    )


def _change(
    entity_id: str,
    *,
    aliases: tuple[str, ...] = ("PP",),
    source_id: str = "source-sales",
) -> EntityDraftChange:
    return EntityDraftChange(
        entity_id=entity_id,
        canonical_name="聚丙烯",
        entity_type="product",
        aliases=tuple(EntityAlias(value=value) for value in aliases),
        source_bindings=(
            EntitySourceBinding(
                source_id=source_id,
                logical_field_ref="sales.product_code",
                match_value="PP",
            ),
        ),
        enabled=True,
    )
