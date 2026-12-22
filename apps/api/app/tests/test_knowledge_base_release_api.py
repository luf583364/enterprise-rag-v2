"""Batch 7A operations: leased ChangeJobs and minimal Release controls."""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.auth import (
    get_authorization_context_or_api_key,
    get_identity_service,
    require_authenticated_or_api_key,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.api.knowledge_base_releases import (
    get_knowledge_base_operations_service,
    router,
)
from app.application.knowledge_base.knowledge_base_operations_service import (
    KnowledgeBaseOperationsService,
    KnowledgeBaseReleaseValidationResult,
    RegistryIdentityKnowledgeBaseReleaseAuthorizer,
    RegistryKnowledgeBaseOperationsAuthorizer,
)
from app.application.ingestion.index_rebuild_service import KnowledgeBaseCandidateIndexBuildResult
from app.application.knowledge_base.knowledge_base_release_service import (
    KnowledgeBaseReleaseService,
)
from app.cli import knowledge_base_release as release_cli
from app.core.config import get_settings
from app.domain.knowledge_base.change_jobs import (
    AddDocumentChange,
    KnowledgeBaseChangeJob,
    KnowledgeBaseChangeJobLease,
    SafeChangeJobError,
)
from app.domain.identity.models import StoredSession, StoredUser, UserRole, UserStatus
from app.domain.knowledge_base.errors import (
    KnowledgeBaseActivationAuthorizationDenied,
    KnowledgeBaseChangeConflict,
    KnowledgeBaseOperationsError,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
)
from app.domain.knowledge_base.index_registry import (
    DocumentIndexArtifactInspectionV1,
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
    TableFactIndexArtifactInspectionV1,
)
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_knowledge_base_change_store import (
    SqliteKnowledgeBaseChangeStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import OutboxRow
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.main import create_app
from app.schemas.knowledge_base_releases import KnowledgeBaseChangeJobResponse
from app.tests.test_sqlite_knowledge_base_version_store import _add_lineage, _lineage

NOW = datetime(2026, 8, 16, 12, 0, tzinfo=UTC)


def _authorization_context(
    actor_id: str,
    capabilities: frozenset[str] = frozenset(),
) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id=actor_id,
        actor_username=actor_id,
        user_status=UserStatus.ACTIVE,
        role_keys=(),
        capability_keys=capabilities,
        authorization_revision=1,
    )


ADMIN_CONTEXT = _authorization_context(
    "admin-1",
    frozenset(
        {
            "knowledge.kb.manage",
            "knowledge.release.manage",
            "knowledge.release.activate",
        }
    ),
)
ADMIN = {"actor_id": "admin-1", "role": ADMIN_CONTEXT}


class _Clock:
    def __init__(self, value: datetime = NOW) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


class _Ids:
    def __init__(self) -> None:
        self.value = 0

    def __call__(self) -> str:
        self.value += 1
        return f"ops-{self.value}"


def _queued_job(kb_id: str, job_id: str, *, max_attempts: int = 2) -> KnowledgeBaseChangeJob:
    return KnowledgeBaseChangeJob(
        change_job_id=job_id,
        kb_id=kb_id,
        idempotency_key=f"key-{job_id}",
        status="queued",
        change=AddDocumentChange(
            document_id=f"doc-{job_id}",
            revision_id=f"rev-{job_id}",
            content_hash=hashlib.sha256(job_id.encode()).hexdigest(),
            display_name="source.txt",
        ),
        attempt_count=0,
        max_attempts=max_attempts,
        created_at=NOW,
        updated_at=NOW,
    )


def _change_store(tmp_path: Path) -> SqliteKnowledgeBaseChangeStore:
    engine = make_engine(f"sqlite:///{(tmp_path / 'ops.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb-a", "A")
    registry.create("kb-b", "B")
    return SqliteKnowledgeBaseChangeStore(sessions)


class _ReleaseStore:
    def __init__(self) -> None:
        self.release = KnowledgeBaseRelease(
            release_id="release-1",
            kb_id="kb-a",
            release_number=1,
            status="ready",
            content_version_id="content-1",
            document_index_version_id="document-index-1",
            table_fact_index_version_id="table-index-1",
            profile_version_id="profile-1",
            profile_index_version_id="profile-index-1",
            created_at=NOW,
            ready_at=NOW,
            retain_until=NOW + timedelta(days=360),
        )
        self.event = KnowledgeBaseActivationEvent(
            activation_event_id="event-existing",
            kb_id="kb-a",
            action="activate",
            previous_release_id=None,
            release_id="release-1",
            expected_row_version=0,
            resulting_row_version=1,
            actor_id="admin-1",
            reason="initial activation",
            occurred_at=NOW,
            retain_until=NOW + timedelta(days=360),
        )

    def list_releases(self, kb_id: str, *, limit: int) -> tuple[KnowledgeBaseRelease, ...]:
        return (self.release,) if kb_id == "kb-a" and limit else ()

    def list_activation_events(
        self, kb_id: str, *, limit: int
    ) -> tuple[KnowledgeBaseActivationEvent, ...]:
        return (self.event,) if kb_id == "kb-a" and limit else ()

    def get_release(self, kb_id: str, release_id: str) -> KnowledgeBaseRelease | None:
        if (kb_id, release_id) == ("kb-a", "release-1"):
            return self.release
        return None

    def activate_release_cas(
        self,
        kb_id: str,
        event: KnowledgeBaseActivationEvent,
        *,
        expected_active_release_id: str | None,
        authorization: object,
    ) -> KnowledgeBaseActivationEvent:
        assert event.kb_id == kb_id
        assert event.previous_release_id == expected_active_release_id
        return event


class _Validator:
    def __init__(self, *, failure: Exception | None = None) -> None:
        self.failure = failure

    def validate(self, release: KnowledgeBaseRelease) -> object:
        if self.failure is not None:
            raise self.failure
        return SimpleNamespace(release_id=release.release_id)


class _SwitchService:
    def __init__(self) -> None:
        self.requests: list[tuple[str, object]] = []

    def activate(self, request: object) -> KnowledgeBaseActivationEvent:
        self.requests.append(("activate", request))
        return _event_from_request(request, "activate")

    def rollback(self, request: object) -> KnowledgeBaseActivationEvent:
        self.requests.append(("rollback", request))
        return _event_from_request(request, "rollback")


class _AllowAdmin:
    def assert_can_operate(
        self,
        *,
        authorization: AuthorizationContext,
        kb_id: str | None,
        required_capability: str,
    ) -> None:
        assert authorization.actor_id == "admin-1"
        assert authorization.has_capability(required_capability)


def _event_from_request(request: object, action: str) -> KnowledgeBaseActivationEvent:
    return KnowledgeBaseActivationEvent(
        activation_event_id=request.activation_event_id,
        kb_id=request.kb_id,
        action=action,
        previous_release_id=request.expected_active_release_id,
        release_id=request.release_id,
        expected_row_version=request.expected_row_version,
        resulting_row_version=request.expected_row_version + 1,
        actor_id=request.actor_id,
        reason=request.reason,
        occurred_at=NOW,
        retain_until=NOW + timedelta(days=360),
    )


def _service(
    store: SqliteKnowledgeBaseChangeStore,
    *,
    clock: _Clock | None = None,
    validator: _Validator | None = None,
) -> tuple[KnowledgeBaseOperationsService, _SwitchService]:
    switches = _SwitchService()
    return (
        KnowledgeBaseOperationsService(
            change_store=store,
            release_store=_ReleaseStore(),
            release_service=switches,
            release_validator=validator or _Validator(),
            authorizer=_AllowAdmin(),
            clock=clock or _Clock(),
            id_factory=_Ids(),
            lease_seconds=30,
        ),
        switches,
    )


def test_jobs_can_be_queried_and_filtered_without_exposing_lease_metadata(
    tmp_path: Path,
) -> None:
    store = _change_store(tmp_path)
    store.create_bound("kb-a", _queued_job("kb-a", "job-a"), request_fingerprint="a" * 64)
    store.create_bound("kb-b", _queued_job("kb-b", "job-b"), request_fingerprint="b" * 64)
    service, _ = _service(store)

    assert service.get_change_job("kb-a", "job-a", **ADMIN) == _queued_job("kb-a", "job-a")
    assert tuple(job.change_job_id for job in service.list_change_jobs(kb_id="kb-a", **ADMIN)) == (
        "job-a",
    )
    assert tuple(
        job.change_job_id for job in service.list_change_jobs(status="queued", **ADMIN)
    ) == (
        "job-a",
        "job-b",
    )
    assert "lease" not in service.get_change_job("kb-a", "job-a", **ADMIN).model_dump()


def test_safe_job_response_drops_internal_error_reference_and_request_payload() -> None:
    failed = KnowledgeBaseChangeJob(
        **{
            **_queued_job("kb-a", "job-a", max_attempts=1).model_dump(),
            "status": "failed",
            "attempt_count": 1,
            "started_at": NOW,
            "completed_at": NOW,
            "error": SafeChangeJobError(
                code="TEMPORARY_FAILURE",
                message_key="knowledge_base.temporary_failure",
                retryable=True,
                internal_error_ref="C:/customer/private/source.txt",
            ),
        }
    )

    payload = KnowledgeBaseChangeJobResponse.from_domain(failed).model_dump(mode="json")

    assert payload["target_document_id"] == "doc-job-a"
    assert "idempotency_key" not in payload
    assert "change" not in payload
    assert "internal_error_ref" not in str(payload)
    assert "customer" not in str(payload)


def test_atomic_claim_is_leased_and_attempt_count_is_the_fencing_token(tmp_path: Path) -> None:
    store = _change_store(tmp_path)
    store.create_bound("kb-a", _queued_job("kb-a", "job-a"), request_fingerprint="a" * 64)
    service, _ = _service(store)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda worker: service.claim_change_jobs(
                    kb_id="kb-a", worker_id=worker, limit=1, **ADMIN
                ),
                ("worker-a", "worker-b"),
            )
        )

    leases = [lease for result in results for lease in result]
    assert len(leases) == 1
    assert leases[0].job.status == "running"
    assert leases[0].job.attempt_count == leases[0].fencing_token == 1
    assert leases[0].expires_at == NOW + timedelta(seconds=30)
    assert service.claim_change_jobs(kb_id="kb-a", worker_id="worker-c", limit=1, **ADMIN) == ()


def test_worker_retry_is_bounded_and_stale_lease_cannot_release_new_attempt(
    tmp_path: Path,
) -> None:
    store = _change_store(tmp_path)
    store.create_bound("kb-a", _queued_job("kb-a", "job-a"), request_fingerprint="a" * 64)
    service, _ = _service(store)
    first = service.claim_change_jobs(kb_id="kb-a", worker_id="worker-a", limit=1, **ADMIN)[0]

    queued = service.retry_change_job(
        "kb-a",
        "job-a",
        worker_id="worker-a",
        lease_id=first.lease_id,
        fencing_token=first.fencing_token,
        **ADMIN,
    )
    second = service.claim_change_jobs(kb_id="kb-a", worker_id="worker-b", limit=1, **ADMIN)[0]

    assert queued.status == "queued" and queued.attempt_count == 1
    assert second.fencing_token == 2
    with pytest.raises(KnowledgeBaseOperationsError) as stale:
        service.retry_change_job(
            "kb-a",
            "job-a",
            worker_id="worker-a",
            lease_id=first.lease_id,
            fencing_token=first.fencing_token,
            **ADMIN,
        )
    assert stale.value.code == "KNOWLEDGE_BASE_CHANGE_LEASE_CONFLICT"

    terminal = service.retry_change_job(
        "kb-a",
        "job-a",
        worker_id="worker-b",
        lease_id=second.lease_id,
        fencing_token=second.fencing_token,
        **ADMIN,
    )
    assert terminal.status == "failed"
    assert terminal.error is not None and terminal.error.retryable is True
    assert terminal.attempt_count == terminal.max_attempts == 2


def test_stale_attempt_failure_cannot_clear_or_finish_reclaimed_lease(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'failure-fencing.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb-a", "A")
    store = SqliteKnowledgeBaseChangeStore(sessions)
    store.create_bound(
        "kb-a",
        _queued_job("kb-a", "job-a", max_attempts=3),
        request_fingerprint="a" * 64,
    )

    first = store.begin_attempt("kb-a", "job-a", occurred_at=NOW)
    second = store.claim_next(
        kb_id="kb-a",
        worker_id="worker-b",
        lease_id="lease-b",
        claimed_at=NOW + timedelta(seconds=31),
        expires_at=NOW + timedelta(seconds=61),
        stale_before=NOW + timedelta(seconds=1),
    )
    assert first.attempt_count == 1
    assert second is not None and second.fencing_token == 2
    with sessions() as session:
        audits_before = tuple(
            dict(row.payload_json)
            for row in session.scalars(select(OutboxRow).order_by(OutboxRow.id)).all()
        )

    with pytest.raises(KnowledgeBaseChangeConflict):
        store.record_attempt_failure(
            "kb-a",
            "job-a",
            expected_attempt_count=first.attempt_count,
            occurred_at=NOW + timedelta(seconds=32),
            error=SafeChangeJobError(
                code="KNOWLEDGE_BASE_CHANGE_FAILED",
                message_key="knowledge_base.change.failed",
                retryable=False,
            ),
        )

    persisted = store.get("kb-a", "job-a")
    assert persisted == second.job
    with sessions() as session:
        audits_after = tuple(
            dict(row.payload_json)
            for row in session.scalars(select(OutboxRow).order_by(OutboxRow.id)).all()
        )
    assert audits_after == audits_before


def test_leased_attempt_failure_requires_the_complete_current_lease_identity(
    tmp_path: Path,
) -> None:
    store = _change_store(tmp_path)
    store.create_bound("kb-a", _queued_job("kb-a", "job-a"), request_fingerprint="a" * 64)
    lease = store.claim_next(
        kb_id="kb-a",
        worker_id="worker-a",
        lease_id="lease-a",
        claimed_at=NOW,
        expires_at=NOW + timedelta(seconds=30),
        stale_before=NOW - timedelta(seconds=30),
    )
    assert lease is not None
    error = SafeChangeJobError(
        code="KNOWLEDGE_BASE_CHANGE_FAILED",
        message_key="knowledge_base.change.failed",
        retryable=False,
    )

    with pytest.raises(KnowledgeBaseChangeConflict):
        store.record_attempt_failure(
            "kb-a",
            "job-a",
            expected_attempt_count=lease.fencing_token,
            worker_id=lease.worker_id,
            lease_id="wrong-lease",
            fencing_token=lease.fencing_token,
            occurred_at=NOW + timedelta(seconds=1),
            error=error,
        )
    assert store.get("kb-a", "job-a") == lease.job

    failed = store.record_attempt_failure(
        "kb-a",
        "job-a",
        expected_attempt_count=lease.fencing_token,
        worker_id=lease.worker_id,
        lease_id=lease.lease_id,
        fencing_token=lease.fencing_token,
        occurred_at=NOW + timedelta(seconds=1),
        error=error,
    )
    assert failed.status == "failed"
    assert failed.attempt_count == lease.fencing_token


def test_expired_lease_recovery_requeues_or_terminally_fails_without_payload_replay(
    tmp_path: Path,
) -> None:
    clock = _Clock()
    store = _change_store(tmp_path)
    store.create_bound("kb-a", _queued_job("kb-a", "job-a"), request_fingerprint="a" * 64)
    service, _ = _service(store, clock=clock)
    service.claim_change_jobs(kb_id="kb-a", worker_id="worker-a", limit=1, **ADMIN)

    clock.value = NOW + timedelta(seconds=31)
    recovered = service.recover_expired_change_jobs(kb_id="kb-a", limit=10, **ADMIN)
    second = service.claim_change_jobs(kb_id="kb-a", worker_id="worker-b", limit=1, **ADMIN)[0]
    clock.value += timedelta(seconds=31)
    exhausted = service.recover_expired_change_jobs(kb_id="kb-a", limit=10, **ADMIN)

    assert recovered[0].status == "queued"
    assert recovered[0].attempt_count == 1
    assert second.fencing_token == 2
    assert exhausted[0].status == "failed"
    assert exhausted[0].error is not None and exhausted[0].error.retryable is True


def test_expired_lease_cannot_retry_before_recovery(tmp_path: Path) -> None:
    clock = _Clock()
    store = _change_store(tmp_path)
    store.create_bound("kb-a", _queued_job("kb-a", "job-a"), request_fingerprint="a" * 64)
    service, _ = _service(store, clock=clock)
    lease = service.claim_change_jobs(kb_id="kb-a", worker_id="worker-a", limit=1, **ADMIN)[0]
    clock.value = NOW + timedelta(seconds=31)

    with pytest.raises(KnowledgeBaseOperationsError) as expired:
        service.retry_change_job(
            "kb-a",
            "job-a",
            worker_id="worker-a",
            lease_id=lease.lease_id,
            fencing_token=lease.fencing_token,
            **ADMIN,
        )

    assert expired.value.code == "KNOWLEDGE_BASE_CHANGE_LEASE_CONFLICT"


def test_cancel_is_idempotent_and_prevents_future_claim(tmp_path: Path) -> None:
    store = _change_store(tmp_path)
    store.create_bound("kb-a", _queued_job("kb-a", "job-a"), request_fingerprint="a" * 64)
    service, _ = _service(store)

    cancelled = service.cancel_change_job("kb-a", "job-a", **ADMIN)
    repeated = service.cancel_change_job("kb-a", "job-a", **ADMIN)

    assert cancelled == repeated
    assert cancelled.status == "cancelled"
    assert service.claim_change_jobs(kb_id="kb-a", worker_id="worker-a", limit=1, **ADMIN) == ()


def test_release_history_validation_and_switch_reuse_existing_validator_and_cas_service(
    tmp_path: Path,
) -> None:
    service, switches = _service(_change_store(tmp_path))

    validation = service.validate_release("kb-a", "release-1", **ADMIN)
    event = service.switch_release(
        action="activate",
        kb_id="kb-a",
        release_id="release-1",
        expected_active_release_id=None,
        expected_row_version=0,
        actor_id="admin-1",
        role=ADMIN_CONTEXT,
        reason="approved",
    )

    assert service.list_releases("kb-a", **ADMIN)[0].release_id == "release-1"
    assert (
        service.list_activation_events("kb-a", **ADMIN)[0].activation_event_id == "event-existing"
    )
    assert validation == KnowledgeBaseReleaseValidationResult(
        kb_id="kb-a",
        release_id="release-1",
        status="valid",
        reason_code=None,
    )
    assert event.action == "activate"
    assert switches.requests[0][1].actor_id == "admin-1"


def test_validation_failure_is_typed_and_sanitized(tmp_path: Path) -> None:
    service, _ = _service(
        _change_store(tmp_path),
        validator=_Validator(failure=RuntimeError("C:/customer/secret-index")),
    )

    result = service.validate_release("kb-a", "release-1", **ADMIN)

    assert result.status == "invalid"
    assert result.reason_code == "KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED"
    assert "customer" not in result.model_dump_json()


def test_operations_authorizer_requires_formal_capability_and_exact_scope() -> None:
    registry = InMemoryKnowledgeRegistry()
    registry.create("kb-a", "A", owner_actor_id="owner-a")
    registry.create("kb-b", "B", owner_actor_id="owner-b")
    authorizer = RegistryKnowledgeBaseOperationsAuthorizer(registry)

    owner = AuthorizationContext(
        actor_id="owner-a",
        actor_username="owner-a",
        user_status=UserStatus.ACTIVE,
        role_keys=("viewer",),
        capability_keys=frozenset(),
        authorization_revision=1,
    )
    authorizer.assert_can_operate(
        authorization=ADMIN_CONTEXT,
        kb_id=None,
        required_capability="knowledge.kb.manage",
    )
    scoped_manager = AuthorizationContext(
        actor_id="owner-a",
        actor_username="owner-a",
        user_status=UserStatus.ACTIVE,
        role_keys=("custom-manager",),
        capability_keys=frozenset({"knowledge.kb.manage"}),
        authorization_revision=1,
    )
    authorizer.assert_can_operate(
        authorization=scoped_manager,
        kb_id="kb-a",
        required_capability="knowledge.kb.manage",
    )
    with pytest.raises(KnowledgeBaseOperationsError) as owner_without_capability:
        authorizer.assert_can_operate(
            authorization=owner,
            kb_id="kb-a",
            required_capability="knowledge.kb.manage",
        )
    with pytest.raises(KnowledgeBaseOperationsError) as wrong_kb:
        authorizer.assert_can_operate(
            authorization=scoped_manager,
            kb_id="kb-b",
            required_capability="knowledge.kb.manage",
        )
    with pytest.raises(KnowledgeBaseOperationsError) as unscoped:
        authorizer.assert_can_operate(
            authorization=owner,
            kb_id=None,
            required_capability="knowledge.kb.manage",
        )

    assert wrong_kb.value.code == "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"
    assert unscoped.value.code == "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"
    assert owner_without_capability.value.code == "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"


class _Identities:
    def __init__(
        self,
        users: dict[str, StoredUser],
        sessions: dict[str, StoredSession] | None = None,
        capabilities: dict[str, frozenset[str]] | None = None,
    ) -> None:
        self.users = users
        self.sessions = sessions or {}
        self._capabilities = capabilities or {}
        self.roles = SimpleNamespace(resolve_user_authorization=self._resolve_authorization)

    def get_user(self, user_id: str) -> StoredUser | None:
        return self.users.get(user_id)

    def get_session(self, session_id: str) -> StoredSession | None:
        return self.sessions.get(session_id)

    def _resolve_authorization(self, user_id: str) -> object:
        return SimpleNamespace(capability_keys=self._capabilities.get(user_id, frozenset()))


def _stored_user(user_id: str, role: UserRole, *, active: bool = True) -> StoredUser:
    return StoredUser(
        user_id=user_id,
        username=user_id,
        display_name=user_id,
        email=None,
        department=None,
        role=role,
        password_hash="not-exposed",
        is_active=active,
        must_change_password=False,
        failed_login_count=0,
        locked_until=None,
        last_login_at=NOW,
        created_at=NOW,
        updated_at=NOW,
        created_by="system",
    )


def test_release_authorizer_reopens_identity_owner_and_rejects_legacy_credentials() -> None:
    registry = InMemoryKnowledgeRegistry()
    registry.create("kb-a", "A", owner_actor_id="owner-a")
    identities = _Identities(
        {
            "admin-1": _stored_user("admin-1", UserRole.ADMIN),
            "owner-a": _stored_user("owner-a", UserRole.ANALYST),
            "inactive-admin": _stored_user("inactive-admin", UserRole.ADMIN, active=False),
        },
        {
            "session-admin": StoredSession(
                session_id="session-admin",
                user_id="admin-1",
                created_at=NOW,
                expires_at=NOW + timedelta(hours=1),
                revoked_at=None,
            ),
            "session-owner": StoredSession(
                session_id="session-owner",
                user_id="owner-a",
                created_at=NOW,
                expires_at=NOW + timedelta(hours=1),
                revoked_at=None,
            ),
            "session-inactive": StoredSession(
                session_id="session-inactive",
                user_id="inactive-admin",
                created_at=NOW,
                expires_at=NOW + timedelta(hours=1),
                revoked_at=None,
            ),
        },
        capabilities={
            "admin-1": frozenset({"knowledge.release.activate", "system.platform.manage"}),
            "owner-a": frozenset({"knowledge.release.activate"}),
        },
    )
    strict = RegistryIdentityKnowledgeBaseReleaseAuthorizer(
        registry=registry,
        identities=identities,
        clock=_Clock(),
    )
    compatible = RegistryIdentityKnowledgeBaseReleaseAuthorizer(
        registry=registry,
        identities=identities,
        clock=_Clock(),
    )

    strict.assert_can_switch(
        kb_id="kb-a",
        actor_id="admin-1",
        action="activate",
        credential_kind="auth_session",
        auth_session_id="session-admin",
    )
    strict.assert_can_switch(
        kb_id="kb-a",
        actor_id="owner-a",
        action="rollback",
        credential_kind="auth_session",
        auth_session_id="session-owner",
    )
    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
        compatible.assert_can_switch(
            kb_id="kb-a",
            actor_id="deployment-principal",
            action="activate",
            credential_kind="legacy_api_key",
            auth_session_id=None,
        )
    for actor_id, action, credential_kind, auth_session_id in (
        ("legacy-api-key", "activate", "legacy_api_key", None),
        ("inactive-admin", "activate", "auth_session", "session-inactive"),
        ("owner-a", "delete", "auth_session", "session-owner"),
    ):
        with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
            strict.assert_can_switch(
                kb_id="kb-a",
                actor_id=actor_id,
                action=action,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
            )


class _ApiService:
    def __init__(self) -> None:
        self.switches: list[dict[str, object]] = []
        self.profile_builds: list[object] = []
        self.workflow_calls: list[tuple[str, object]] = []

    def list_change_jobs(self, **_: object) -> tuple[KnowledgeBaseChangeJob, ...]:
        return (_queued_job("kb-a", "job-a"),)

    def get_change_job(self, kb_id: str, job_id: str, **_: object) -> KnowledgeBaseChangeJob:
        if (kb_id, job_id) != ("kb-a", "job-a"):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_CHANGE_JOB_NOT_FOUND")
        return _queued_job(kb_id, job_id)

    def claim_change_jobs(self, **_: object) -> tuple[object, ...]:
        job = _queued_job("kb-a", "job-a").model_copy(
            update={"status": "running", "attempt_count": 1, "started_at": NOW}
        )
        return (
            KnowledgeBaseChangeJobLease(
                lease_id="lease-a",
                worker_id="worker-a",
                job=job,
                fencing_token=1,
                claimed_at=NOW,
                expires_at=NOW + timedelta(seconds=30),
            ),
        )

    def retry_change_job(self, *_: object, **__: object) -> KnowledgeBaseChangeJob:
        return _queued_job("kb-a", "job-a")

    def cancel_change_job(self, *_: object, **__: object) -> KnowledgeBaseChangeJob:
        return _queued_job("kb-a", "job-a").model_copy(
            update={"status": "cancelled", "completed_at": NOW, "updated_at": NOW}
        )

    def recover_expired_change_jobs(self, **_: object) -> tuple[object, ...]:
        return ()

    def list_releases(self, kb_id: str, **_: object) -> tuple[KnowledgeBaseRelease, ...]:
        return _ReleaseStore().list_releases(kb_id, limit=100)

    def list_activation_events(
        self, kb_id: str, **_: object
    ) -> tuple[KnowledgeBaseActivationEvent, ...]:
        return _ReleaseStore().list_activation_events(kb_id, limit=100)

    def validate_release(self, kb_id: str, release_id: str, **_: object) -> object:
        return KnowledgeBaseReleaseValidationResult(
            kb_id=kb_id,
            release_id=release_id,
            status="valid",
            reason_code=None,
        )

    def create_profile_draft(self, request: object, **_: object) -> KnowledgeBaseProfileDraft:
        self.workflow_calls.append(("draft", request))
        return KnowledgeBaseProfileDraft(
            profile_draft_id="draft-server",
            kb_id=request.kb_id,
            name=request.name,
            description=request.description,
            routing_terms=request.routing_terms,
            business_domains=request.business_domains,
            entity_types=request.entity_types,
            created_at=NOW,
            created_by="admin-1",
        )

    def publish_profile_version(self, request: object, **_: object) -> KnowledgeBaseProfileVersion:
        self.workflow_calls.append(("profile", request))
        return KnowledgeBaseProfileVersion(
            profile_version_id="profile-server",
            kb_id=request.kb_id,
            version=1,
            name="Procurement",
            description="Approved profile",
            routing_terms=("procurement",),
            approved_by="admin-1",
            approved_at=NOW,
            retain_until=NOW + timedelta(days=361),
        )

    def build_candidate_indexes(
        self, request: object, **_: object
    ) -> KnowledgeBaseCandidateIndexBuildResult:
        self.workflow_calls.append(("indexes", request))
        manifest_hash = request.expected_content_manifest_hash
        return KnowledgeBaseCandidateIndexBuildResult(
            document_index_version=KnowledgeBaseDocumentIndexVersion(
                document_index_version_id="document-index-server",
                kb_id=request.kb_id,
                content_version_id=request.content_version_id,
                version=1,
                status="ready",
                content_manifest_hash=manifest_hash,
                artifact_hash="1" * 64,
                embedding_fingerprint="server-fingerprint",
                chunk_count=0,
                created_at=NOW,
                ready_at=NOW,
                retain_until=NOW + timedelta(days=361),
            ),
            table_fact_index_version=KnowledgeBaseTableFactIndexVersion(
                table_fact_index_version_id="table-index-server",
                kb_id=request.kb_id,
                content_version_id=request.content_version_id,
                version=1,
                status="ready",
                content_manifest_hash=manifest_hash,
                artifact_hash="2" * 64,
                fact_count=0,
                created_at=NOW,
                ready_at=NOW,
                retain_until=NOW + timedelta(days=361),
            ),
            document_artifact=DocumentIndexArtifactInspectionV1(
                kb_id=request.kb_id,
                content_version_id=request.content_version_id,
                content_manifest_hash=manifest_hash,
                artifact_hash="1" * 64,
                chunk_count=0,
                embedded_chunk_count=0,
            ),
            table_fact_artifact=TableFactIndexArtifactInspectionV1(
                kb_id=request.kb_id,
                content_version_id=request.content_version_id,
                content_manifest_hash=manifest_hash,
                artifact_hash="2" * 64,
                fact_count=0,
            ),
        )

    def build_release_candidate(self, request: object, **_: object) -> KnowledgeBaseRelease:
        self.workflow_calls.append(("release", request))
        return KnowledgeBaseRelease(
            release_id="release-server",
            kb_id=request.kb_id,
            release_number=2,
            status="ready",
            content_version_id=request.content_version_id,
            document_index_version_id=request.document_index_version_id,
            table_fact_index_version_id=request.table_fact_index_version_id,
            profile_version_id=request.profile_version_id,
            profile_index_version_id=request.profile_index_version_id,
            created_at=NOW,
            ready_at=NOW,
            retain_until=NOW + timedelta(days=361),
        )

    def build_profile_index(self, request: object, **_: object) -> object:
        self.profile_builds.append(request)
        return KnowledgeBaseProfileIndexVersion(
            profile_index_version_id="profile-index-server",
            version=7,
            status="ready",
            members=request.members,
            artifact_hash="a" * 64,
            embedding_fingerprint="server-fingerprint",
            created_at=NOW - timedelta(minutes=1),
            ready_at=NOW,
            retain_until=NOW + timedelta(days=361),
        )

    def switch_release(self, **values: object) -> KnowledgeBaseActivationEvent:
        self.switches.append(values)
        request = SimpleNamespace(
            activation_event_id="api-event",
            **values,
        )
        return _event_from_request(request, str(values["action"]))


def _client(service: object) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_knowledge_base_operations_service] = lambda: service
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: SimpleNamespace(
        user_id="admin-1",
        role="admin",
        session_id="session-admin",
        credential_kind="auth_session",
    )
    app.dependency_overrides[get_authorization_context_or_api_key] = lambda: ADMIN_CONTEXT
    return TestClient(app)


def test_admin_api_exposes_jobs_history_validation_activate_and_rollback() -> None:
    service = _ApiService()
    client = _client(service)

    assert client.get("/api/admin/knowledge-base-operations/jobs").status_code == 200
    job_payload = client.get("/api/admin/knowledge-base-operations/jobs/kb-a/job-a").json()
    assert job_payload["change_job_id"] == "job-a"
    assert "idempotency_key" not in job_payload
    assert "change" not in job_payload
    assert "internal_error_ref" not in str(job_payload)
    lease_payload = client.post(
        "/api/admin/knowledge-base-operations/jobs/claim",
        json={"kb_id": "kb-a", "worker_id": "worker-a", "limit": 1},
    ).json()[0]
    assert lease_payload["fencing_token"] == 1
    assert lease_payload["job"]["target_document_id"] == "doc-job-a"
    assert "idempotency_key" not in str(lease_payload)
    assert "display_name" not in str(lease_payload)
    assert "revision_id" not in str(lease_payload)
    assert (
        client.post(
            "/api/admin/knowledge-base-operations/jobs/kb-a/job-a/retry",
            json={"worker_id": "worker-a", "lease_id": "lease-a", "fencing_token": 1},
        ).status_code
        == 200
    )
    assert (
        client.post("/api/admin/knowledge-base-operations/jobs/kb-a/job-a/cancel").json()["status"]
        == "cancelled"
    )
    assert (
        client.post(
            "/api/admin/knowledge-base-operations/jobs/recover",
            json={"kb_id": "kb-a", "limit": 10},
        ).json()
        == []
    )
    assert (
        client.get("/api/admin/knowledge-base-operations/kb/kb-a/releases").json()[0]["release_id"]
        == "release-1"
    )
    assert (
        client.get("/api/admin/knowledge-base-operations/kb/kb-a/activation-events").json()[0][
            "activation_event_id"
        ]
        == "event-existing"
    )
    assert (
        client.post(
            "/api/admin/knowledge-base-operations/kb/kb-a/releases/release-1/validate"
        ).json()["status"]
        == "valid"
    )
    profile_index = client.post(
        "/api/admin/knowledge-base-operations/profile-indexes/build",
        json={
            "members": [{"kb_id": "kb-a", "profile_version_id": "profile-1"}],
            "model_access_snapshot_id": "snapshot-1",
            "network_mode": "connected",
        },
    )
    assert profile_index.status_code == 200
    assert profile_index.json()["profile_index_version_id"] == "profile-index-server"
    assert service.profile_builds[0].model_dump() == {
        "schema_version": "knowledge-base-profile-index-build-operation.v2",
        "members": ({"kb_id": "kb-a", "profile_version_id": "profile-1"},),
        "model_access_snapshot_id": "snapshot-1",
        "network_mode": "connected",
    }
    payload = {
        "release_id": "release-1",
        "expected_active_release_id": None,
        "expected_row_version": 0,
        "reason": "approved",
    }
    assert (
        client.post(
            "/api/admin/knowledge-base-operations/kb/kb-a/activate", json=payload
        ).status_code
        == 200
    )
    rollback = {**payload, "expected_active_release_id": "release-2"}
    assert (
        client.post(
            "/api/admin/knowledge-base-operations/kb/kb-a/rollback", json=rollback
        ).status_code
        == 200
    )
    assert service.switches[0]["actor_id"] == "admin-1"

    self_reported_actor = client.post(
        "/api/admin/knowledge-base-operations/kb/kb-a/activate",
        json={**payload, "actor_id": "attacker"},
    )
    assert self_reported_actor.status_code == 422
    assert all(call["actor_id"] == "admin-1" for call in service.switches)


def test_admin_api_exposes_explicit_logical_only_release_build_workflow() -> None:
    service = _ApiService()
    client = _client(service)

    draft = client.post(
        "/api/admin/knowledge-base-operations/kb/kb-a/profile-drafts",
        json={
            "name": "Procurement",
            "description": "Approved profile",
            "routing_terms": ["procurement"],
            "business_domains": [],
            "entity_types": [],
            "expected_active_release_id": None,
            "expected_row_version": 0,
        },
    )
    assert draft.status_code == 200
    draft_hash = draft.json()["draft_hash"]
    assert len(draft_hash) == 64
    profile = client.post(
        "/api/admin/knowledge-base-operations/kb/kb-a/profile-versions/publish",
        json={
            "profile_draft_id": "draft-server",
            "expected_profile_draft_hash": draft_hash,
            "human_confirmed": True,
            "expected_active_release_id": None,
            "expected_row_version": 0,
        },
    )
    indexes = client.post(
        "/api/admin/knowledge-base-operations/kb/kb-a/candidate-indexes/build",
        json={
            "content_version_id": "content-1",
            "expected_content_manifest_hash": "3" * 64,
            "model_access_snapshot_id": "model-snapshot-1",
            "network_mode": "connected",
            "expected_active_release_id": None,
            "expected_row_version": 0,
        },
    )
    release = client.post(
        "/api/admin/knowledge-base-operations/kb/kb-a/releases/build",
        json={
            "content_version_id": "content-1",
            "document_index_version_id": "document-index-server",
            "table_fact_index_version_id": "table-index-server",
            "profile_version_id": "profile-server",
            "profile_index_version_id": "profile-index-server",
            "expected_active_release_id": None,
            "expected_row_version": 0,
        },
    )

    assert (draft.status_code, profile.status_code, indexes.status_code, release.status_code) == (
        200,
        200,
        200,
        200,
    )
    rendered = str((draft.json(), profile.json(), indexes.json(), release.json())).lower()
    assert "backend_ref" not in rendered
    assert "collection" not in rendered
    assert [item[0] for item in service.workflow_calls] == [
        "draft",
        "profile",
        "indexes",
        "release",
    ]
    assert service.workflow_calls[1][1].expected_profile_draft_hash == draft_hash


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        (
            "/api/admin/knowledge-base-operations/kb/kb-a/candidate-indexes/build",
            {
                "content_version_id": "content-1",
                "expected_content_manifest_hash": "3" * 64,
                "model_access_snapshot_id": "model-snapshot-1",
                "network_mode": "connected",
                "expected_active_release_id": None,
                "expected_row_version": 0,
                "backend_ref": "secret-collection",
            },
        ),
        (
            "/api/admin/knowledge-base-operations/kb/kb-a/releases/build",
            {
                "content_version_id": "content-1",
                "document_index_version_id": "document-index-1",
                "table_fact_index_version_id": "table-index-1",
                "profile_version_id": "profile-1",
                "profile_index_version_id": "profile-index-1",
                "expected_active_release_id": None,
                "expected_row_version": 0,
                "collection": "kb_default",
            },
        ),
    ],
)
def test_release_build_api_rejects_physical_backend_fields(
    path: str,
    payload: dict[str, object],
) -> None:
    service = _ApiService()

    response = _client(service).post(path, json=payload)

    assert response.status_code == 422
    assert service.workflow_calls == []


@pytest.mark.parametrize("field", ["embedding_fingerprint", "api_key"])
def test_candidate_build_accepts_only_the_frozen_snapshot_reference(field: str) -> None:
    service = _ApiService()
    response = _client(service).post(
        "/api/admin/knowledge-base-operations/kb/kb-a/candidate-indexes/build",
        json={
            "content_version_id": "content-1",
            "expected_content_manifest_hash": "3" * 64,
            "model_access_snapshot_id": "model-snapshot-1",
            "network_mode": "connected",
            "expected_active_release_id": None,
            "expected_row_version": 0,
            field: "client-controlled-value",
        },
    )

    assert response.status_code == 422
    assert service.workflow_calls == []


def test_api_maps_only_allowlisted_operation_errors() -> None:
    response = _client(_ApiService()).get(
        "/api/admin/knowledge-base-operations/jobs/kb-secret/missing"
    )

    assert response.status_code == 404
    assert response.json() == {
        "detail": {
            "code": "KNOWLEDGE_BASE_CHANGE_JOB_NOT_FOUND",
            "message": "knowledge base operation rejected",
        }
    }
    assert "kb-secret" not in response.text


def test_profile_update_requires_one_member_and_exact_active_content():
    service = _ApiService()
    client = _client(service)
    path = "/api/admin/knowledge-base-operations/profile-indexes/build"
    expected = dict(
        expected_active_release_id="release-1",
        expected_row_version=3,
        expected_content_version_id="content-1",
        expected_content_manifest_hash="a" * 64,
    )
    body = dict(
        members=[dict(kb_id="kb-a", profile_version_id="profile-2")],
        model_access_snapshot_id="snapshot-1",
        network_mode="connected",
        profile_update=expected,
    )
    assert client.post(path, json=body).status_code == 200
    assert service.profile_builds[0].profile_update.model_dump() == expected
    assert client.post(path, json=body | {"profile_update": {}}).status_code == 422
    body["members"].append(dict(kb_id="kb-b", profile_version_id="profile-3"))
    assert client.post(path, json=body).status_code == 422
    assert len(service.profile_builds) == 1


def test_profile_build_api_returns_503_when_flag_bound_builder_is_unavailable(
    tmp_path: Path,
) -> None:
    service, _ = _service(_change_store(tmp_path))

    response = _client(service).post(
        "/api/admin/knowledge-base-operations/profile-indexes/build",
        json={
            "members": [{"kb_id": "kb-a", "profile_version_id": "profile-1"}],
            "model_access_snapshot_id": "snapshot-1",
            "network_mode": "connected",
        },
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("profile_index_version_id", "attacker-global-id"),
        ("version", 999),
        ("embedding_fingerprint", "attacker-model"),
        ("started_at", NOW.isoformat()),
        ("retain_until", (NOW + timedelta(days=999)).isoformat()),
    ],
)
def test_profile_build_api_rejects_client_control_of_global_metadata(
    field: str,
    value: object,
) -> None:
    service = _ApiService()
    response = _client(service).post(
        "/api/admin/knowledge-base-operations/profile-indexes/build",
        json={
            "members": [{"kb_id": "kb-a", "profile_version_id": "profile-1"}],
            "model_access_snapshot_id": "snapshot-1",
            "network_mode": "connected",
            field: value,
        },
    )

    assert response.status_code == 422
    assert service.profile_builds == []


def test_create_app_includes_routes_and_authenticates_before_missing_service() -> None:
    app = create_app()
    path = "/api/admin/knowledge-base-operations/jobs"
    assert path in app.openapi()["paths"]
    app.state.knowledge_base_operations_service = None
    app.state.knowledge_base_operations_service_provider = lambda: SimpleNamespace(
        knowledge_base_operations_service=None
    )

    def unauthenticated() -> object:
        raise HTTPException(status_code=401, detail="authentication required")

    app.dependency_overrides[require_authenticated_or_api_key] = unauthenticated
    with TestClient(app) as client:
        assert client.get(path).status_code == 401
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: SimpleNamespace(
        user_id="admin-1", role=UserRole.ADMIN
    )
    with TestClient(app) as client:
        missing = client.get(path)
    assert missing.status_code == 503
    assert missing.json()["detail"]["code"] == "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE"


def test_release_build_route_authenticates_before_flag_off_missing_service() -> None:
    app = create_app()
    path = "/api/admin/knowledge-base-operations/kb/kb-a/releases/build"
    assert (
        "/api/admin/knowledge-base-operations/kb/{kb_id}/releases/build" in app.openapi()["paths"]
    )
    app.state.knowledge_base_operations_service = None
    app.state.knowledge_base_operations_service_provider = lambda: SimpleNamespace(
        knowledge_base_operations_service=None
    )
    payload = {
        "content_version_id": "content-1",
        "document_index_version_id": "document-index-1",
        "table_fact_index_version_id": "table-index-1",
        "profile_version_id": "profile-1",
        "profile_index_version_id": "profile-index-1",
        "expected_active_release_id": None,
        "expected_row_version": 0,
    }

    def unauthenticated() -> object:
        raise HTTPException(status_code=401, detail="authentication required")

    app.dependency_overrides[require_authenticated_or_api_key] = unauthenticated
    with TestClient(app) as client:
        assert client.post(path, json=payload).status_code == 401
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: SimpleNamespace(
        user_id="admin-1",
        role=UserRole.ADMIN,
        session_id="session-admin",
        credential_kind="auth_session",
    )
    with TestClient(app) as client:
        missing = client.post(path, json=payload)
    assert missing.status_code == 503
    assert missing.json()["detail"]["code"] == "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE"


def test_release_build_route_maps_viewer_denial_and_cross_kb_conflict() -> None:
    class _RejectedWorkflow(_ApiService):
        def __init__(self, code: str) -> None:
            super().__init__()
            self.code = code

        def build_release_candidate(self, request: object, **_: object) -> KnowledgeBaseRelease:
            raise KnowledgeBaseOperationsError(self.code)

    payload = {
        "content_version_id": "content-1",
        "document_index_version_id": "document-index-1",
        "table_fact_index_version_id": "table-index-1",
        "profile_version_id": "profile-1",
        "profile_index_version_id": "profile-index-1",
        "expected_active_release_id": None,
        "expected_row_version": 0,
    }
    forbidden = _client(_RejectedWorkflow("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")).post(
        "/api/admin/knowledge-base-operations/kb/kb-a/releases/build",
        json=payload,
    )
    conflict = _client(_RejectedWorkflow("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")).post(
        "/api/admin/knowledge-base-operations/kb/kb-a/releases/build",
        json=payload,
    )

    assert forbidden.status_code == 403
    assert conflict.status_code == 409


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        (
            "/api/admin/knowledge-base-operations/kb/kb-a/profile-drafts",
            {
                "name": "Profile",
                "description": "Approved profile",
                "routing_terms": [],
                "business_domains": [],
                "entity_types": [],
                "expected_row_version": 0,
            },
        ),
        (
            "/api/admin/knowledge-base-operations/kb/kb-a/profile-versions/publish",
            {
                "profile_draft_id": "draft-1",
                "expected_profile_draft_hash": "a" * 64,
                "human_confirmed": True,
                "expected_row_version": 0,
            },
        ),
        (
            "/api/admin/knowledge-base-operations/kb/kb-a/candidate-indexes/build",
            {
                "content_version_id": "content-1",
                "expected_content_manifest_hash": "b" * 64,
                "model_access_snapshot_id": "model-snapshot-1",
                "network_mode": "connected",
                "expected_row_version": 0,
            },
        ),
        (
            "/api/admin/knowledge-base-operations/kb/kb-a/releases/build",
            {
                "content_version_id": "content-1",
                "document_index_version_id": "document-index-1",
                "table_fact_index_version_id": "table-index-1",
                "profile_version_id": "profile-1",
                "profile_index_version_id": "profile-index-1",
                "expected_row_version": 0,
            },
        ),
    ],
)
def test_each_kb_workflow_requires_explicit_expected_active_release(
    path: str,
    payload: dict[str, object],
) -> None:
    service = _ApiService()

    response = _client(service).post(path, json=payload)

    assert response.status_code == 422
    assert service.workflow_calls == []


def test_create_app_scoped_manager_is_exactly_kb_scoped(tmp_path: Path) -> None:
    change_store = _change_store(tmp_path)
    change_store.create_bound("kb-a", _queued_job("kb-a", "job-a"), request_fingerprint="a" * 64)
    registry = InMemoryKnowledgeRegistry()
    registry.create("kb-a", "A", owner_actor_id="owner-a")
    registry.create("kb-b", "B", owner_actor_id="owner-b")
    service = KnowledgeBaseOperationsService(
        change_store=change_store,
        release_store=_ReleaseStore(),
        release_service=_SwitchService(),
        release_validator=_Validator(),
        authorizer=RegistryKnowledgeBaseOperationsAuthorizer(registry),
        clock=_Clock(),
        id_factory=_Ids(),
    )
    app = create_app()
    app.state.knowledge_base_operations_service = service
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: SimpleNamespace(
        user_id="owner-a", role=UserRole.ANALYST
    )
    app.dependency_overrides[get_authorization_context_or_api_key] = lambda: _authorization_context(
        "owner-a", frozenset({"knowledge.kb.manage"})
    )

    with TestClient(app) as client:
        allowed = client.get("/api/admin/knowledge-base-operations/jobs", params={"kb_id": "kb-a"})
        denied = client.get("/api/admin/knowledge-base-operations/jobs", params={"kb_id": "kb-b"})

    assert allowed.status_code == 200
    assert denied.status_code == 403


def test_create_app_validate_activate_and_rollback_use_temp_sqlite_cas(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'release-ops.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    identities = IdentityStore(sessions)
    admin = identities.create_user(
        username="release-admin",
        display_name="Release Admin",
        password_hash="test-only",
        role=UserRole.ADMIN,
        email=None,
        department="operations",
        must_change_password=False,
        created_by="test",
        now=NOW,
    )
    auth_session = identities.create_session(
        user_id=admin.user_id,
        token_hash="2" * 64,
        expires_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    registry.create("kb-1", "One", owner_actor_id=admin.user_id)
    version_store = SqliteKnowledgeBaseVersionStore(sessions, clock=_Clock())
    lineage = _lineage("kb-1")
    _add_lineage(version_store, lineage)
    version_store.add_release(
        "kb-1",
        lineage["release"].model_copy(update={"release_id": "release-2", "release_number": 2}),
    )
    validator = _Validator()
    release_service = KnowledgeBaseReleaseService(
        store=version_store,
        validator=validator,
        authorizer=RegistryIdentityKnowledgeBaseReleaseAuthorizer(
            registry=registry,
            identities=identities,
            clock=_Clock(),
        ),
        clock=_Clock(),
    )
    operations = KnowledgeBaseOperationsService(
        change_store=SqliteKnowledgeBaseChangeStore(sessions),
        release_store=version_store,
        release_service=release_service,
        release_validator=validator,
        authorizer=RegistryKnowledgeBaseOperationsAuthorizer(registry),
        clock=_Clock(),
        id_factory=_Ids(),
    )
    app = create_app()
    app.state.knowledge_base_operations_service = operations
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: SimpleNamespace(
        user_id=admin.user_id,
        role=UserRole.ADMIN,
        session_id=auth_session.session_id,
        credential_kind="auth_session",
    )
    app.dependency_overrides[get_authorization_context_or_api_key] = lambda: _authorization_context(
        admin.user_id,
        frozenset(
            {
                "knowledge.kb.manage",
                "knowledge.release.manage",
                "knowledge.release.activate",
            }
        ),
    )

    with TestClient(app) as client:
        validation = client.post(
            "/api/admin/knowledge-base-operations/kb/kb-1/releases/release-1/validate"
        )
        first = client.post(
            "/api/admin/knowledge-base-operations/kb/kb-1/activate",
            json={
                "release_id": "release-1",
                "expected_active_release_id": None,
                "expected_row_version": 0,
                "reason": "initial",
            },
        )
        second = client.post(
            "/api/admin/knowledge-base-operations/kb/kb-1/activate",
            json={
                "release_id": "release-2",
                "expected_active_release_id": "release-1",
                "expected_row_version": 1,
                "reason": "upgrade",
            },
        )
        rollback = client.post(
            "/api/admin/knowledge-base-operations/kb/kb-1/rollback",
            json={
                "release_id": "release-1",
                "expected_active_release_id": "release-2",
                "expected_row_version": 2,
                "reason": "rollback",
            },
        )

    assert validation.status_code == 200 and validation.json()["status"] == "valid"
    assert first.status_code == second.status_code == rollback.status_code == 200
    assert version_store.get_active_release("kb-1").release_id == "release-1"
    assert len(version_store.list_activation_events("kb-1", limit=10)) == 3


class _NoSessionIdentity:
    def authenticate(self, _token: object) -> None:
        return None


@pytest.mark.parametrize(
    ("configured_key", "provided_key", "expected_status"),
    [("real-deployment-key", "real-deployment-key", 403), ("change_me", "change_me", 401)],
)
def test_api_key_credentials_cannot_switch_releases(
    configured_key: str,
    provided_key: str,
    expected_status: int,
) -> None:
    registry = InMemoryKnowledgeRegistry()
    releases = _ReleaseStore()
    validator = _Validator()
    release_service = KnowledgeBaseReleaseService(
        store=releases,
        validator=validator,
        authorizer=RegistryIdentityKnowledgeBaseReleaseAuthorizer(
            registry=registry,
            identities=_Identities({}),
        ),
        clock=_Clock(),
    )
    operations = KnowledgeBaseOperationsService(
        change_store=SimpleNamespace(),
        release_store=releases,
        release_service=release_service,
        release_validator=validator,
        authorizer=RegistryKnowledgeBaseOperationsAuthorizer(registry),
        clock=_Clock(),
        id_factory=_Ids(),
    )
    app = FastAPI()
    app.include_router(router)
    app.state.knowledge_base_operations_service = operations
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        api_key=configured_key,
        auth_cookie_name="v2_session",
    )
    app.dependency_overrides[get_identity_service] = lambda: _NoSessionIdentity()

    with TestClient(app) as client:
        response = client.post(
            "/api/admin/knowledge-base-operations/kb/kb-a/activate",
            headers={"X-API-Key": provided_key},
            json={
                "release_id": "release-1",
                "expected_active_release_id": None,
                "expected_row_version": 0,
                "reason": "deployment activation",
            },
        )

    assert response.status_code == expected_status
    if expected_status == 403:
        assert response.json()["detail"]["code"] == "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"


def test_cli_uses_server_authentication_and_never_accepts_actor_id(monkeypatch, capsys) -> None:
    calls: list[object] = []
    monkeypatch.setattr(
        release_cli,
        "get_settings",
        lambda: SimpleNamespace(api_key="configured-deployment-key"),
    )
    monkeypatch.setattr(
        release_cli,
        "_request",
        lambda **values: calls.append(values) or [{"release_id": "release-1"}],
    )

    assert release_cli.main(["history", "--kb-id", "kb-a"]) == 0
    assert "actor" not in str(calls[0])
    assert "release-1" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        release_cli.main(
            ["activate", "--kb-id", "kb-a", "--release-id", "release-1", "--actor-id", "x"]
        )
