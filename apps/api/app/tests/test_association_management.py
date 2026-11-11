"""Local synthetic cross-domain publication and runtime regression."""

from datetime import UTC, datetime

import pytest

from app.application.data_services.association_runtime import AssociationRuntime
from app.application.data_services.entity_registry_service import (
    EntityRegistryConflict,
    EntityRegistryPublishBlocked,
)
from app.domain.entity_registry.association_catalog import (
    AssociationCapabilityContract,
    AssociationKeyContract,
    validate_result_association,
)
from app.domain.entity_registry.associations import AssociationDefinition
from app.domain.entity_registry.relations import ResultRelationV1
from app.tests.test_entity_registry_service import _service


def contracts(domain="procurement"):
    key = AssociationKeyContract(namespace=f"{domain}.id", fields=("tenant", "id"))
    return (
        AssociationCapabilityContract(
            capability_id=f"{domain}.items",
            source_id="erp",
            display_name="主记录",
            version="1",
            output_fields=("tenant", "id"),
            grain=("tenant", "id"),
            identity_keys=(key,),
            max_input_keys=20,
        ),
        AssociationCapabilityContract(
            capability_id=f"{domain}.events",
            source_id="mes",
            display_name="关联明细",
            version="1",
            output_fields=("tenant", "id", "event"),
            grain=("tenant", "event"),
            input_keys=(key,),
            max_input_keys=20,
        ),
    )


def definition(domain="procurement"):
    source, target = contracts(domain)
    return AssociationDefinition(
        association_id=f"{domain}.relation",
        display_name="主记录与明细",
        state="confirmed",
        basis="本机合成合同确认，仅用于测试",
        source_versions={
            source.capability_id: source.content_hash,
            target.capability_id: target.content_hash,
        },
        result_relation=ResultRelationV1(
            relation_id=f"{domain}.relation",
            version="1",
            status="candidate",
            approval_ref="synthetic",
            source_capability=source.capability_id,
            target_capability=target.capability_id,
            entity_namespace=f"{domain}.id",
            source_fields=("tenant", "id"),
            target_fields=("tenant", "id"),
            source_grain=source.grain,
            target_grain=target.grain,
            cardinality="one_to_many",
            max_keys=20,
        ),
    )


def publish(service, drafts, prior=None, key="publish"):
    return service.publish(
        expected_draft_revisions={},
        expected_active_release_id=prior,
        expected_association_revisions={
            item.definition.association_id: item.revision for item in drafts
        },
        idempotency_key=key,
        actor_id="test-admin",
    )


@pytest.mark.parametrize("domain", ["procurement", "maintenance", "inventory"])
def test_publish_use_change_check_and_rollback_across_business_domains(domain):
    service = _service()
    service.associations_enabled = True
    current = list(contracts(domain))
    runtime = AssociationRuntime(
        service, lambda: current, clock=lambda: datetime(2026, 11, 7, tzinfo=UTC)
    )
    service.association_validator = runtime.validate
    item = definition(domain)
    draft = service.save_association(item, expected_revision=None, actor_id="test-admin")
    assert runtime.result_relations() == ()  # Drafts never enter execution.
    first = publish(service, [draft])
    assert runtime.result_relations()[0].status == "approved"
    assert runtime.result_relations()[0].version == item.content_hash
    changed = service.save_association(
        item.model_copy(update={"state": "disabled"}), expected_revision=1, actor_id="test-admin"
    )
    with pytest.raises(EntityRegistryConflict):
        publish(service, [draft], first.release.release_id, "stale")
    second = publish(service, [changed], first.release.release_id, "disabled")
    assert runtime.result_relations() == ()
    service.activate_release(
        release_id=first.release.release_id,
        expected_active_release_id=second.release.release_id,
        actor_id="test-admin",
        reason="test rollback",
    )
    assert len(runtime.result_relations()) == 1
    current[0] = current[0].model_copy(update={"version": "changed"})
    assert runtime.result_relations() == ()
    assert runtime.changes()[0]["reason_codes"] == ("ASSOCIATION_SOURCE_CHANGED",)


def test_same_column_names_are_not_relationship_evidence_and_wrong_grain_is_rejected():
    item = definition()
    source, target = contracts()
    target = target.model_copy(
        update={
            "input_keys": (AssociationKeyContract(namespace="other.id", fields=("tenant", "id")),)
        }
    )
    assert "ASSOCIATION_KEY_NOT_APPROVED" in validate_result_association(item, (source, target))
    relation = item.result_relation.model_copy(update={"source_grain": ("id",)})
    assert "ASSOCIATION_GRAIN_MISMATCH" in validate_result_association(
        item.model_copy(update={"result_relation": relation}), contracts()
    )


def test_no_validator_candidate_and_disabled_feature_cannot_publish_or_execute():
    service = _service()
    with pytest.raises(EntityRegistryConflict):
        service.save_association(definition(), expected_revision=None, actor_id="test-admin")
    service.associations_enabled = True
    draft = service.save_association(
        definition().model_copy(update={"state": "candidate"}),
        expected_revision=None,
        actor_id="test-admin",
    )
    pending = publish(service, [draft])
    assert service.validate_current_drafts().warnings[0].code == "ASSOCIATION_CONFIRMATION_REQUIRED"
    assert AssociationRuntime(service, contracts).result_relations() == ()
    confirmed = service.save_association(
        definition(), expected_revision=draft.revision, actor_id="test-admin"
    )
    with pytest.raises(EntityRegistryPublishBlocked) as caught:
        publish(service, [confirmed], pending.release.release_id, "confirmed")
    assert {item.code for item in caught.value.validation.blocking_issues} == {
        "ASSOCIATION_VALIDATOR_UNAVAILABLE"
    }


def test_discovery_uses_declared_namespaces_and_never_approves_or_persists():
    service = _service()
    service.associations_enabled = True
    runtime = AssociationRuntime(service, contracts)
    candidates = runtime.discover()
    assert len(candidates) == 1
    assert candidates[0].state == "candidate"
    assert candidates[0].result_relation.source_fields == ("tenant", "id")
    assert service.list_associations() == ()
    source, target = contracts()
    wrong = target.model_copy(
        update={
            "input_keys": (
                AssociationKeyContract(namespace="different.id", fields=("tenant", "id")),
            )
        }
    )
    assert AssociationRuntime(service, lambda: (source, wrong)).discover() == ()


def test_catalog_distinguishes_saved_definition_from_active_version():
    service = _service()
    service.associations_enabled = True
    runtime = AssociationRuntime(service, contracts)
    service.association_validator = runtime.validate
    draft = service.save_association(definition(), expected_revision=None, actor_id="test-admin")
    assert runtime.catalog().associations[0].publication == "draft"
    publish(service, [draft])
    assert runtime.catalog().associations[0].publication == "published"
    service.save_association(
        definition().model_copy(update={"state": "disabled"}),
        expected_revision=1,
        actor_id="test-admin",
    )
    item = runtime.catalog().associations[0]
    assert item.publication == "changed" and item.active_definition.state == "confirmed"
    assert service.preview_publication().changed_association_ids == ("procurement.relation",)


def test_old_publication_client_cannot_drop_new_associations():
    service = _service()
    service.associations_enabled = True
    runtime = AssociationRuntime(service, contracts)
    service.association_validator = runtime.validate
    draft = service.save_association(definition(), expected_revision=None, actor_id="test-admin")
    with pytest.raises(EntityRegistryConflict):
        publish(service, [])
    publish(service, [draft])
    service.associations_enabled = False
    assert runtime.result_relations() == ()
    with pytest.raises(EntityRegistryConflict):
        publish(service, [])


def test_entity_added_between_preview_and_publication_cannot_be_silently_omitted(monkeypatch):
    from app.tests.test_entity_registry_service import _change

    service = _service()
    service.associations_enabled = True
    service.association_validator = AssociationRuntime(service, contracts).validate
    draft = service.save_association(definition(), expected_revision=None, actor_id="admin")
    original = service._store.publish_and_activate

    def concurrent_write(**kwargs):
        service.create_draft(_change("new-product"), actor_id="other-admin")
        return original(**kwargs)

    monkeypatch.setattr(service._store, "publish_and_activate", concurrent_write)
    with pytest.raises(EntityRegistryConflict):
        publish(service, [draft])
    assert service.runtime_state() is None
