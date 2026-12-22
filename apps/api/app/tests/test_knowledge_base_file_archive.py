"""Isolated HTTP, migration and release admission checks for file archives."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.api import admin, documents
from app.domain.identity.models import UserStatus
from app.infrastructure.persistence.sqlite_authorized_knowledge_base_snapshot_source import (
    SqliteAuthorizedKnowledgeBaseSnapshotSource,
)
from app.infrastructure.persistence.sqlite_knowledge_base_purge import (
    PurgeBlocked,
    SqliteKnowledgeBasePurge,
)
from app.tests.test_knowledge_base_change_service import NOW, _activate_release_v1, _add, _runtime
from app.tests.test_resource_authorization_v2_migration import _alembic_config


def test_archive_routes_scope_and_confirmation(tmp_path):
    rt = _runtime(tmp_path)
    doc = _add(rt, key="file").change.document_id
    container = SimpleNamespace(
        knowledge_base_release_pipeline_enabled=True,
        jobs={},
        kb_registry=rt.registry,
        knowledge_base_change_service=rt.service,
        knowledge_base_change_store=rt.store,
        knowledge_base_purge=SqliteKnowledgeBasePurge(rt.sessions, rt.blobs, None, None),
    )
    principal = SimpleNamespace(user_id="admin")
    authorization = SimpleNamespace(user_status=UserStatus.ACTIVE, has_capability=lambda _: True)
    identity = SimpleNamespace(authorization=SimpleNamespace(resolve=lambda _: authorization))
    app = FastAPI()
    for module in (admin, documents):
        app.include_router(module.router)
        app.dependency_overrides[module.router.dependencies[0].dependency] = lambda: True
        app.dependency_overrides[module.get_container] = lambda: container
    app.dependency_overrides[admin.require_api_key] = lambda: principal
    app.dependency_overrides[documents.optional_authenticated_or_api_key] = lambda: principal
    app.dependency_overrides[documents.get_identity_service] = lambda: identity
    client = TestClient(app)
    base = f"/api/admin/kb/kb-1/files/{doc}"
    listing = "/api/knowledge-bases/kb-1/deleted-files"
    restore = f"/api/knowledge-bases/kb-1/files/{doc}/restore"
    container.knowledge_base_release_pipeline_enabled = False
    assert client.post(base + "/archive").status_code == 409
    container.knowledge_base_release_pipeline_enabled = True
    assert client.post(base.replace("kb-1", "kb-2") + "/archive").status_code == 404
    assert client.post(base + "/archive").status_code == 200
    authorization.has_capability = lambda cap: cap == "knowledge.kb.manage"
    assert client.get(listing).status_code == 403
    authorization.has_capability = lambda _: True
    (archived,) = client.get(listing).json()
    assert archived["document_id"] == doc
    source = {"source_content_version_id": archived["source_content_version_id"]}
    assert client.post(base + "/purge", json=source).status_code == 422
    assert client.post(base + "/purge", json=dict(source, confirm_name="wrong")).status_code == 409
    assert client.post(restore, params=source).json()["status"] == "succeeded"
    assert client.get(listing).json() == []
    assert client.post(base + "/archive").status_code == 200
    (archived,) = client.get(listing).json()
    new = {"source_content_version_id": archived["source_content_version_id"]}
    request = dict(new, confirm_name=archived["display_name"])
    assert client.post(restore, params=source).status_code >= 400
    with patch(
        "app.infrastructure.persistence.sqlite_knowledge_base_purge.datetime", wraps=datetime
    ) as clock:
        clock.now.return_value = NOW + timedelta(days=370)
        assert client.post(base + "/purge", json=request).status_code == 200
    assert client.get(listing).json() == []
    assert client.post(restore, params=new).status_code >= 400


def test_disabled_document_is_excluded_before_republish_and_active_release_prevents_purge(tmp_path):
    rt = _runtime(tmp_path)
    kb = "kb-release"
    _activate_release_v1(rt, kb)
    snapshots = SqliteAuthorizedKnowledgeBaseSnapshotSource(rt.sessions)
    (record,) = snapshots.read_authorized_release_records((kb,))
    doc = record.content_version.manifest[0].document_id
    for enabled in (False, True):
        rt.service.set_document_enabled(kb, doc, idempotency_key=str(enabled), enabled=enabled)
        (current,) = snapshots.read_authorized_release_records((kb,))
        assert current.tombstoned_manifest_documents == (() if enabled else (doc,))
        assert rt.store.inspect_document_admission_state(kb, doc).document_status == (
            "active" if enabled else "disabled"
        )
    rt.service.delete_document(kb, doc, idempotency_key="archive")
    (archived,) = rt.service.list_deleted_files(kb, offset=0, limit=20)
    with pytest.raises(PurgeBlocked, match="当前发布"):
        SqliteKnowledgeBasePurge(rt.sessions, rt.blobs, None, None).purge_file(
            kb, doc, archived.source_content_version_id, archived.display_name, "admin"
        )


def test_reuploaded_identical_content_is_not_overwritten_or_removed(tmp_path):
    rt = _runtime(tmp_path)
    doc = _add(rt, key="first").change.document_id
    rt.service.delete_document("kb-1", doc, idempotency_key="archive")
    archived = rt.store.get_deleted_file("kb-1", doc)
    copy = _add(rt, key="second").change.document_id
    assert copy != doc
    job = rt.service.restore_document(
        "kb-1",
        doc,
        source_content_version_id=archived.source_content_version_id,
        idempotency_key="restore",
    )
    assert job.error.code == "KNOWLEDGE_BASE_DUPLICATE_CONTENT"
    cleanup = SqliteKnowledgeBasePurge(rt.sessions, rt.blobs, None, None)
    with patch(
        "app.infrastructure.persistence.sqlite_knowledge_base_purge.datetime", wraps=datetime
    ) as clock:
        clock.now.return_value = NOW + timedelta(days=370)
        with pytest.raises(PurgeBlocked, match="同一原件"):
            cleanup.purge_file(
                "kb-1", doc, archived.source_content_version_id, archived.display_name, "admin"
            )
    assert rt.store.get_deleted_file("kb-1", doc) == archived
    assert rt.store.inspect_document_admission_state("kb-1", copy).document_status == "active"


def test_purge_rejects_mismatched_file_before_irreversible_reservation(tmp_path):
    from app.infrastructure.storage.file_store import RevisionBlobIntegrityError

    rt = _runtime(tmp_path)
    doc = _add(rt, key="doc", content=b"approved").change.document_id
    rt.service.delete_document("kb-1", doc, idempotency_key="archive")
    archived = rt.store.get_deleted_file("kb-1", doc)
    original = rt.blobs.save_revision_blob("kb-1", b"approved").path
    original.write_bytes(b"not the approved bytes")
    cleanup = SqliteKnowledgeBasePurge(rt.sessions, rt.blobs, None, None)
    with patch(
        "app.infrastructure.persistence.sqlite_knowledge_base_purge.datetime", wraps=datetime
    ) as clock:
        clock.now.return_value = NOW + timedelta(days=370)
        with pytest.raises(RevisionBlobIntegrityError):
            cleanup.purge_file(
                "kb-1", doc, archived.source_content_version_id, archived.display_name, "admin"
            )
    assert original.exists()
    assert rt.store.get_deleted_file("kb-1", doc) == archived


def test_file_purge_receipt_migration(tmp_path):
    path = tmp_path / "migration.db"
    config = _alembic_config(path)
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    try:
        command.upgrade(config, "20261217_0065")
        assert inspect(engine).has_table("knowledge_base_file_purges")
        command.downgrade(config, "20261216_0064")
        assert not inspect(engine).has_table("knowledge_base_file_purges")
    finally:
        engine.dispose()
