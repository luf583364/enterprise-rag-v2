from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.auth import require_authenticated_or_api_key
from app.api.chat_attachment_assets import router, service as api_service
from app.application.conversation.chat_attachment_catalog_service import (
    ChatAttachmentCatalogService,
)
from app.application.conversation.chat_attachment_job_service import ChatAttachmentJobService
from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.core.flags import require_flag
from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentRecord
from app.infrastructure.persistence.db import Base, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (
    SqliteChatAttachmentCatalog,
)
from app.infrastructure.persistence.sqlite_chat_attachment_job_store import (
    SqliteChatAttachmentJobStore,
)
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.persistence.tables import (
    ChatAttachmentCatalogRow,
    SessionRow,
    UserActivityRow,
)
from app.infrastructure.storage.catalog_chat_attachment_store import CatalogChatAttachmentStore
from app.schemas.chat_attachment_catalog import CatalogQuery
from app.tests.test_chat_attachments_v1 import _FakeRouter


@pytest.fixture
def rig(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'catalog.db').as_posix()}")
    Base.metadata.create_all(engine)
    sessions = make_session_factory(engine)
    with sessions() as db:
        for actor, sid in (("a", "a1"), ("a", "a2"), ("b", "b1"), ("b", "b2")):
            db.add(
                SessionRow(session_id=sid, session_type="dialogue", owner_actor_id=actor, title=sid)
            )
        db.commit()
    catalog = SqliteChatAttachmentCatalog(sessions)
    store = CatalogChatAttachmentStore(catalog, tmp_path / "files")
    yield SimpleNamespace(
        sessions=sessions,
        catalog=catalog,
        store=store,
        service=ChatAttachmentCatalogService(catalog, store),
        root=tmp_path / "files",
    )
    engine.dispose()


def save(rig, *, actor="a", sid="a1", name="note.txt"):
    record = ChatAttachmentRecord(
        f"att_{uuid4().hex}",
        actor,
        sid,
        name,
        "text/plain",
        5,
        "document",
        False,
        "2026-09-08T00:00:00+00:00",
    )
    rig.store.save(
        record,
        original=b"hello",
        suffix=".txt",
        extracted_text="hello",
        analysis_manifest_json="{}",
    )
    return record


def test_owned_pagination_filter_and_cursor_binding(rig):
    records = [save(rig, sid=sid, name="a%_note.txt") for sid in ("a1", "a2", "a1")]
    save(rig, actor="b", sid="b1")
    first = rig.service.listing("a", CatalogQuery(limit=2, q="%_"))
    second = rig.service.listing("a", CatalogQuery(limit=2, q="%_", cursor=first.next_cursor))
    assert len(first.items) == 2 and len(second.items) == 1
    assert len({x.attachment_ref for x in first.items + second.items}) == 3
    assert len(rig.service.listing("a", CatalogQuery(session_id="a2")).items) == 1
    with pytest.raises(ValueError):
        rig.service.listing("b", CatalogQuery(cursor=first.next_cursor))
    with pytest.raises(ChatAttachmentNotFound):
        rig.service.listing("b", CatalogQuery(session_id="a1"))
    with pytest.raises(ChatAttachmentNotFound):
        rig.service.get(records[0].attachment_ref, "b")
    assert not rig.service.listing("a", CatalogQuery(created_to="2026-09-08T00:00:00Z")).items


def test_delete_failure_revokes_legacy_tools_and_retries(rig, monkeypatch):
    record = save(rig)
    original = rig.store.blobs.delete
    monkeypatch.setattr(
        rig.store.blobs, "delete", lambda ref: (_ for _ in ()).throw(OSError("offline"))
    )
    assert not rig.service.delete(record.attachment_ref, "a")
    assert not rig.service.listing("a", CatalogQuery()).items
    rig.store.allow_legacy = True
    with pytest.raises(ChatAttachmentNotFound):
        rig.store.read_owned(record.attachment_ref, actor_id="a", session_id="a1")
    assert rig.catalog.pending()[0].state == "delete_pending"
    monkeypatch.setattr(rig.store.blobs, "delete", original)
    assert rig.service.delete(record.attachment_ref, "a")
    assert rig.service.delete(record.attachment_ref, "a")
    assert not (rig.root / record.attachment_ref).exists()
    with pytest.raises(ChatAttachmentNotFound):
        rig.service.delete(record.attachment_ref, "b")
    assert rig.catalog.import_legacy(record, sha256(b"hello").hexdigest()) == "existing"
    assert rig.catalog.get(record.attachment_ref, "a").state == "deleted"


def test_session_transaction_retains_cleanup_and_revokes(rig):
    first, second = save(rig), save(rig, sid="a2")
    SqliteSessionMessageStore(rig.sessions).delete_session(session_id="a1", actor_id="a")
    assert [x.attachment_ref for x in rig.service.listing("a", CatalogQuery()).items] == [
        second.attachment_ref
    ]
    with pytest.raises(ChatAttachmentNotFound):
        rig.store.read_owned_original(first.attachment_ref, actor_id="a", session_id="a1")
    assert rig.store.delete_session_owned(actor_id="a", session_id="a1") == 1
    assert not (rig.root / first.attachment_ref).exists()


def test_missing_derived_text_downloads_original_and_missing_original_is_unavailable(rig):
    record = save(rig)
    (rig.root / record.attachment_ref / "content.txt").unlink()
    assert rig.service.content(record.attachment_ref, "a")[1] == b"hello"
    (rig.root / record.attachment_ref / "original.txt").unlink()
    with pytest.raises(ChatAttachmentNotFound):
        rig.service.content(record.attachment_ref, "a")
    assert rig.service.get(record.attachment_ref, "a").state == "unavailable"
    assert rig.service.delete(record.attachment_ref, "a")


@pytest.mark.parametrize("cancel", [False, True])
def test_async_publication_and_cancel_never_expose_staging(rig, monkeypatch, cancel):
    attachments = ChatAttachmentService(store=rig.store, parser_router=_FakeRouter())
    jobs = SqliteChatAttachmentJobStore(rig.sessions, catalog_required=True)
    runner = ChatAttachmentJobService(store=jobs, attachments=attachments)
    data = b"\x89PNG\r\n\x1a\nfixture"
    job, _ = runner.create_job(
        actor_id="a",
        session_id="a1",
        client_correlation_id="one",
        file_name="制度截图.png",
        content_type="image/png",
        data=data,
    )
    original = attachments.upload

    def upload(**kwargs):
        record = original(**kwargs)
        assert not rig.service.listing("a", CatalogQuery()).items
        with pytest.raises(ChatAttachmentNotFound):
            rig.store.read_owned(record.attachment_ref, actor_id="a", session_id="a1")
        if cancel:
            runner.cancel_job(job.job_id, actor_id="a", session_id="a1")
        return record

    monkeypatch.setattr(attachments, "upload", upload)
    runner.process_job(job.job_id, actor_id="a", session_id="a1", data=data)
    terminal = jobs.get_owned(job.job_id, actor_id="a", session_id="a1")
    assert terminal.status == ("failed" if cancel else "ready")
    assert len(rig.service.listing("a", CatalogQuery()).items) == (0 if cancel else 1)
    if not cancel:
        jobs.prune_expired(now=(datetime.now(UTC) + timedelta(days=2)).isoformat())
        assert len(rig.service.listing("a", CatalogQuery()).items) == 1


@pytest.mark.parametrize("deletion_point", ["original.txt", "metadata.json"])
def test_session_delete_during_file_write_cannot_publish(rig, monkeypatch, deletion_point):
    original = rig.store.blobs.write

    def write(ref, name, data):
        original(ref, name, data)
        if name == deletion_point:
            SqliteSessionMessageStore(rig.sessions).delete_session(session_id="a1", actor_id="a")

    monkeypatch.setattr(rig.store.blobs, "write", write)
    with pytest.raises(ChatAttachmentNotFound):
        save(rig)
    with rig.sessions() as db:
        row = db.scalar(select(ChatAttachmentCatalogRow))
        assert row.state == "deleted"
    assert not rig.store.blobs.refs()


def test_backfill_owned_idempotent_conflict_and_orphan(rig):
    record = save(rig)
    assert rig.catalog.import_legacy(record, sha256(b"hello").hexdigest()) == "existing"
    with pytest.raises(ValueError):
        rig.catalog.import_legacy(record, "f" * 64)
    with pytest.raises(ChatAttachmentNotFound):
        rig.catalog.import_legacy(replace(record, session_id="missing"), "f" * 64)


def test_http_safe_shapes_auth_delete_and_errors(rig, monkeypatch):
    record = save(rig)
    app = FastAPI()
    app.include_router(router)
    actor = SimpleNamespace(user_id="a")
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: actor
    app.dependency_overrides[require_flag("chat_attachment_catalog")] = lambda: None
    app.dependency_overrides[api_service] = lambda: rig.service
    with TestClient(app) as client:
        page = client.get("/api/chat/attachment-assets").json()
        assert page["schema_version"] == "chat-attachment-catalog.v1"
        assert set(page["items"][0]) == {
            "attachment_ref",
            "file_name",
            "content_type",
            "source_type",
            "size_bytes",
            "created_at",
            "source_session_id",
            "source_session_title",
            "status",
        }
        url = f"/api/chat/attachment-assets/{record.attachment_ref}"
        response = client.get(url + "/content?disposition=inline")
        assert response.content == b"hello" and response.headers["cache-control"] == "no-store"
        with monkeypatch.context() as failed_provider:
            failed_provider.setattr(
                rig.store.blobs,
                "read",
                lambda *args: (_ for _ in ()).throw(OSError("private provider path")),
            )
            failure = client.get(url + "/content")
            assert failure.status_code == 503 and "private" not in failure.text
        assert rig.service.get(record.attachment_ref, "a").state == "ready"
        assert client.get("/api/chat/attachment-assets?cursor=garbage").status_code == 422
        actor.user_id = "b"
        for method, suffix in (("get", ""), ("get", "/content"), ("delete", "")):
            assert getattr(client, method)(url + suffix).status_code == 404
        actor.user_id = "a"
        assert client.delete(url).status_code == 204
        assert client.get(url + "/content").status_code == 404
        del app.dependency_overrides[require_flag("chat_attachment_catalog")]
        from app.core.config import get_settings

        app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
            flags=SimpleNamespace(chat_attachment_catalog=False)
        )
        assert client.get("/api/chat/attachment-assets/capability").json()["enabled"] is False
        assert client.get("/api/chat/attachment-assets").status_code == 503
    with rig.sessions() as db:
        assert "ATTACHMENT_PREVIEW" in set(db.scalars(select(UserActivityRow.action)))


def test_provider_paths_reject_traversal(rig):
    with pytest.raises(ChatAttachmentNotFound):
        rig.store.blobs.read("../foreign", "metadata.json")
    with pytest.raises(ChatAttachmentNotFound):
        rig.store.blobs.read("att_" + "a" * 32, "../../secret")


@pytest.mark.parametrize("memory", [False, True])
def test_file_and_memory_provider_contract(rig, memory):
    class Objects:
        def __init__(self):
            self.data = {}

        def create(self, ref):
            self.data[ref] = {}

        def read(self, ref, name):
            return self.data[ref][name]

        def write(self, ref, name, value):
            self.data[ref][name] = value

        def delete(self, ref):
            self.data.pop(ref, None)

        def refs(self):
            return list(self.data)

    class Indexes:
        def __init__(self):
            self.data = {}

        def read(self, ref):
            return self.data[ref]

        def write(self, ref, value):
            self.data[ref] = value

        def delete(self, ref):
            self.data.pop(ref, None)

    if memory:
        rig.store = CatalogChatAttachmentStore(rig.catalog, blobs=Objects(), indexes=Indexes())
    record = save(rig)
    rig.store.indexes.write(record.attachment_ref, b"derived-index")
    assert rig.store.indexes.read(record.attachment_ref) == b"derived-index"
    assert (
        rig.store.read_owned_original(record.attachment_ref, actor_id="a", session_id="a1")[1]
        == b"hello"
    )
    rig.store.delete_owned(record.attachment_ref, actor_id="a", session_id="a1")
    rig.store.delete_owned(record.attachment_ref, actor_id="a", session_id="a1")
    assert rig.catalog.get(record.attachment_ref, "a").state == "deleted"


def test_expired_staging_cleanup_and_live_writer_protection(rig):
    record = ChatAttachmentRecord(
        "att_" + "a" * 32,
        "a",
        "a1",
        "note.txt",
        "text/plain",
        5,
        "document",
        False,
        datetime.now(UTC).isoformat(),
    )
    rig.catalog.reserve(record, sha256(b"hello").hexdigest(), None)
    assert rig.catalog.recover_staging() == 0
    rig.catalog.revoke(record.attachment_ref, "a")
    assert not rig.store.cleanup(record.attachment_ref)
    rig.catalog.writer_finished(record.attachment_ref)
    assert rig.store.cleanup(record.attachment_ref)
    expired = replace(record, attachment_ref="att_" + "b" * 32)
    rig.catalog.reserve(expired, sha256(b"hello").hexdigest(), None)
    with rig.sessions.begin() as db:
        db.get(
            ChatAttachmentCatalogRow, expired.attachment_ref
        ).cleanup_after = "2000-01-01T00:00:00+00:00"
    assert rig.catalog.recover_staging() == 1
    assert rig.store.cleanup(expired.attachment_ref)


def test_retained_catalog_marker_blocks_permanent_account_purge():
    from app.application.access.identity_service import PurgeBlocked
    from app.tests.test_user_account_lifecycle import _create_user, _service_bundle

    identity, sessions = _service_bundle()
    actor, user = _create_user(identity)
    identity.archive_user(actor=actor, user_id=user.user_id, reason="attachment fixture")
    with sessions.begin() as db:
        db.add(
            ChatAttachmentCatalogRow(
                attachment_ref="att_" + "f" * 32,
                actor_id=user.user_id,
                source_session_id="deleted-session",
                file_name="",
                content_type="text/plain",
                source_type="document",
                size_bytes=0,
                content_truncated=False,
                created_at="",
                updated_at="",
                content_sha256="",
                state="deleted",
            )
        )
    eligibility = identity.check_purge_eligibility(actor=actor, user_id=user.user_id)
    assert next(b.count for b in eligibility.blockers if b.code == "HAS_CURRENT_OWNERSHIP") == 1
    with pytest.raises(PurgeBlocked):
        identity.purge_user(
            actor=actor,
            user_id=user.user_id,
            username_confirmation=user.username,
            reason="must retain marker",
        )
