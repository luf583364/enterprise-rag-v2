"""Synthetic network policy state and the real owned-session transaction boundary."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from alembic import command
from pydantic import ValidationError
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.domain.context.session_store import SessionIdUnavailable
from app.domain.network_policy.contracts import (
    EgressGrantCreateV1,
    SourceVersionRefV1,
    TurnAdmissionV1,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    NetworkPolicyStoreError,
    SQLiteNetworkPolicyStore,
)
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.persistence.tables import (
    EgressGrantRow,
    NetworkPolicyAuditRow,
    NetworkTurnAdmissionRow,
    SessionNetworkBindingRow,
    SessionRow,
)
from app.tests.test_resource_authorization_v2_migration import _alembic_config

SCOPE = NetworkPolicyScope("synthetic-workspace", "synthetic-profile-v1")
META = {"actor_id": "synthetic-owner", "request_id": "request-1", "trace_id": "trace-1"}
HASH = "a" * 64


@pytest.fixture
def storage(tmp_path):
    path = tmp_path / "network-policy.db"
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    yield SQLiteNetworkPolicyStore(sessions), sessions, engine, path
    engine.dispose()


def _session(store, *, session_id=None):
    return store.create_bound_session(
        SCOPE,
        session_type="qa",
        title="Synthetic conversation",
        answer_method="cloud",
        answer_model_entry_id=None,
        recipient_set_hash=HASH,
        session_id=session_id,
        **META,
    )


def test_topic_confirmation_single_use_scope_and_no_chat_grant(storage, monkeypatch):
    store, sessions, _, _ = storage
    args = dict(actor_id="admin", document_id="doc-7", proof=HASH, destination_id="model-1")
    token = store.topic_confirmation(SCOPE, **args, confirmation_id=None)
    for changed in ({"actor_id": "other"}, {"proof": "b" * 64}):
        with pytest.raises(NetworkPolicyStoreError, match="topic_confirmation_stale"):
            store.topic_confirmation(SCOPE, **{**args, **changed}, confirmation_id=token)

    def consume(_):
        try:
            store.topic_confirmation(SCOPE, **args, confirmation_id=token)
            return True
        except NetworkPolicyStoreError:
            return False

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(consume, range(2))) == [False, True]
    with sessions() as session:
        assert list(session.scalars(select(EgressGrantRow))) == []
    expired = store.topic_confirmation(SCOPE, **args, confirmation_id=None)
    from unittest.mock import Mock

    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime.now(UTC) + timedelta(minutes=6)
    monkeypatch.setattr(
        "app.infrastructure.persistence.sqlite_network_policy_store.datetime", clock
    )
    with pytest.raises(NetworkPolicyStoreError, match="topic_confirmation_stale"):
        store.topic_confirmation(SCOPE, **args, confirmation_id=expired)


def _grant_payload(**changes):
    return EgressGrantCreateV1.model_validate(
        {
            "source_kind": "document",
            "source_id": "synthetic-document",
            "source_version": "v1",
            "content_hash": HASH,
            "destination_id": "approved-provider",
            "destination_revision": 1,
            "purpose": "answer",
            "reason": "Synthetic approval",
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            **changes,
        }
    )


def test_bound_session_uses_existing_store_and_never_copies_history(storage):
    store, sessions, engine, _ = storage
    conversation, binding = _session(store)
    normal = SqliteSessionMessageStore(sessions)
    assert normal.list_sessions(actor_id=META["actor_id"]) == [conversation]
    assert (
        normal.context_history(
            session_id=conversation.session_id, actor_id=META["actor_id"], limit=20
        )
        == []
    )
    assert conversation.message_revision == 0
    assert store.get_binding(SCOPE, conversation.session_id, actor_id=META["actor_id"]) == binding
    for scope, actor in (
        (SCOPE, "different-owner"),
        (NetworkPolicyScope("other", SCOPE.data_profile_version), META["actor_id"]),
        (NetworkPolicyScope(SCOPE.workspace_id, "other-profile"), META["actor_id"]),
    ):
        assert store.get_binding(scope, conversation.session_id, actor_id=actor) is None
    with pytest.raises(SessionIdUnavailable):
        _session(store, session_id=conversation.session_id)
    with pytest.raises(IntegrityError, match="immutable"), engine.begin() as connection:
        connection.execute(text("UPDATE session_network_bindings SET payload='{}'"))
    normal.delete_session(session_id=conversation.session_id, actor_id=META["actor_id"])
    assert store.get_binding(SCOPE, conversation.session_id, actor_id=META["actor_id"]) is None
    with sessions() as session:
        assert session.get(SessionNetworkBindingRow, conversation.session_id) is not None
    with pytest.raises(SessionIdUnavailable):
        _session(store, session_id=conversation.session_id)
    assert normal.list_sessions(actor_id=META["actor_id"]) == []


def test_cutover_is_persistent_monotonic_and_not_erasable(storage):
    store, sessions, engine, _ = storage
    assert store.get_state(SCOPE) == {"revision": 1, "network_cutover_at": None}
    state = store.mark_cutover(SCOPE, 1, **META)
    assert state["revision"] == 2 and state["network_cutover_at"]
    assert store.mark_cutover(SCOPE, 2, **META) == state
    with pytest.raises(NetworkPolicyStoreError, match="revision_conflict"):
        store.mark_cutover(SCOPE, 1, **META)
    engine.dispose()
    assert SQLiteNetworkPolicyStore(sessions).get_state(SCOPE) == state
    assert (
        store.get_state(NetworkPolicyScope(SCOPE.workspace_id, "another-profile"))[
            "network_cutover_at"
        ]
        is None
    )
    for sql in (
        "UPDATE network_policy_state SET network_cutover_at=NULL",
        "UPDATE network_policy_state SET network_cutover_at='2099-01-01'",
        "DELETE FROM network_policy_state",
    ):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text(sql))


def test_scoped_grant_status_cas_preserves_identity_and_advances_policy(storage):
    store, sessions, engine, _ = storage
    grant = store.create_grant(SCOPE, _grant_payload(), **META)
    assert grant.status == "ACTIVE" and grant.revision == 1
    assert grant.workspace_id == SCOPE.workspace_id
    assert store.get_state(SCOPE)["revision"] == 2
    for other in (
        NetworkPolicyScope("other", SCOPE.data_profile_version),
        NetworkPolicyScope(SCOPE.workspace_id, "other"),
    ):
        assert store.get_grant(other, grant.grant_id) is None
        assert store.list_grants(other)["items"] == ()
        with pytest.raises(NetworkPolicyStoreError, match="egress_grant_not_found"):
            store.set_grant_status(other, grant.grant_id, 1, "REVOKED", **META)
        assert store.get_state(other)["revision"] == 1
    revoked = store.set_grant_status(SCOPE, grant.grant_id, 1, "REVOKED", **META)
    assert revoked.revoked_by == META["actor_id"] and revoked.revoked_at
    assert revoked.revision == 2 and revoked.source_version == grant.source_version
    assert store.get_state(SCOPE)["revision"] == 3
    with pytest.raises(NetworkPolicyStoreError, match="revision_conflict"):
        store.set_grant_status(SCOPE, grant.grant_id, 1, "ACTIVE", **META)
    reactivated = store.set_grant_status(SCOPE, grant.grant_id, 2, "ACTIVE", **META)
    assert reactivated.revoked_by is None and reactivated.revoked_at is None
    assert (
        reactivated.approved_at == grant.approved_at and reactivated.expires_at == grant.expires_at
    )
    assert store.get_state(SCOPE)["revision"] == 4
    assert store.list_grants(SCOPE, source_kind="document", source_id="synthetic-document")[
        "items"
    ] == (reactivated,)
    for sql in ("UPDATE egress_grants SET payload='{}'", "DELETE FROM egress_grants"):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text(sql))
    with sessions() as session:
        audit = list(session.scalars(select(NetworkPolicyAuditRow)))
        assert len(audit) == 3
        assert {row.policy_revision for row in audit} == {2, 3, 4}


def test_concurrent_revoke_has_one_cas_winner(storage):
    store, sessions, _, _ = storage
    grant = store.create_grant(SCOPE, _grant_payload(), **META)
    barrier = Barrier(2)

    def revoke(_):
        worker = SQLiteNetworkPolicyStore(sessions)
        barrier.wait(timeout=5)
        try:
            return worker.set_grant_status(SCOPE, grant.grant_id, 1, "REVOKED", **META).status
        except NetworkPolicyStoreError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(revoke, range(2)))
    assert sorted(results) == ["REVOKED", "revision_conflict"]
    assert store.get_state(SCOPE)["revision"] == 3


def test_admission_matches_owned_binding_request_hash_and_never_stores_text(storage):
    store, sessions, engine, path = storage
    conversation, binding = _session(store)
    admission = TurnAdmissionV1(
        source=SourceVersionRefV1(
            kind="conversation_turn", source_id="turn-1", version="v1", content_hash=HASH
        ),
        request_id=META["request_id"],
        session_id=conversation.session_id,
        network_binding_revision=binding.revision,
        recipient_set_hash=HASH,
        purposes=("answer",),
    )
    assert store.record_turn_admission(SCOPE, admission, **META) == admission
    assert store.record_turn_admission(SCOPE, admission, **META) == admission
    assert store.get_turn_admissions(
        SCOPE, conversation.session_id, META["request_id"], actor_id=META["actor_id"]
    ) == (admission,)
    assert store.get_source_turn_admissions(
        SCOPE, conversation.session_id, (admission.source,), actor_id=META["actor_id"]
    ) == (admission,)
    for change in ({"source_id": "other"}, {"version": "v2"}, {"content_hash": "b" * 64}):
        assert (
            store.get_source_turn_admissions(
                SCOPE,
                conversation.session_id,
                (admission.source.model_copy(update=change),),
                actor_id=META["actor_id"],
            )
            == ()
        )
    for scope, session_id, actor_id in (
        (
            NetworkPolicyScope("other", SCOPE.data_profile_version),
            conversation.session_id,
            META["actor_id"],
        ),
        (
            NetworkPolicyScope(SCOPE.workspace_id, "other"),
            conversation.session_id,
            META["actor_id"],
        ),
        (SCOPE, "other-session", META["actor_id"]),
        (SCOPE, conversation.session_id, "other-actor"),
    ):
        assert (
            store.get_source_turn_admissions(
                scope, session_id, (admission.source,), actor_id=actor_id
            )
            == ()
        )
    batched = tuple(
        admission.source.model_copy(update={"source_id": f"unused-{i}"}) for i in range(150)
    )
    assert store.get_source_turn_admissions(
        SCOPE, conversation.session_id, (*batched, admission.source), actor_id=META["actor_id"]
    ) == (admission,)
    assert (
        store.get_turn_admissions(
            SCOPE, conversation.session_id, "old-request", actor_id=META["actor_id"]
        )
        == ()
    )
    assert (
        store.get_turn_admissions(
            SCOPE, conversation.session_id, META["request_id"], actor_id="other"
        )
        == ()
    )
    for change in (
        {"recipient_set_hash": "b" * 64},
        {"network_binding_revision": 2},
        {"purposes": ("answer", "web_search")},
        {"request_id": "other-request"},
    ):
        with pytest.raises(NetworkPolicyStoreError, match="network_context_changed"):
            store.record_turn_admission(SCOPE, admission.model_copy(update=change), **META)
    with pytest.raises(ValidationError):
        TurnAdmissionV1.model_validate(
            {**admission.model_dump(), "input_text": "synthetic private input"}
        )
    with sessions() as session:
        assert len(list(session.scalars(select(NetworkTurnAdmissionRow)))) == 1
    with pytest.raises(IntegrityError, match="immutable"), engine.begin() as connection:
        connection.execute(text("DELETE FROM network_turn_admissions"))
    assert b"synthetic private input" not in path.read_bytes()


def test_audit_failure_rolls_back_bound_session_grant_cutover_and_revoke(storage):
    store, sessions, engine, _ = storage
    grant = store.create_grant(SCOPE, _grant_payload(), **META)
    before = store.get_state(SCOPE)

    def fail_audit(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO network_policy_audit"):
            raise OperationalError("synthetic audit", None, RuntimeError("synthetic failure"))

    event.listen(engine, "before_cursor_execute", fail_audit)
    try:
        for mutation in (
            lambda: _session(store, session_id="failed-session"),
            lambda: store.create_grant(SCOPE, _grant_payload(source_id="second-source"), **META),
            lambda: store.mark_cutover(SCOPE, before["revision"], **META),
            lambda: store.set_grant_status(SCOPE, grant.grant_id, 1, "REVOKED", **META),
        ):
            with pytest.raises(OperationalError):
                mutation()
            assert store.get_state(SCOPE) == before
        assert store.get_grant(SCOPE, grant.grant_id) == grant
        with sessions() as session:
            assert session.get(SessionRow, "failed-session") is None
            assert session.get(SessionNetworkBindingRow, "failed-session") is None
            assert len(list(session.scalars(select(EgressGrantRow)))) == 1
    finally:
        event.remove(engine, "before_cursor_execute", fail_audit)


def test_migration_preserves_existing_sessions_roles_and_refuses_cutover_loss(tmp_path):
    path = tmp_path / "migration.db"
    config = _alembic_config(path)
    command.upgrade(config, "20260914_0044")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    sessions = make_session_factory(engine)
    normal = SqliteSessionMessageStore(sessions)
    original = normal.create_session(
        actor_id="existing-owner", session_type="qa", title="Existing", session_id="existing"
    )
    with engine.connect() as connection:
        roles = connection.execute(
            text("SELECT * FROM role_capabilities ORDER BY role_id, capability_key")
        ).all()
    command.upgrade(config, "20260914_0045")
    store = SQLiteNetworkPolicyStore(sessions)
    assert store.get_binding(SCOPE, "existing", actor_id="existing-owner") is None
    assert store.get_state(SCOPE)["network_cutover_at"] is None
    assert normal.list_sessions(actor_id="existing-owner") == [original]
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT * FROM role_capabilities ORDER BY role_id, capability_key")
            ).all()
            == roles
        )
    command.downgrade(config, "20260914_0044")
    command.upgrade(config, "20260914_0045")
    store.mark_cutover(SCOPE, 1, **META)
    with pytest.raises(RuntimeError, match="network policy data exists"):
        command.downgrade(config, "20260914_0044")
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text("UPDATE network_policy_state SET network_cutover_at=NULL"))
    engine.dispose()
