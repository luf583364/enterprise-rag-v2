"""Persisted originals and retained task contexts share the existing worker."""

from contextlib import contextmanager
from dataclasses import replace

import pytest
from sqlalchemy import select

from app.application.conversation.chat_attachment_job_service import ChatAttachmentJobService
from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.context.chat_attachment_job import (
    ChatAttachmentJobConflict,
    ChatAttachmentJobTransitionConflict,
)
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.ingestion.parsers.text_parser import TextParser
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.persistence.sqlite_chat_attachment_job_store import (
    SqliteChatAttachmentJobStore,
)
from app.infrastructure.persistence.tables import ChatAttachmentJobRow
from app.tests.test_chat_attachment_catalog_v1 import rig as shared_rig
from app.tests.test_network_policy import state

rig = shared_rig


def setup(rig):
    attachments = ChatAttachmentService(store=rig.store, parser_router=ParserRouter([TextParser()]))
    original = attachments.save_original(
        actor_id="a",
        session_id="a1",
        file_name="original.txt",
        content_type="text/plain",
        data=b"Public synthetic text",
    )
    context = state()[0].context.model_copy(
        update={"actor_id": "a", "conversation_session_id": "a1"}
    )
    store = SqliteChatAttachmentJobStore(rig.sessions, catalog_required=True)
    jobs = ChatAttachmentJobService(store=store, attachments=attachments)
    job, _ = jobs.create_original_job(
        original.attachment_ref,
        actor_id="a",
        session_id="a1",
        client_correlation_id="original-task",
        network_context=context,
    )
    return attachments, original, context, store, jobs, job


@contextmanager
def allowed_scope(job):
    assert job.network_context is not None
    yield


def test_new_worker_reads_saved_bytes_and_retained_context_without_new_reference(rig):
    attachments, original, context, store, jobs, job = setup(rig)
    assert rig.store.list_owned(actor_id="a", session_id="a1") == []
    with rig.sessions() as db:
        row = db.scalar(select(ChatAttachmentJobRow))
        assert row.source_attachment_ref == original.attachment_ref
        assert "Public synthetic text" not in row.network_context_json
    seen = []

    @contextmanager
    def scope(current):
        seen.append(current.network_context)
        assert current.source_attachment_ref == original.attachment_ref
        yield

    # A separate service/store instance reconstructs the task from SQLite.
    recovered = ChatAttachmentJobService(
        store=SqliteChatAttachmentJobStore(rig.sessions, catalog_required=True),
        attachments=attachments,
    )
    recovered.process_job(job.job_id, actor_id="a", session_id="a1", model_scope=scope)
    completed = store.get_owned(job.job_id, actor_id="a", session_id="a1")
    assert completed.status == "ready" and completed.attachment_ref == original.attachment_ref
    assert seen == [context] and completed.network_context == context
    assert (
        rig.store.read_owned(original.attachment_ref, actor_id="a", session_id="a1")[1]
        == "Public synthetic text"
    )
    assert (
        rig.store.read_owned_uploaded_original(
            original.attachment_ref, actor_id="a", session_id="a1"
        )[1]
        == b"Public synthetic text"
    )


@pytest.mark.parametrize(
    ("invalid", "expected"),
    [
        ("missing_scope", "ATTACHMENT_MODEL_ACCESS_DENIED"),
        ("replacement_bytes", "ATTACHMENT_MODEL_ACCESS_DENIED"),
        ("revoked", "ATTACHMENT_ACCOUNT_PERMISSION_DENIED"),
    ],
)
def test_invalid_original_job_keeps_raw_file_and_never_publishes(rig, invalid, expected):
    _, original, _, store, jobs, job = setup(rig)

    @contextmanager
    def refused(_job):
        raise EgressPolicyDenied("network_permission_denied")
        yield  # pragma: no cover

    kwargs = {"model_scope": refused if invalid == "revoked" else allowed_scope}
    if invalid == "missing_scope":
        kwargs = {}
    elif invalid == "replacement_bytes":
        kwargs["data"] = b"Replacement"
    jobs.process_job(job.job_id, actor_id="a", session_id="a1", **kwargs)
    failed = store.get_owned(job.job_id, actor_id="a", session_id="a1")
    assert failed.status == "failed" and failed.error_code == expected
    assert rig.catalog.get(original.attachment_ref, "a").state == "uploaded"
    assert rig.store.list_owned(actor_id="a", session_id="a1") == []


def test_cancellation_after_derived_write_rolls_back_only_results(rig, monkeypatch):
    _, original, _, store, jobs, job = setup(rig)
    transition = store.transition_owned

    def cancel_before_ready(*args, **kwargs):
        if kwargs["status"] == "ready":
            jobs.cancel_job(job.job_id, actor_id="a", session_id="a1")
            raise ChatAttachmentJobTransitionConflict()
        return transition(*args, **kwargs)

    monkeypatch.setattr(store, "transition_owned", cancel_before_ready)
    jobs.process_job(job.job_id, actor_id="a", session_id="a1", model_scope=allowed_scope)
    assert (
        store.get_owned(job.job_id, actor_id="a", session_id="a1").error_code
        == "ATTACHMENT_JOB_CANCELLED"
    )
    assert rig.catalog.get(original.attachment_ref, "a").state == "uploaded"
    assert (
        rig.store.read_owned_uploaded_original(
            original.attachment_ref, actor_id="a", session_id="a1"
        )[1]
        == b"Public synthetic text"
    )
    with pytest.raises(ChatAttachmentNotFound):
        rig.store.read_owned(original.attachment_ref, actor_id="a", session_id="a1")


def test_original_job_idempotency_preserves_context_and_rejects_rebinding(rig):
    _, _, context, store, _, job = setup(rig)
    repeated, created = store.create(
        replace(
            job,
            job_id="duplicate",
            network_context=context.model_copy(update={"request_id": "retry-http"}),
        )
    )
    assert not created and repeated == job
    for key, value in (
        ("model_access_release_id", "new-models"),
        ("recipient_set_hash", "e" * 64),
        ("data_profile_version", "other-profile"),
    ):
        with pytest.raises(ChatAttachmentJobConflict):
            store.create(
                replace(
                    job, job_id="conflict", network_context=context.model_copy(update={key: value})
                )
            )
    with pytest.raises(ValueError, match="ownership"):
        replace(job, actor_id="b")
    with pytest.raises(ValueError, match="retained network"):
        replace(job, network_context=None)
