from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Event

import pytest
from sqlalchemy import func, select

from app.application.knowledge_base.knowledge_base_release_service import (
    KnowledgeBaseReleaseActivationRequest,
    KnowledgeBaseReleaseService,
)
from app.domain.knowledge_base.errors import KnowledgeBaseActivationConflict
from app.domain.knowledge_base.releases import (
    KnowledgeBaseRelease,
    KnowledgeBaseReleaseAuthorizationBinding,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import (
    AuthSessionRow,
    KnowledgeBaseActivationEventRow,
    KnowledgeBaseRow,
    OutboxRow,
    RoleRow,
    UserRow,
    UserRoleAssignmentRow,
)
from app.tests.test_sqlite_knowledge_base_version_store import _add_lineage, _lineage


_NOW = datetime(2026, 8, 16, 1, 0, tzinfo=timezone.utc)


class _Validator:
    def validate(self, _release: KnowledgeBaseRelease) -> object:
        return object()


class _Authorizer:
    def assert_can_switch(
        self,
        *,
        kb_id: str,
        actor_id: str,
        action: str,
        credential_kind: str,
        auth_session_id: str | None,
    ) -> KnowledgeBaseReleaseAuthorizationBinding:
        assert kb_id == "kb-1"
        assert actor_id == "admin-1"
        assert action == "activate"
        assert credential_kind == "auth_session"
        assert auth_session_id == "session-admin"
        return KnowledgeBaseReleaseAuthorizationBinding(
            actor_id=actor_id,
            action="activate",
            credential_kind="auth_session",
            auth_session_id="session-admin",
        )


@pytest.mark.parametrize("round_number", range(10))
def test_two_concurrent_initial_activations_have_exactly_one_winner(
    tmp_path: Path,
    round_number: int,
) -> None:
    db_path = tmp_path / f"activation-concurrency-{round_number}.db"
    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteKnowledgeBaseVersionStore(sessions, clock=lambda: _NOW)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    _add_lineage(store, lineage)
    store.add_release(
        "kb-1",
        lineage["release"].model_copy(update={"release_id": "release-2", "release_number": 2}),
    )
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
                token_hash="b" * 64,
                user_id="admin-1",
                created_at=_NOW,
                expires_at=_NOW.replace(hour=2),
                last_seen_at=_NOW,
            )
        )
        admin_role = session.scalar(select(RoleRow).where(RoleRow.role_key == "admin"))
        assert admin_role is not None
        session.add(
            UserRoleAssignmentRow(
                assignment_id="assignment-admin-role",
                user_id="admin-1",
                role_id=admin_role.role_id,
                valid_from=None,
                valid_until=None,
                assigned_by="system",
                assign_reason="concurrency test formal assignment",
                created_at=_NOW,
                updated_at=_NOW,
            )
        )
    start = Event()

    def attempt(candidate: str) -> str:
        local_engine = make_engine(f"sqlite:///{db_path}")
        local_store = SqliteKnowledgeBaseVersionStore(
            make_session_factory(local_engine), clock=lambda: _NOW
        )
        service = KnowledgeBaseReleaseService(
            store=local_store,
            validator=_Validator(),
            authorizer=_Authorizer(),
            clock=lambda: _NOW,
        )
        start.wait(timeout=5)
        try:
            service.activate(
                KnowledgeBaseReleaseActivationRequest(
                    activation_event_id=f"event-{candidate}",
                    kb_id="kb-1",
                    release_id=candidate,
                    expected_active_release_id=None,
                    expected_row_version=0,
                    actor_id="admin-1",
                    reason="concurrency test",
                    credential_kind="auth_session",
                    auth_session_id="session-admin",
                )
            )
        except KnowledgeBaseActivationConflict:
            return "conflict"
        return "activated"

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(attempt, candidate) for candidate in ("release-1", "release-2")]
        start.set()
        outcomes = [future.result(timeout=10) for future in futures]

    assert sorted(outcomes) == ["activated", "conflict"]
    with sessions() as session:
        kb = session.get(KnowledgeBaseRow, "kb-1")
        assert kb.active_release_id in {"release-1", "release-2"}
        assert kb.row_version == 1
        assert (
            session.scalar(select(func.count()).select_from(KnowledgeBaseActivationEventRow)) == 1
        )
        assert session.scalar(select(func.count()).select_from(OutboxRow)) == 1
