from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.auth import require_authenticated_or_api_key
from app.application.conversation.chat_attachment_job_service import ChatAttachmentJobService
from app.application.bootstrap.container import (
    get_container,
    validate_query_routing_runtime_dependencies,
)
from app.core.config import FeatureFlags
from app.core.flags import require_flag
from app.domain.context.chat_attachment import ChatAttachmentRecord, ChatAttachmentRejected
from app.domain.context.chat_attachment_job import (
    ChatAttachmentJobConflict,
    ChatAttachmentJobNotFound,
    ChatAttachmentJobRecord,
)
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.infrastructure.persistence.db import Base, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_chat_attachment_job_store import (
    SqliteChatAttachmentJobStore,
)
from app.infrastructure.persistence.tables import SessionRow
from app.main import app
from app.schemas.chat_attachment_jobs import ChatAttachmentJobResponse
from app.tests._configuration_surface_fixtures import configuration_surface_path


def _sessions(tmp_path: Path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'jobs.db').as_posix()}")
    Base.metadata.create_all(engine)
    sessions = make_session_factory(engine)
    with sessions() as session:
        session.add(
            SessionRow(
                session_id="session-a",
                session_type="dialogue",
                owner_actor_id="actor-a",
                created_at="2026-09-08T00:00:00+00:00",
                updated_at="2026-09-08T00:00:00+00:00",
            )
        )
        session.commit()
    return sessions


def _record(now: datetime, **overrides) -> ChatAttachmentJobRecord:
    values = {
        "job_id": "attjob_test",
        "actor_id": "actor-a",
        "session_id": "session-a",
        "client_correlation_id": "correlation-a",
        "file_name": "note.txt",
        "content_type": "text/plain",
        "size_bytes": 5,
        "content_sha256": "a" * 64,
        "status": "queued",
        "stage": "queued",
        "progress": 0,
        "attachment_ref": None,
        "error_code": None,
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
        "deadline_at": (now + timedelta(seconds=120)).isoformat(),
        "expires_at": (now + timedelta(hours=24)).isoformat(),
        "worker_lease_expires_at": None,
        "revision": 0,
    }
    values.update(overrides)
    return ChatAttachmentJobRecord(**values)


def test_job_contract_rejects_unsafe_terminal_shapes() -> None:
    now = datetime(2026, 9, 8, tzinfo=UTC)
    with pytest.raises(ValidationError):
        ChatAttachmentJobResponse(
            job_id="job-a",
            session_id="session-a",
            status="ready",
            stage="ready",
            progress=100,
            attachment_ref=None,
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(hours=24),
        )
    with pytest.raises(ValidationError):
        ChatAttachmentJobResponse(
            job_id="job-a",
            session_id="session-a",
            status="processing",
            stage="parsing",
            progress=55,
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(hours=24),
        )


def test_sqlite_job_store_is_idempotent_scoped_and_audited(tmp_path: Path) -> None:
    now = datetime(2026, 9, 8, tzinfo=UTC)
    sessions = _sessions(tmp_path)
    store = SqliteChatAttachmentJobStore(sessions)
    requested = _record(now)

    created, is_new = store.create(requested)
    replay, replay_is_new = store.create(_record(now, job_id="attjob_other"))

    assert (created.job_id, is_new) == ("attjob_test", True)
    assert (replay.job_id, replay_is_new) == ("attjob_test", False)
    with pytest.raises(ChatAttachmentJobConflict):
        store.create(_record(now, job_id="different", content_sha256="b" * 64))
    with pytest.raises(ChatAttachmentJobNotFound):
        store.get_owned("attjob_test", actor_id="actor-b", session_id="session-a")

    processing = store.transition_owned(
        "attjob_test",
        actor_id="actor-a",
        session_id="session-a",
        expected_revision=0,
        status="processing",
        stage="validating",
        progress=20,
        updated_at=(now + timedelta(seconds=1)).isoformat(),
        worker_lease_expires_at=(now + timedelta(seconds=121)).isoformat(),
    )
    failed = store.transition_owned(
        "attjob_test",
        actor_id="actor-a",
        session_id="session-a",
        expected_revision=processing.revision,
        status="failed",
        stage="failed",
        progress=20,
        error_code="ATTACHMENT_JOB_CANCELLED",
        updated_at=(now + timedelta(seconds=2)).isoformat(),
    )

    assert failed.attachment_ref is None
    events = store.events("attjob_test")
    assert [event.progress for event in events] == [0, 20, 20]
    assert [event.from_status for event in events] == [None, "queued", "processing"]
    with sessions() as session:
        session.delete(session.get(SessionRow, "session-a"))
        session.commit()
    with pytest.raises(ChatAttachmentJobNotFound):
        store.get_owned("attjob_test", actor_id="actor-a", session_id="session-a")
    assert store.events("attjob_test") == ()


class _FakeAttachments:
    def __init__(self, rejection: ChatAttachmentRejected | None = None) -> None:
        self.rejection = rejection
        self.deleted: list[str] = []

    def upload(self, **kwargs):
        kwargs["on_stage"]("validating")
        if self.rejection is not None:
            raise self.rejection
        kwargs["on_stage"]("parsing")
        kwargs["on_stage"]("persisting")
        return ChatAttachmentRecord(
            attachment_ref="att_ready",
            actor_id=kwargs["actor_id"],
            session_id=kwargs["session_id"],
            file_name=kwargs["file_name"],
            content_type="text/plain",
            size_bytes=len(kwargs["data"]),
            source_type="document",
            content_truncated=False,
            created_at="2026-09-08T00:00:01+00:00",
        )

    def delete(self, attachment_ref: str, **kwargs) -> None:
        del kwargs
        self.deleted.append(attachment_ref)


def test_job_service_completes_with_fixed_monotonic_progress(tmp_path: Path) -> None:
    now = datetime(2026, 9, 8, tzinfo=UTC)
    store = SqliteChatAttachmentJobStore(_sessions(tmp_path))
    service = ChatAttachmentJobService(
        store=store,
        attachments=_FakeAttachments(),  # type: ignore[arg-type]
        clock=lambda: now,
    )
    job, created = service.create_job(
        actor_id="actor-a",
        session_id="session-a",
        client_correlation_id="request-a",
        file_name="note.txt",
        content_type="text/plain",
        data=b"hello",
    )

    service.process_job(
        job.job_id,
        actor_id="actor-a",
        session_id="session-a",
        data=b"hello",
    )
    ready = service.get_job(job.job_id, actor_id="actor-a", session_id="session-a")

    assert created is True
    assert (ready.status, ready.stage, ready.progress, ready.attachment_ref) == (
        "ready",
        "ready",
        100,
        "att_ready",
    )
    assert [event.progress for event in store.events(job.job_id)] == [0, 20, 60, 90, 100]


@pytest.mark.parametrize("replacement", [b"other", b"different length"])
def test_worker_rejects_bytes_from_a_different_file_version(
    tmp_path: Path, replacement: bytes
) -> None:
    now = datetime(2026, 9, 8, tzinfo=UTC)
    store = SqliteChatAttachmentJobStore(_sessions(tmp_path))

    class NeverParse(_FakeAttachments):
        def upload(self, **kwargs):
            pytest.fail("changed source bytes reached the parser/model")

    service = ChatAttachmentJobService(store=store, attachments=NeverParse(), clock=lambda: now)
    job, _ = service.create_job(
        actor_id="actor-a",
        session_id="session-a",
        client_correlation_id="request-a",
        file_name="note.txt",
        content_type="text/plain",
        data=b"hello",
    )
    service.process_job(job.job_id, actor_id="actor-a", session_id="session-a", data=replacement)
    failed = service.get_job(job.job_id, actor_id="actor-a", session_id="session-a")
    assert failed.status == "failed" and failed.attachment_ref is None
    assert failed.error_code == "ATTACHMENT_SOURCE_VERSION_CHANGED"
    assert [item.stage for item in store.events(job.job_id)] == ["queued", "failed"]


def test_job_service_preserves_safe_attachment_rejection_code(tmp_path: Path) -> None:
    now = datetime(2026, 9, 8, tzinfo=UTC)
    store = SqliteChatAttachmentJobStore(_sessions(tmp_path))
    service = ChatAttachmentJobService(
        store=store,
        attachments=_FakeAttachments(
            ChatAttachmentRejected("ATTACHMENT_TEXT_EMPTY", "empty", status_code=422)
        ),  # type: ignore[arg-type]
        clock=lambda: now,
    )
    job, _ = service.create_job(
        actor_id="actor-a",
        session_id="session-a",
        client_correlation_id="request-a",
        file_name="note.txt",
        content_type="text/plain",
        data=b"hello",
    )

    service.process_job(job.job_id, actor_id="actor-a", session_id="session-a", data=b"hello")

    failed = service.get_job(job.job_id, actor_id="actor-a", session_id="session-a")
    assert (failed.status, failed.stage, failed.progress, failed.error_code) == (
        "failed",
        "failed",
        20,
        "ATTACHMENT_TEXT_EMPTY",
    )


def test_ready_transition_race_deletes_the_unpublished_attachment(tmp_path: Path) -> None:
    now = datetime(2026, 9, 8, tzinfo=UTC)
    store = SqliteChatAttachmentJobStore(_sessions(tmp_path))
    attachments = _FakeAttachments()
    service = ChatAttachmentJobService(
        store=store,
        attachments=attachments,  # type: ignore[arg-type]
        clock=lambda: now,
    )
    job, _ = service.create_job(
        actor_id="actor-a",
        session_id="session-a",
        client_correlation_id="request-a",
        file_name="note.txt",
        content_type="text/plain",
        data=b"hello",
    )
    original_upload = attachments.upload

    def upload_then_cancel(**kwargs):
        record = original_upload(**kwargs)
        service.cancel_job(job.job_id, actor_id="actor-a", session_id="session-a")
        return record

    attachments.upload = upload_then_cancel  # type: ignore[method-assign]
    service.process_job(job.job_id, actor_id="actor-a", session_id="session-a", data=b"hello")

    failed = service.get_job(job.job_id, actor_id="actor-a", session_id="session-a")
    assert (failed.status, failed.error_code, failed.attachment_ref) == (
        "failed",
        "ATTACHMENT_JOB_CANCELLED",
        None,
    )
    assert attachments.deleted == ["att_ready"]


def test_expired_jobs_recover_without_touching_valid_worker_lease(tmp_path: Path) -> None:
    now = datetime(2026, 9, 8, tzinfo=UTC)
    store = SqliteChatAttachmentJobStore(_sessions(tmp_path))
    expired = _record(now, job_id="expired", client_correlation_id="expired")
    valid = _record(now, job_id="valid", client_correlation_id="valid")
    store.create(expired)
    store.create(valid)
    valid = store.transition_owned(
        "valid",
        actor_id="actor-a",
        session_id="session-a",
        expected_revision=0,
        status="processing",
        stage="validating",
        progress=20,
        updated_at=now.isoformat(),
        worker_lease_expires_at=(now + timedelta(seconds=100)).isoformat(),
    )

    assert store.recover_expired(now=(now + timedelta(seconds=50)).isoformat()) == 0
    assert store.get_owned("valid", actor_id="actor-a", session_id="session-a") == valid
    assert store.recover_expired(now=(now + timedelta(seconds=121)).isoformat()) == 2


def test_async_job_flag_defaults_off_and_requires_base_attachment_sqlite(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS", raising=False)
    assert FeatureFlags(_env_file=None).chat_attachment_async_jobs is False

    flags = FeatureFlags(
        _env_file=None,
        chat_api=True,
        chat_attachments_v1=False,
        chat_attachment_async_jobs=True,
    )
    with pytest.raises(RuntimeError, match="chat_attachments_v1"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")

    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    assert (
        yaml.safe_load(
            (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
        )["feature_flags"]["chat_attachment_async_jobs"]
        is False
    )
    local_env = configuration_surface_path(root, ".env")
    if local_env.exists():
        assert "FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS=true" in local_env.read_text(encoding="utf-8")
    assert (
        yaml.safe_load(
            (configuration_surface_path(root, "apps/api/config/application.local.yaml")).read_text(
                encoding="utf-8"
            )
        )["feature_flags"]["chat_attachment_async_jobs"]
        is True
    )


def test_async_job_routes_return_capability_and_safe_job_contract() -> None:
    now = datetime(2026, 9, 8, tzinfo=UTC)
    principal = IdentityPrincipal(
        user_id="actor-a",
        username="actor-a",
        display_name="Actor A",
        email=None,
        department=None,
        role=UserRole.ANALYST,
        must_change_password=False,
        session_id="auth-a",
        expires_at=now + timedelta(hours=1),
    )
    queued = _record(now)

    class _SessionStore:
        def current_revision(self, *, session_id: str, actor_id: str) -> int:
            assert (session_id, actor_id) == ("session-a", "actor-a")
            return 0

    class _Jobs:
        processed = False

        def create_job(self, **kwargs):
            assert kwargs["data"] == b"hello"
            return queued, True

        def process_job(self, *args, **kwargs):
            del args, kwargs
            self.processed = True

        def get_job(self, *args, **kwargs):
            del args, kwargs
            return queued

    jobs = _Jobs()
    container = SimpleNamespace(
        session_message_store=_SessionStore(),
        chat_attachment_service=object(),
        chat_attachment_job_service=jobs,
    )
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[require_flag("chat_attachments_v1")] = lambda: None
    app.dependency_overrides[require_flag("chat_attachment_async_jobs")] = lambda: None
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: principal
    app.dependency_overrides[get_container] = lambda: container
    try:
        client = TestClient(app)
        capability = client.get("/api/chat/attachments/capability?session_id=session-a")
        created = client.post(
            "/api/chat/attachments/jobs",
            data={"session_id": "session-a", "client_correlation_id": "request-a"},
            files={"file": ("note.txt", b"hello", "text/plain")},
        )
        container.chat_attachment_job_service = None
        sync_capability = client.get("/api/chat/attachments/capability?session_id=session-a")
    finally:
        app.dependency_overrides.clear()

    assert capability.json() == {"mode": "async_job_v1", "allow_csv": False}
    assert sync_capability.json() == {"mode": "sync_v1", "allow_csv": False}
    assert created.status_code == 202
    assert created.json()["schema_version"] == "chat-attachment-job.v1"
    assert created.json()["attachment_ref"] is None
    assert jobs.processed is True
