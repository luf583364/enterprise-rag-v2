"""Owned originals survive authorization waits without becoming parsed evidence."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentRecord
from app.infrastructure.persistence import sqlite_chat_attachment_catalog as catalog_module
from app.infrastructure.persistence.db import make_engine
from app.infrastructure.persistence.sqlite_chat_attachment_job_store import (
    SqliteChatAttachmentJobStore,
)
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.tests.test_chat_attachment_catalog_v1 import rig as shared_rig
from app.tests.test_chat_attachment_jobs_v1 import _record as job_record
from app.tests.test_network_policy import state as network_state

rig = shared_rig


def record():
    return ChatAttachmentRecord(
        f"att_{uuid4().hex}",
        "a",
        "a1",
        "raw.txt",
        "text/plain",
        5,
        "document",
        False,
        datetime.now(UTC).isoformat(),
    )


def uploaded(rig):
    original = record()
    rig.store.save_original(original, original=b"hello", suffix=".txt")
    return original


def read(rig, ref, **changes):
    return rig.store.read_owned_uploaded_original(
        ref, **dict(actor_id="a", session_id="a1") | changes
    )


def complete(rig, original, **changes):
    rig.store.complete_uploaded(
        original, extracted_text="Parsed text", analysis_manifest_json='{"ready":true}', **changes
    )


def test_uploaded_is_stable_owned_original_without_ready_content_or_writer_lease(rig, monkeypatch):
    original = uploaded(rig)
    item = rig.catalog.get(original.attachment_ref, "a")
    assert item.state == "uploaded" and item.content_sha256 == sha256(b"hello").hexdigest()
    assert read(rig, original.attachment_ref) == (original, b"hello")
    assert rig.store.list_owned(actor_id="a", session_id="a1") == []
    assert rig.catalog.list_entries("a", status="uploaded")[0].record == original
    for method in (
        rig.store.read_owned,
        rig.store.read_owned_analysis_manifest,
        rig.store.read_owned_original,
    ):
        with pytest.raises(ChatAttachmentNotFound):
            method(original.attachment_ref, actor_id="a", session_id="a1")
    monkeypatch.setattr(
        catalog_module, "utc_now", lambda: (datetime.now(UTC) + timedelta(days=30)).isoformat()
    )
    assert rig.catalog.recover_staging() == 0
    assert read(rig, original.attachment_ref)[1] == b"hello"
    with pytest.raises(ChatAttachmentNotFound):
        rig.catalog.require_writable(original.attachment_ref, "a")


@pytest.mark.parametrize("owner,session", [("b", "a1"), ("b", "b1"), ("a", "a2")])
def test_raw_original_owner_and_session_mismatch_are_indistinguishable(rig, owner, session):
    original = uploaded(rig)
    with pytest.raises(ChatAttachmentNotFound):
        read(rig, original.attachment_ref, actor_id=owner, session_id=session)


def test_completion_reuses_reference_and_raw_source_identity(rig):
    original = uploaded(rig)
    parsed = replace(original, content_truncated=True)
    complete(rig, parsed)
    item = rig.catalog.get(original.attachment_ref, "a")
    assert item.state == "ready" and item.record == parsed
    assert item.content_sha256 == sha256(b"hello").hexdigest()
    assert read(rig, original.attachment_ref) == (parsed, b"hello")
    assert (
        rig.store.read_owned(original.attachment_ref, actor_id="a", session_id="a1")[1]
        == "Parsed text"
    )
    with pytest.raises(ChatAttachmentNotFound):
        complete(rig, parsed)


def test_completion_cannot_change_original_metadata_or_steal_inflight_writer(rig):
    original = uploaded(rig)
    with pytest.raises(ChatAttachmentNotFound):
        complete(rig, replace(original, file_name="replacement.txt"))
    rig.catalog.begin_completion(original, None)
    with pytest.raises(ChatAttachmentNotFound):
        rig.catalog.begin_completion(original, None)
    with pytest.raises(ChatAttachmentNotFound):
        read(rig, original.attachment_ref)


@pytest.mark.parametrize("target", ["original.txt", "metadata.json"])
def test_original_write_failure_cleans_candidate_and_exposes_no_raw_record(
    rig, monkeypatch, target
):
    original = record()
    write = rig.store.blobs.write

    def fail(ref, name, data):
        if name == target:
            raise OSError("synthetic storage failure")
        write(ref, name, data)

    monkeypatch.setattr(rig.store.blobs, "write", fail)
    with pytest.raises(OSError):
        rig.store.save_original(original, original=b"hello", suffix=".txt")
    assert rig.catalog.get(original.attachment_ref, "a").state == "deleted"
    assert not rig.store.blobs.refs()


def test_derived_write_failure_retains_uploaded_original_for_deliberate_retry(rig, monkeypatch):
    original = uploaded(rig)
    write = rig.store.blobs.write

    def fail(ref, name, data):
        if name == "analysis_manifest.json":
            raise OSError("synthetic derived failure")
        write(ref, name, data)

    with monkeypatch.context() as failed:
        failed.setattr(rig.store.blobs, "write", fail)
        with pytest.raises(OSError):
            complete(rig, original)
    assert rig.catalog.get(original.attachment_ref, "a").state == "uploaded"
    assert read(rig, original.attachment_ref)[1] == b"hello"
    with pytest.raises(ChatAttachmentNotFound):
        rig.store.read_owned(original.attachment_ref, actor_id="a", session_id="a1")
    complete(rig, original)
    assert rig.catalog.get(original.attachment_ref, "a").state == "ready"


@pytest.mark.parametrize("during_completion", [False, True])
def test_session_delete_during_writer_never_resurrects_uploaded_or_ready(
    rig, monkeypatch, during_completion
):
    original = uploaded(rig) if during_completion else record()
    write = rig.store.blobs.write

    def remove(ref, name, data):
        write(ref, name, data)
        if name == ("content.txt" if during_completion else "original.txt"):
            SqliteSessionMessageStore(rig.sessions).delete_session(session_id="a1", actor_id="a")

    monkeypatch.setattr(rig.store.blobs, "write", remove)
    with pytest.raises(ChatAttachmentNotFound):
        if during_completion:
            complete(rig, original)
        else:
            rig.store.save_original(original, original=b"hello", suffix=".txt")
    assert rig.catalog.get(original.attachment_ref, "a", live=False).state == "deleted"
    assert not rig.store.blobs.refs()


@pytest.mark.parametrize("corrupt", [False, True])
def test_original_read_rechecks_current_owner_and_real_hash(rig, monkeypatch, corrupt):
    original = uploaded(rig)
    if corrupt:
        rig.store.blobs.write(original.attachment_ref, "original.txt", b"other")
    else:
        read_blob = rig.store.blobs.read

        def remove(ref, name):
            data = read_blob(ref, name)
            SqliteSessionMessageStore(rig.sessions).delete_session(session_id="a1", actor_id="a")
            return data

        monkeypatch.setattr(rig.store.blobs, "read", remove)
    with pytest.raises(ChatAttachmentNotFound):
        read(rig, original.attachment_ref)
    assert rig.catalog.get(original.attachment_ref, "a", live=False).state == (
        "unavailable" if corrupt else "delete_pending"
    )


def test_catalog_audit_failure_cannot_make_original_or_parsed_output_readable(rig, monkeypatch):
    audit = catalog_module.audit_in_session

    def fail(session, actor, action, ref):
        if action == "ATTACHMENT_PROCESSING_STARTED":
            raise RuntimeError("synthetic audit failure")
        audit(session, actor, action, ref)

    original = uploaded(rig)
    monkeypatch.setattr(catalog_module, "audit_in_session", fail)
    with pytest.raises(RuntimeError):
        complete(rig, original)
    assert rig.catalog.get(original.attachment_ref, "a").state == "uploaded"
    assert read(rig, original.attachment_ref)[1] == b"hello"
    with pytest.raises(ChatAttachmentNotFound):
        rig.store.read_owned(original.attachment_ref, actor_id="a", session_id="a1")


def test_existing_job_publishes_same_attachment_atomically_and_pruning_does_not_remove_raw(rig):
    original = uploaded(rig)
    now = datetime.now(UTC)
    jobs = SqliteChatAttachmentJobStore(rig.sessions, catalog_required=True)
    job, _ = jobs.create(
        job_record(
            now,
            actor_id="a",
            session_id="a1",
            file_name="raw.txt",
            content_sha256=sha256(b"hello").hexdigest(),
            status="processing",
            stage="persisting",
            progress=90,
        )
    )
    complete(rig, original, source_job_id=job.job_id)
    assert rig.catalog.get(original.attachment_ref, "a").state == "staging"
    jobs.transition_owned(
        job.job_id,
        actor_id="a",
        session_id="a1",
        expected_revision=0,
        status="ready",
        stage="ready",
        progress=100,
        updated_at=now.isoformat(),
        attachment_ref=original.attachment_ref,
    )
    assert rig.catalog.get(original.attachment_ref, "a").state == "ready"
    jobs.prune_expired(now=(now + timedelta(days=2)).isoformat())
    assert read(rig, original.attachment_ref)[1] == b"hello"


def test_cancelled_completion_releases_only_its_job_and_keeps_raw_original(rig):
    original = uploaded(rig)
    now = datetime.now(UTC)
    jobs = SqliteChatAttachmentJobStore(rig.sessions, catalog_required=True)

    def create_job(identifier, ref):
        return jobs.create(
            job_record(
                now,
                job_id=identifier,
                client_correlation_id=identifier,
                actor_id="a",
                session_id="a1",
                file_name="raw.txt",
                content_sha256=sha256(b"hello").hexdigest(),
                status="processing",
                stage="persisting",
                progress=90,
                source_attachment_ref=ref,
                network_context=network_state()[0].context.model_copy(
                    update={"actor_id": "a", "conversation_session_id": "a1"}
                ),
            )
        )[0]

    first = create_job("job-first", original.attachment_ref)
    complete(rig, original, source_job_id=first.job_id)
    jobs.transition_owned(
        first.job_id,
        actor_id="a",
        session_id="a1",
        expected_revision=0,
        status="failed",
        stage="failed",
        progress=90,
        error_code="ATTACHMENT_CANCELLED",
        updated_at=now.isoformat(),
    )
    assert rig.store.abort_uploaded_completion(
        original.attachment_ref, actor_id="a", session_id="a1", source_job_id=first.job_id
    )
    assert read(rig, original.attachment_ref)[1] == b"hello"
    wrong = create_job("job-wrong", "att_" + "f" * 32)
    with pytest.raises(ChatAttachmentNotFound):
        complete(rig, original, source_job_id=wrong.job_id)
    second = create_job("job-second", original.attachment_ref)
    complete(rig, original, source_job_id=second.job_id)
    assert not rig.store.abort_uploaded_completion(
        original.attachment_ref, actor_id="a", session_id="a1", source_job_id=first.job_id
    )
    item = rig.catalog.get(original.attachment_ref, "a")
    assert item.state == "staging" and item.source_job_id == second.job_id
    assert rig.store.abort_uploaded_completion(
        original.attachment_ref, actor_id="a", session_id="a1", source_job_id=second.job_id
    )
    assert read(rig, original.attachment_ref)[1] == b"hello"


def test_uploaded_catalog_migration_preserves_existing_rows_and_guards_downgrade(tmp_path):
    url = f"sqlite:///{(tmp_path / 'migration.db').as_posix()}"
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "20260914_0046")
    engine = make_engine(url)
    with engine.begin() as db:
        db.execute(
            text("""INSERT INTO chat_attachment_catalog
            (attachment_ref,actor_id,source_session_id,file_name,content_type,source_type,
             created_at,updated_at,content_sha256,state,size_bytes,content_truncated)
            VALUES ('att_existing','a','s','raw.txt','text/plain','document','','','hash','ready',5,0)""")
        )
    command.upgrade(config, "20260914_0047")
    with engine.begin() as db:
        assert db.scalar(text("SELECT state FROM chat_attachment_catalog")) == "ready"
        db.execute(text("UPDATE chat_attachment_catalog SET state='uploaded'"))
    with pytest.raises(RuntimeError, match="retained uploaded"):
        command.downgrade(config, "20260914_0046")
    with engine.begin() as db:
        db.execute(text("UPDATE chat_attachment_catalog SET state='ready'"))
    command.downgrade(config, "20260914_0046")
    assert "uploaded" not in str(inspect(engine).get_check_constraints("chat_attachment_catalog"))
    engine.dispose()
