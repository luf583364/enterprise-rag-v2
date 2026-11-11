"""Content warnings are scoped metadata, never an automatic publication mutation."""

import pytest

from app.application.knowledge_base.knowledge_base_operations_service import (
    KnowledgeBaseDocumentCatalog,
)
from app.domain.knowledge_base.documents import DocumentRevision, KnowledgeBaseDocument
from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError
from app.domain.knowledge_base.registry import KnowledgeBase
from app.tests.test_knowledge_base_publish_workflow import (
    ADMIN_AUTHORIZATION,
    LATER,
    NOW,
    _PublishHarness,
    _ReleaseReader,
    _content,
)


def catalog_service():
    base = _content(1)
    item = base.manifest[0]
    items = tuple(
        item.model_copy(
            update={
                "document_id": f"doc-{n}",
                "revision_id": f"revision-{n}",
                "display_name": "same-name.pdf",
                "content_hash": ("b" if n == 4 else "a") * 64,
                "enabled": n != 3,
            }
        )
        for n in range(1, 5)
    )
    content = type(base).model_validate(
        {
            **base.model_dump(mode="json"),
            "manifest": [item.model_dump(mode="json") for item in items],
        }
    )
    service = _PublishHarness(
        knowledge_base=KnowledgeBase(kb_id="kb-a", name="Synthetic", collection_name="synthetic"),
        content=content,
        active_release=None,
    )
    service._releases = _ReleaseReader(
        (content,),
        revisions=tuple(
            DocumentRevision(
                revision_id=i.revision_id,
                document_id=i.document_id,
                kb_id="kb-a",
                revision_number=i.revision_number,
                content_hash=i.content_hash,
                byte_size=1,
                media_type="application/pdf",
                storage_ref="synthetic/unused",
                created_at=NOW,
                retain_until=LATER,
            )
            for i in items
        ),
        documents=tuple(
            KnowledgeBaseDocument(document_id=i.document_id, kb_id="kb-a", created_at=NOW)
            for i in items
        ),
    )
    return service


def test_catalog_warns_about_same_content_even_when_names_match_other_content():
    service = catalog_service()
    catalog = service.get_document_catalog("kb-a", actor_id="admin-1", role=ADMIN_AUTHORIZATION)
    assert catalog.duplicate_content_groups == (("doc-1", "doc-2", "doc-3"),)
    assert catalog.active_release_id is None
    assert all(item.status == "pending_activation" for item in catalog.documents)
    assert [item.enabled for item in catalog.documents] == [True, True, False, True]
    assert not service.calls
    assert "storage_ref" not in catalog.model_dump_json()
    old_wire = catalog.model_dump(mode="json", exclude={"duplicate_content_groups"})
    assert KnowledgeBaseDocumentCatalog.model_validate(old_wire).duplicate_content_groups == ()


def test_catalog_does_not_emit_warning_metadata_for_foreign_revision_bindings():
    service = catalog_service()
    revision = service._releases.revisions["revision-1"]
    service._releases.revisions["revision-1"] = revision.model_copy(update={"kb_id": "foreign"})
    with pytest.raises(KnowledgeBaseOperationsError):
        service.get_document_catalog("kb-a", actor_id="admin-1", role=ADMIN_AUTHORIZATION)
