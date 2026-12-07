from __future__ import annotations

from datetime import datetime, timedelta, timezone
from importlib import import_module
from pathlib import Path
from typing import Callable

import pytest
from sqlalchemy import func, select, text

from app.application.knowledge_base.knowledge_base_release_service import (
    KnowledgeBaseReleaseActivationRequest,
    KnowledgeBaseReleaseService,
)
from app.application.knowledge_base.knowledge_base_operations_service import (
    RegistryIdentityKnowledgeBaseReleaseAuthorizer,
)
from app.domain.knowledge_base.errors import (
    KnowledgeBaseActivationConflict,
    KnowledgeBaseActivationAuthorizationDenied,
    KnowledgeBaseEmergencyDisabledError,
    KnowledgeBaseReleaseError,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseRelease,
    KnowledgeBaseReleaseAuthorizationBinding,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import (
    KnowledgeBaseActivationEventRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseRow,
    OutboxRow,
    AuthSessionRow,
    RoleCapabilityRow,
    RoleRow,
    UserRoleAssignmentRow,
    UserRow,
)
from app.tests.test_sqlite_knowledge_base_version_store import _add_lineage, _lineage


_NOW = datetime(2026, 8, 16, 1, 0, tzinfo=timezone.utc)


class _Validator:
    def __init__(self, after_validate: Callable[[], None] | None = None) -> None:
        self.seen: list[str] = []
        self.reject: set[str] = set()
        self.after_validate = after_validate

    def validate(self, release: KnowledgeBaseRelease) -> object:
        self.seen.append(release.release_id)
        if release.release_id in self.reject:
            raise KnowledgeBaseReleaseError("RELEASE_ARTIFACT_INCOMPLETE")
        if self.after_validate is not None:
            self.after_validate()
        return object()


class _Authorizer:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, str, str]] = []

    def assert_can_switch(
        self,
        *,
        kb_id: str,
        actor_id: str,
        action: str,
        credential_kind: str,
        auth_session_id: str | None,
    ) -> KnowledgeBaseReleaseAuthorizationBinding:
        self.calls.append((kb_id, actor_id, action))
        if self.error is not None:
            raise self.error
        assert credential_kind == "auth_session"
        assert auth_session_id == "session-admin"
        return KnowledgeBaseReleaseAuthorizationBinding(
            actor_id=actor_id,
            action=action,
            credential_kind="auth_session",
            auth_session_id="session-admin",
        )


class _TrackingStore:
    def __init__(self, delegate: SqliteKnowledgeBaseVersionStore) -> None:
        self.delegate = delegate
        self.calls = 0

    def get_release(self, kb_id: str, release_id: str) -> KnowledgeBaseRelease | None:
        self.calls += 1
        return self.delegate.get_release(kb_id, release_id)

    def activate_release_cas(self, *args: object, **kwargs: object) -> object:
        self.calls += 1
        return self.delegate.activate_release_cas(*args, **kwargs)


@pytest.mark.parametrize("action", ["activate", "rollback"])
def test_authorization_denial_precedes_validator_and_store_with_zero_writes(
    tmp_path: Path,
    action: str,
) -> None:
    store, sessions = _seed(tmp_path)
    tracked = _TrackingStore(store)
    validator = _Validator()
    authorizer = _Authorizer(KnowledgeBaseActivationAuthorizationDenied())
    service = KnowledgeBaseReleaseService(
        store=tracked,
        validator=validator,
        authorizer=authorizer,
        clock=lambda: _NOW,
    )
    request = _request(
        f"denied-{action}",
        "release-1" if action == "activate" else "release-2",
        None if action == "activate" else "release-1",
        0 if action == "activate" else 1,
    )

    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
        getattr(service, action)(request)

    assert authorizer.calls == [("kb-1", "admin-1", action)]
    assert validator.seen == []
    assert tracked.calls == 0
    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


def test_authorizer_internal_exception_is_sanitized_before_validator_or_store(
    tmp_path: Path,
) -> None:
    store, sessions = _seed(tmp_path)
    tracked = _TrackingStore(store)
    validator = _Validator()
    service = KnowledgeBaseReleaseService(
        store=tracked,
        validator=validator,
        authorizer=_Authorizer(RuntimeError("sensitive policy backend text")),
        clock=lambda: _NOW,
    )

    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied) as captured:
        service.activate(_request("denied-internal", "release-1", None, 0))

    assert str(captured.value) == "KNOWLEDGE_BASE_RELEASE_SWITCH_FORBIDDEN"
    assert validator.seen == []
    assert tracked.calls == 0
    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


def test_activation_atomically_switches_pointer_appends_event_and_safe_audit(
    tmp_path: Path,
) -> None:
    store, sessions = _seed(tmp_path)
    validator = _Validator()
    service = KnowledgeBaseReleaseService(
        store=store,
        validator=validator,
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )
    before = store.get_release("kb-1", "release-1")

    event = service.activate(_request("activate-1", "release-1", None, 0))

    assert event.action == "activate"
    assert event.previous_release_id is None
    assert event.release_id == "release-1"
    assert event.expected_row_version == 0
    assert event.resulting_row_version == 1
    assert event.occurred_at == _NOW
    assert event.retain_until == _NOW + timedelta(days=360)
    assert validator.seen == ["release-1"]
    assert store.get_release("kb-1", "release-1") == before
    with sessions() as session:
        kb = session.get(KnowledgeBaseRow, "kb-1")
        stored = session.get(KnowledgeBaseActivationEventRow, ("kb-1", "activate-1"))
        audits = session.scalars(select(OutboxRow).where(OutboxRow.kind == "release_op")).all()
        assert kb.active_release_id == "release-1"
        assert kb.migration_state == "release_v1"
        assert kb.row_version == 1
        assert kb.updated_at == _NOW.isoformat()
        assert stored is not None
        assert len(audits) == 1
        assert audits[0].payload_json == {
            "request_id": "activate-1",
            "workspace_trace_id": None,
            "ts": _NOW.isoformat(),
            "db_slot": "knowledge_base_control_plane",
            "query_id": "knowledge_base_release_activate",
            "release_id": "release-1",
            "source_version": "activate-1",
            "query_type": "release_op",
            "slot_keys": ["kb_id", "release_id", "row_version"],
            "row_count": 1,
            "outcome": "ok",
            "reason": "KNOWLEDGE_BASE_RELEASE_ACTIVATED",
            "latency_ms": 0,
            "schema_version": 1,
        }


def test_activation_conflict_does_not_change_pointer_event_or_audit(tmp_path: Path) -> None:
    store, sessions = _seed(tmp_path)
    service = KnowledgeBaseReleaseService(
        store=store,
        validator=_Validator(),
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )
    service.activate(_request("activate-1", "release-1", None, 0))

    with pytest.raises(KnowledgeBaseActivationConflict):
        service.activate(_request("activate-stale", "release-2", None, 0))

    _assert_control_state(sessions, pointer="release-1", row_version=1, events=1, audits=1)


@pytest.mark.parametrize("unsafe", ["kb_emergency", "document_tombstone", "document_emergency"])
def test_activation_rechecks_current_kb_and_document_safety_inside_cas(
    tmp_path: Path, unsafe: str
) -> None:
    store, sessions = _seed(tmp_path)

    def change_safety_after_artifact_preflight() -> None:
        with sessions.begin() as session:
            if unsafe == "kb_emergency":
                session.execute(
                    text("UPDATE knowledge_bases SET emergency_disabled=1 WHERE kb_id='kb-1'")
                )
            elif unsafe == "document_tombstone":
                session.execute(
                    text(
                        "UPDATE knowledge_base_documents SET tombstoned_at=:now "
                        "WHERE kb_id='kb-1' AND document_id='doc-1'"
                    ),
                    {"now": _NOW.isoformat()},
                )
            else:
                session.execute(
                    text(
                        "UPDATE knowledge_base_documents SET emergency_disabled=1 "
                        "WHERE kb_id='kb-1' AND document_id='doc-1'"
                    )
                )

    service = KnowledgeBaseReleaseService(
        store=store,
        validator=_Validator(change_safety_after_artifact_preflight),
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )

    expected = (
        KnowledgeBaseEmergencyDisabledError
        if unsafe == "kb_emergency"
        else KnowledgeBaseReleaseError
    )
    with pytest.raises(expected):
        service.activate(_request("activate-unsafe", "release-1", None, 0))

    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


@pytest.mark.parametrize(
    ("initial_role", "initial_owner", "mutation"),
    [
        ("admin", None, "deactivate"),
        ("admin", None, "downgrade"),
        ("admin", None, "revoke_session"),
        ("analyst", "owner-1", "change_owner"),
    ],
)
def test_activation_rechecks_identity_session_role_and_owner_inside_cas_with_zero_writes(
    tmp_path: Path,
    initial_role: str,
    initial_owner: str | None,
    mutation: str,
) -> None:
    store, sessions = _seed(tmp_path)
    with sessions.begin() as session:
        kb = session.get(KnowledgeBaseRow, "kb-1")
        kb.owner_actor_id = initial_owner
        session.add(
            UserRow(
                user_id="owner-1",
                username="owner-1",
                display_name="Owner",
                email=None,
                department=None,
                role=initial_role,
                password_hash="not-used",
                is_active=True,
                must_change_password=False,
                failed_login_count=0,
                created_at=_NOW,
                updated_at=_NOW,
                created_by="system",
            )
        )
        session.flush()
        session.add(
            AuthSessionRow(
                session_id="session-1",
                token_hash="1" * 64,
                user_id="owner-1",
                created_at=_NOW,
                expires_at=_NOW + timedelta(hours=1),
                last_seen_at=_NOW,
            )
        )
        if initial_role == "admin":
            _grant_release_activation(session, "owner-1", "owner-1-release-activation")

    def mutate_after_preflight() -> None:
        with sessions.begin() as session:
            if mutation == "deactivate":
                user = session.get(UserRow, "owner-1")
                user.status = "DISABLED"
                user.is_active = False
            elif mutation == "downgrade":
                assignment = session.get(
                    UserRoleAssignmentRow,
                    "owner-1-release-activation-assignment",
                )
                assert assignment is not None
                session.delete(assignment)
            elif mutation == "revoke_session":
                session.get(AuthSessionRow, "session-1").revoked_at = _NOW
            else:
                session.get(KnowledgeBaseRow, "kb-1").owner_actor_id = "owner-2"

    service = KnowledgeBaseReleaseService(
        store=store,
        validator=_Validator(mutate_after_preflight),
        authorizer=RegistryIdentityKnowledgeBaseReleaseAuthorizer(
            registry=SqliteKnowledgeRegistry(sessions),
            identities=IdentityStore(sessions),
            clock=lambda: _NOW,
        ),
        clock=lambda: _NOW,
    )
    request = _request("activate-auth-drift", "release-1", None, 0).model_copy(
        update={
            "actor_id": "owner-1",
            "credential_kind": "auth_session",
            "auth_session_id": "session-1",
        }
    )

    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
        service.activate(request)

    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


def test_artifact_validation_failure_rolls_back_all_activation_writes(tmp_path: Path) -> None:
    store, sessions = _seed(tmp_path)
    validator = _Validator()
    validator.reject.add("release-1")
    service = KnowledgeBaseReleaseService(
        store=store,
        validator=validator,
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )

    with pytest.raises(KnowledgeBaseReleaseError, match="RELEASE_ARTIFACT_INCOMPLETE"):
        service.activate(_request("activate-invalid", "release-1", None, 0))

    assert validator.seen == ["release-1"]
    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


def test_audit_write_failure_rolls_back_pointer_and_event(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, sessions = _seed(tmp_path)
    service = KnowledgeBaseReleaseService(
        store=store,
        validator=_Validator(),
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )
    module = import_module("app.infrastructure.persistence.sqlite_knowledge_base_version_store")

    def fail_audit(**_kwargs: object) -> object:
        raise RuntimeError("injected audit failure")

    monkeypatch.setattr(module, "OutboxRow", fail_audit)
    with pytest.raises(RuntimeError, match="injected audit failure"):
        service.activate(_request("activate-audit-fail", "release-1", None, 0))

    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


def test_transaction_rejects_non_ready_release_even_if_preflight_accepts(tmp_path: Path) -> None:
    store, sessions = _seed(tmp_path)
    ready = store.get_release("kb-1", "release-1")
    assert ready is not None
    building = ready.model_copy(
        update={
            "release_id": "release-building",
            "release_number": 3,
            "status": "building",
            "ready_at": None,
        }
    )
    store.add_release("kb-1", building)
    service = KnowledgeBaseReleaseService(
        store=store,
        validator=_Validator(),
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )

    with pytest.raises(KnowledgeBaseReleaseError, match="BINDING_INVALID"):
        service.activate(_request("activate-building", "release-building", None, 0))

    _assert_control_state(
        sessions,
        pointer=None,
        row_version=0,
        events=0,
        audits=0,
        releases=3,
    )


def test_atomic_store_rejects_activation_event_with_short_retention(tmp_path: Path) -> None:
    store, sessions = _seed(tmp_path)
    event = KnowledgeBaseActivationEvent(
        activation_event_id="short-retention",
        kb_id="kb-1",
        action="activate",
        previous_release_id=None,
        release_id="release-1",
        expected_row_version=0,
        resulting_row_version=1,
        actor_id="admin-1",
        reason="invalid short retention",
        occurred_at=_NOW,
        retain_until=_NOW + timedelta(days=1),
    )

    with pytest.raises(KnowledgeBaseReleaseError, match="RETENTION_TOO_SHORT"):
        store.activate_release_cas(
            "kb-1",
            event,
            expected_active_release_id=None,
            authorization=KnowledgeBaseReleaseAuthorizationBinding(
                actor_id="admin-1",
                action="activate",
                credential_kind="legacy_api_key",
            ),
        )

    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


def test_atomic_store_rejects_directly_constructed_legacy_binding_with_zero_writes(
    tmp_path: Path,
) -> None:
    store, sessions = _seed(tmp_path)
    event = KnowledgeBaseActivationEvent(
        activation_event_id="legacy-direct",
        kb_id="kb-1",
        action="activate",
        previous_release_id=None,
        release_id="release-1",
        expected_row_version=0,
        resulting_row_version=1,
        actor_id="deployment-principal",
        reason="must be refused inside CAS",
        occurred_at=_NOW,
        retain_until=_NOW + timedelta(days=360),
    )

    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
        store.activate_release_cas(
            "kb-1",
            event,
            expected_active_release_id=None,
            authorization=KnowledgeBaseReleaseAuthorizationBinding(
                actor_id="deployment-principal",
                action="activate",
                credential_kind="legacy_api_key",
            ),
        )

    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


def test_atomic_store_uses_current_time_not_old_event_for_session_expiry(
    tmp_path: Path,
) -> None:
    store, sessions = _seed(tmp_path)
    with sessions.begin() as session:
        session.get(AuthSessionRow, "session-admin").expires_at = _NOW - timedelta(minutes=1)
    event = KnowledgeBaseActivationEvent(
        activation_event_id="expired-session-old-event",
        kb_id="kb-1",
        action="activate",
        previous_release_id=None,
        release_id="release-1",
        expected_row_version=0,
        resulting_row_version=1,
        actor_id="admin-1",
        reason="old audit time must not revive an expired session",
        occurred_at=_NOW - timedelta(hours=2),
        retain_until=_NOW - timedelta(hours=2) + timedelta(days=360),
    )

    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
        store.activate_release_cas(
            "kb-1",
            event,
            expected_active_release_id=None,
            authorization=KnowledgeBaseReleaseAuthorizationBinding(
                actor_id="admin-1",
                action="activate",
                credential_kind="auth_session",
                auth_session_id="session-admin",
            ),
        )

    _assert_control_state(sessions, pointer=None, row_version=0, events=0, audits=0)


def test_rollback_reactivates_historical_ready_release_without_modifying_it(
    tmp_path: Path,
) -> None:
    store, sessions = _seed(tmp_path)
    validator = _Validator()
    service = KnowledgeBaseReleaseService(
        store=store,
        validator=validator,
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )
    service.activate(_request("activate-1", "release-1", None, 0))
    service.activate(_request("activate-2", "release-2", "release-1", 1))
    historical = store.get_release("kb-1", "release-1")

    event = service.rollback(_request("rollback-1", "release-1", "release-2", 2))

    assert event.action == "rollback"
    assert event.previous_release_id == "release-2"
    assert event.resulting_row_version == 3
    assert store.get_release("kb-1", "release-1") == historical
    assert validator.seen == ["release-1", "release-2", "release-1"]
    _assert_control_state(sessions, pointer="release-1", row_version=3, events=3, audits=3)


def test_rollback_rejects_ready_release_that_was_never_previously_active(
    tmp_path: Path,
) -> None:
    store, sessions = _seed(tmp_path)
    validator = _Validator()
    service = KnowledgeBaseReleaseService(
        store=store,
        validator=validator,
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )
    service.activate(_request("activate-1", "release-1", None, 0))

    with pytest.raises(
        KnowledgeBaseReleaseError,
        match="ROLLBACK_TARGET_NOT_PREVIOUSLY_ACTIVE",
    ):
        service.rollback(_request("rollback-never-active", "release-2", "release-1", 1))

    assert validator.seen == ["release-1", "release-2"]
    _assert_control_state(sessions, pointer="release-1", row_version=1, events=1, audits=1)


def test_rollback_revalidates_target_artifacts_and_keeps_current_release_on_failure(
    tmp_path: Path,
) -> None:
    store, sessions = _seed(tmp_path)
    validator = _Validator()
    service = KnowledgeBaseReleaseService(
        store=store,
        validator=validator,
        authorizer=_Authorizer(),
        clock=lambda: _NOW,
    )
    service.activate(_request("activate-1", "release-1", None, 0))
    service.activate(_request("activate-2", "release-2", "release-1", 1))
    validator.reject.add("release-1")

    with pytest.raises(KnowledgeBaseReleaseError, match="RELEASE_ARTIFACT_INCOMPLETE"):
        service.rollback(_request("rollback-invalid", "release-1", "release-2", 2))

    _assert_control_state(sessions, pointer="release-2", row_version=2, events=2, audits=2)


def _seed(tmp_path: Path) -> tuple[SqliteKnowledgeBaseVersionStore, object]:
    engine = make_engine(f"sqlite:///{tmp_path / 'activation.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteKnowledgeBaseVersionStore(sessions, clock=lambda: _NOW)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    _add_lineage(store, lineage)
    release_two = lineage["release"].model_copy(
        update={"release_id": "release-2", "release_number": 2}
    )
    store.add_release("kb-1", release_two)
    with sessions.begin() as session:
        session.add(
            UserRow(
                user_id="admin-1",
                username="admin-1",
                display_name="Admin",
                email=None,
                department=None,
                role="admin",
                password_hash="not-used",
                is_active=True,
                must_change_password=False,
                failed_login_count=0,
                created_at=_NOW,
                updated_at=_NOW,
                created_by="system",
            )
        )
        session.flush()
        session.add(
            AuthSessionRow(
                session_id="session-admin",
                token_hash="a" * 64,
                user_id="admin-1",
                created_at=_NOW,
                expires_at=_NOW + timedelta(hours=1),
                last_seen_at=_NOW,
            )
        )
        _grant_release_activation(session, "admin-1", "admin-1-release-activation")
    return store, sessions


def _grant_release_activation(session: object, user_id: str, prefix: str) -> None:
    session.add(
        RoleRow(
            role_id=prefix,
            role_key=prefix,
            name="Test Release Activation",
            description="Test-only formal capability fixture",
            role_type="CUSTOM",
            status="ACTIVE",
            protected=False,
            version=1,
            created_at=_NOW,
            created_by="test",
            updated_at=_NOW,
            updated_by="test",
        )
    )
    session.flush()
    session.add(
        RoleCapabilityRow(
            role_id=prefix,
            capability_key="knowledge.release.activate",
            assigned_at=_NOW,
            assigned_by="test",
            reason="Test-only formal capability fixture",
        )
    )
    session.flush()
    session.add(
        UserRoleAssignmentRow(
            assignment_id=f"{prefix}-assignment",
            user_id=user_id,
            role_id=prefix,
            valid_from=None,
            valid_until=None,
            assigned_by="test",
            assign_reason="Test-only formal capability fixture",
            created_at=_NOW,
            updated_at=_NOW,
        )
    )


def _request(
    event_id: str,
    release_id: str,
    expected_active_release_id: str | None,
    expected_row_version: int,
) -> KnowledgeBaseReleaseActivationRequest:
    return KnowledgeBaseReleaseActivationRequest(
        activation_event_id=event_id,
        kb_id="kb-1",
        release_id=release_id,
        expected_active_release_id=expected_active_release_id,
        expected_row_version=expected_row_version,
        actor_id="admin-1",
        reason="approved release switch",
        credential_kind="auth_session",
        auth_session_id="session-admin",
    )


def _assert_control_state(
    sessions: object,
    *,
    pointer: str | None,
    row_version: int,
    events: int,
    audits: int,
    releases: int = 2,
) -> None:
    with sessions() as session:
        kb = session.get(KnowledgeBaseRow, "kb-1")
        assert kb.active_release_id == pointer
        assert kb.row_version == row_version
        assert (
            session.scalar(select(func.count()).select_from(KnowledgeBaseActivationEventRow))
            == events
        )
        assert session.scalar(select(func.count()).select_from(OutboxRow)) == audits
        assert session.scalar(select(func.count()).select_from(KnowledgeBaseReleaseRow)) == releases
