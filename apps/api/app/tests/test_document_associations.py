"""Synthetic published documents: exact scopes, drift, identity and independent access."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from app.application.data_services.association_runtime import AssociationRuntime
from app.application.data_services.document_associations import DocumentAssociationService
from app.application.data_services.published_product_registry import PublishedProductRegistry
from app.domain.entity_registry.associations import DocumentEntityScope
from app.tests.test_entity_registry_service import _service, _change


def fixture():
    registry = _service()
    registry.associations_enabled = True
    registry.create_draft(_change("product"), actor_id="test-admin")
    item = NS(
        document_id="manual",
        revision_id="revision",
        content_hash="a" * 64,
        enabled=True,
        display_name="合成手册",
        status="active",
    )
    release = NS(
        release_id="release",
        status="ready",
        content_version_id="content",
        document_index_version_id="index",
    )
    content = NS(manifest=(item,), content_version_id="content", manifest_hash="manifest")
    versions = NS(
        get_active_release=Mock(return_value=release),
        get_content_version=Mock(return_value=content),
    )
    metadata = {
        "kb_id": "kb",
        "document_id": "manual",
        "revision_id": "revision",
        "revision_content_hash": "a" * 64,
        "content_version_id": "content",
        "content_manifest_hash": "manifest",
        "enabled": True,
    }
    records = [
        NS(text="PP 产品说明", metadata=metadata | {"source_span": "b1"}),
        NS(text="OTHER 另一种产品", metadata=metadata | {"source_span": "b2"}),
    ]
    operations = NS(
        get_document_catalog=Mock(return_value=NS(documents=(item,), active_release_id="release"))
    )
    service = DocumentAssociationService(
        registry=registry,
        versions=versions,
        operations=operations,
        artifacts=NS(
            resolve_document_index_artifact=Mock(
                return_value=(
                    NS(kb_id="kb", content_version_id="content", document_ids=("manual",)),
                    "local-index",
                )
            )
        ),
        vector_store=NS(list_by_file=Mock(return_value=records)),
        document_available=lambda *_: True,
    )
    scope = DocumentEntityScope(
        entity_id="product",
        kb_id="kb",
        document_id="manual",
        revision_id="revision",
        release_id="release",
        content_hash="a" * 64,
        source_spans=("b1",),
        heading="PP",
    )
    return registry, service, scope, versions


def test_document_candidate_preview_access_and_scope_survive_publication_without_yaml():
    registry, documents, scope, _ = fixture()
    actor = NS(actor_id="admin")
    preview = documents.preview("kb", "manual", actor=actor)
    assert preview.chunks[0].candidate_entity_ids == ("product",)
    assert preview.chunks[1].candidate_entity_ids == ()
    definition = documents.draft(scope, basis="人工核对合成产品章节").model_copy(
        update={"state": "confirmed"}
    )
    runtime = AssociationRuntime(
        registry,
        lambda: (),
        document_validator=documents.validate,
        document_current_validator=documents.validate_current,
    )
    registry.association_validator = runtime.validate
    saved = registry.save_association(definition, expected_revision=None, actor_id="admin")
    adapter = PublishedProductRegistry(
        registry, runtime, source_id="source-sales", logical_field_ref="sales.product_code"
    )
    with pytest.raises(ValueError, match="PRODUCT_BINDING_MISSING"):
        adapter.resolve_source_exact("PP")
    registry.publish(
        expected_draft_revisions={"product": 1},
        expected_association_revisions={definition.association_id: saved.revision},
        expected_active_release_id=None,
        idempotency_key="publish",
        actor_id="admin",
    )
    documents.vector_store.list_by_file.reset_mock()
    identity = adapter.resolve_source_exact("PP")
    documents.vector_store.list_by_file.assert_not_called()
    assert identity.section_binding.source_spans == ("b1",)
    assert identity.section_binding.revision_id == "revision"
    with pytest.raises(ValueError, match="PRODUCT_BINDING_MISSING"):
        adapter.resolve_source_exact("OTHER")


def test_changed_document_missing_span_and_denied_preview_never_become_valid():
    _, documents, scope, versions = fixture()
    candidate = documents.draft(scope, basis="synthetic")
    missing = candidate.model_copy(
        update={"document_scope": scope.model_copy(update={"source_spans": ("missing",)})}
    )
    assert documents.validate(missing) == ("ASSOCIATION_CONTENT_SCOPE_MISSING",)
    versions.get_active_release.return_value = NS(
        release_id="new-release", status="ready", content_version_id="content"
    )
    assert documents.validate(candidate) == ("ASSOCIATION_DOCUMENT_VERSION_CHANGED",)
    assert documents.validate_current(candidate) == ("ASSOCIATION_DOCUMENT_VERSION_CHANGED",)
    documents.operations.get_document_catalog.side_effect = PermissionError("denied")
    documents.vector_store.list_by_file.reset_mock()
    with pytest.raises(PermissionError):
        documents.preview("kb", "manual", actor=NS(actor_id="unauthorized"))
    documents.vector_store.list_by_file.assert_not_called()


def test_published_entity_with_canonical_alias_and_separate_sections_resolves():
    from app.domain.entity_registry.models import EntityAlias

    registry, documents, scope, _ = fixture()
    # Quick-add deliberately includes the canonical name in the entity aliases.
    entity = registry.list_drafts()[0]
    entity = entity.model_copy(
        update={
            "canonical_name": "PP",
            "aliases": (EntityAlias(value="PP"), EntityAlias(value="P-P")),
        }
    )
    definitions = tuple(
        documents.draft(
            scope.model_copy(update={"heading": heading, "source_spans": (span,)}), basis="reviewed"
        ).model_copy(update={"state": "confirmed"})
        for heading, span in (("用途", "b1"), ("参数", "b2"))
    )
    snapshot = NS(entities=(entity,), associations=tuple(NS(definition=d) for d in definitions))
    adapter = PublishedProductRegistry(
        NS(active_snapshot=lambda: snapshot),
        NS(validate=lambda *args, **kwargs: ()),
        source_id="source-sales",
        logical_field_ref="sales.product_code",
    )
    identity = adapter.resolve_source_exact("PP")
    assert identity.aliases == []
    assert identity.section_binding.source_spans == ("b1", "b2")
    assert adapter.resolve("PP").status == "resolved"


def test_one_entity_can_use_multiple_published_documents_without_duplicate_identity():
    registry, documents, scope, _ = fixture()
    definitions = tuple(
        documents.draft(
            scope.model_copy(update={"document_id": document, "kb_id": kb}), basis="reviewed"
        ).model_copy(update={"state": "confirmed"})
        for document, kb in (("manual", "kb"), ("bulletin", "kb"), ("reference", "kb-other"))
    )
    snapshot = NS(
        entities=registry.list_drafts(), associations=tuple(NS(definition=d) for d in definitions)
    )
    adapter = PublishedProductRegistry(
        NS(active_snapshot=lambda: snapshot),
        NS(validate=lambda *args, **kwargs: ()),
        source_id="source-sales",
        logical_field_ref="sales.product_code",
    )
    identity = adapter.resolve_source_exact("PP")
    assert identity.section_binding is None
    assert len(identity.content_scopes) == 3
    assert identity.knowledge_base_ids == ("kb", "kb-other")
    assert all(section.source_spans == ("b1",) for section in identity.sections)


def test_stale_section_does_not_silently_produce_partial_identity_or_block_other_products():
    registry, documents, scope, _ = fixture()
    entity = registry.list_drafts()[0]
    other = entity.model_copy(
        update={
            "entity_id": "other",
            "canonical_name": "设备乙",
            "aliases": (),
            "source_bindings": tuple(
                binding.model_copy(update={"match_value": "OTHER"})
                for binding in entity.source_bindings
            ),
        }
    )
    valid = documents.draft(scope, basis="reviewed").model_copy(update={"state": "confirmed"})
    stale = documents.draft(
        scope.model_copy(update={"heading": "旧章节"}), basis="reviewed"
    ).model_copy(update={"state": "confirmed"})
    independent = documents.draft(
        scope.model_copy(update={"entity_id": "other"}), basis="reviewed"
    ).model_copy(update={"state": "confirmed"})
    snapshot = NS(
        entities=(entity, other),
        associations=tuple(NS(definition=d) for d in (valid, stale, independent)),
    )
    adapter = PublishedProductRegistry(
        NS(active_snapshot=lambda: snapshot),
        NS(
            validate=lambda d, **kwargs: (
                ("ASSOCIATION_DOCUMENT_VERSION_CHANGED",) if d == stale else ()
            )
        ),
        source_id="source-sales",
        logical_field_ref="sales.product_code",
    )
    with pytest.raises(ValueError, match="PRODUCT_CONTENT_SCOPE_INVALID"):
        adapter.resolve_source_exact("PP")
    assert adapter.resolve("PP").status == "not_enabled"
    assert adapter.by_master_id(entity.entity_id) is None
    assert adapter.resolve_source_exact("OTHER").product_master_id == "other"


def test_similar_names_are_ambiguous_but_exact_source_ids_remain_distinct():
    registry, documents, scope, _ = fixture()
    prototype = registry.list_drafts()[0]
    entities = tuple(
        prototype.model_copy(
            update={
                "entity_id": key,
                "canonical_name": name,
                "aliases": (),
                "source_bindings": tuple(
                    binding.model_copy(update={"match_value": key})
                    for binding in prototype.source_bindings
                ),
            }
        )
        for key, name in (("AB-12", "型号 A-B"), ("AB12", "型号 AB"))
    )
    definitions = tuple(
        documents.draft(
            scope.model_copy(update={"entity_id": entity.entity_id}), basis="reviewed"
        ).model_copy(update={"state": "confirmed"})
        for entity in entities
    )
    snapshot = NS(entities=entities, associations=tuple(NS(definition=d) for d in definitions))
    adapter = PublishedProductRegistry(
        NS(active_snapshot=lambda: snapshot),
        NS(validate=lambda *args, **kwargs: ()),
        source_id="source-sales",
        logical_field_ref="sales.product_code",
    )
    result = adapter.resolve("型号 AB 的性能")
    assert result.status == "ambiguous" and result.identity is None
    assert set(result.candidate_ids) == {"AB-12", "AB12"}
    assert adapter.resolve_source_exact("AB-12").product_master_id == "AB-12"
    assert adapter.resolve_source_exact("AB12").product_master_id == "AB12"
    assert adapter.resolve("无关任务").status == "not_found"
