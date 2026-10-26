"""Synthetic-only persistence/encryption checks; never use configured provider keys."""

import base64
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from alembic import command
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.model_access_secrets import (
    ModelAccessCipher,
    ModelAccessSecretProvider,
    ModelAccessSecretUnavailable,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_model_access_store import (
    ModelAccessScope,
    ModelAccessStoreError,
    SQLiteModelAccessStore,
)
from app.infrastructure.persistence.tables import (
    ModelAccessAuditRow,
    ModelAccessCredentialRow,
    ModelAccessReleaseRow,
)
from app.tests.test_resource_authorization_v2_migration import _alembic_config

SCOPE = ModelAccessScope("synthetic-workspace", "synthetic-profile")
ACTOR = {"actor_id": "test-admin", "request_id": "request-1", "trace_id": "trace-1"}
KEY = base64.b64encode(b"s" * 32).decode()
SECRET = "synthetic-provider-secret-not-real"


@pytest.fixture
def storage(tmp_path):
    path = tmp_path / "model-access.db"
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SQLiteModelAccessStore(sessions, ModelAccessCipher(KEY, "test-key"))
    yield store, sessions, engine, path
    engine.dispose()


def _draft():
    return {
        "connections": [{"connection_id": "connection-1", "revision": 1}],
        "models": [],
        "purpose_bindings": [],
        "search_service": None,
    }


def _save(store, revision=0, payload=None, secret=SECRET):
    return store.save_draft(
        SCOPE, revision, payload or _draft(), credentials={"connection-1": secret}, **ACTOR
    )


def _publish(store, draft=1, activation=0):
    return store.publish(SCOPE, draft, activation, change_reason="synthetic validation", **ACTOR)


def test_draft_secret_rotation_scoped_reads_and_restart(storage):
    store, sessions, engine, path = storage
    assert store.get_draft(SCOPE) is None
    assert store.get_state(SCOPE)["activation_revision"] == 0
    first = _save(store)
    ref1 = first["connections"][0]["credential_ref"]
    provider = ModelAccessSecretProvider(store, SCOPE, "connection-1")
    assert provider.get(ref1) == SECRET
    release, state = _publish(store)
    second = _save(store, 1, first, "synthetic-rotated-secret")
    ref2 = second["connections"][0]["credential_ref"]
    assert ref2 != ref1
    assert second["connections"][0]["credential_revision"] == 2
    assert provider.get(ref1) == SECRET  # pinned old task still resolves its key
    assert provider.get(ref2) == "synthetic-rotated-secret"
    assert store.get_release(SCOPE, release["release_id"]) == release
    assert store.get_state(SCOPE) == state  # saving is not publishing
    for other in (
        ModelAccessScope("other", SCOPE.data_profile_id),
        ModelAccessScope(SCOPE.workspace_id, "other"),
    ):
        assert store.get_draft(other) is None
        assert store.get_release(other, release["release_id"]) is None
        assert store.list_releases(other)["items"] == []
        with pytest.raises(ModelAccessSecretUnavailable):
            ModelAccessSecretProvider(store, other, "connection-1").get(ref1)
    with pytest.raises(ModelAccessSecretUnavailable):
        ModelAccessSecretProvider(store, SCOPE, "other-connection").get(ref1)
    with pytest.raises(ModelAccessSecretUnavailable):
        provider.get("ARBITRARY_ENV_VARIABLE")
    engine.dispose()
    restarted = SQLiteModelAccessStore(sessions, ModelAccessCipher(KEY, "test-key"))
    assert restarted.get_draft(SCOPE) == second
    assert restarted.get_state(SCOPE) == state
    assert SECRET.encode() not in path.read_bytes()
    assert b"synthetic-rotated-secret" not in path.read_bytes()


def test_compare_and_swap_publish_rollback_disable_and_immutable_history(storage):
    store, sessions, engine, _ = storage
    _save(store)
    release, state = _publish(store)
    for draft, activation in ((1, 0), (0, 1)):
        with pytest.raises(ModelAccessStoreError, match="MODEL_RELEASE_CONFLICT"):
            _publish(store, draft, activation)
    with pytest.raises(ModelAccessStoreError, match="MODEL_DRAFT_CONFLICT"):
        _save(store)
    disabled = store.set_connection_disabled(
        SCOPE, "connection-1", True, 1, reason="revoked", **ACTOR
    )
    assert disabled["disabled_connection_ids"] == ["connection-1"]
    with pytest.raises(ModelAccessStoreError, match="MODEL_CONNECTION_DISABLED"):
        store.read_secret(SCOPE, "connection-1", release["connections"][0]["credential_ref"])
    assert (
        store.read_secret_for_administration(
            SCOPE, "connection-1", release["connections"][0]["credential_ref"]
        )
        == SECRET
    )
    with pytest.raises(ModelAccessSecretUnavailable):
        store.read_secret_for_administration(
            ModelAccessScope("other", SCOPE.data_profile_id),
            "connection-1",
            release["connections"][0]["credential_ref"],
        )
    assert store.get_state(SCOPE) == disabled
    restored_release, restored_state = store.rollback(
        SCOPE,
        release["release_id"],
        2,
        change_reason="rollback",
        **ACTOR,
    )
    assert restored_release["release_id"] != release["release_id"]
    assert restored_release["connections"] == release["connections"]
    assert restored_state["disabled_connection_ids"] == ["connection-1"]
    assert store.get_release(SCOPE, release["release_id"]) == release
    page = store.list_releases(SCOPE, limit=1)
    assert len(page["items"]) == 1 and page["next_cursor"]
    assert store.list_releases(SCOPE, limit=1, cursor=page["next_cursor"])["items"] == [release]
    for table in ("model_access_releases", "model_access_credentials", "model_access_audit"):
        with pytest.raises(IntegrityError, match="immutable"), engine.begin() as connection:
            connection.execute(text(f"DELETE FROM {table}"))
    with sessions() as session:
        audit = list(session.scalars(select(ModelAccessAuditRow)))
        assert len(audit) == 4
        assert all(item.actor_id == ACTOR["actor_id"] for item in audit)
        assert all(item.request_id == ACTOR["request_id"] for item in audit)


def test_freeze_is_immutable_and_activation_is_a_separate_cas(storage):
    store, _, _, _ = storage
    _save(store)

    frozen = store.freeze_draft(SCOPE, 1, change_reason="build synthetic indexes", **ACTOR)

    assert store.get_state(SCOPE)["active_release_id"] is None
    assert store.get_state(SCOPE)["activation_revision"] == 0
    assert store.get_release(SCOPE, frozen["release_id"]) == frozen
    _save(store, 1, _draft(), "synthetic-rotated-after-freeze")
    assert store.get_release(SCOPE, frozen["release_id"]) == frozen

    release, state = store.activate_frozen_release(
        SCOPE,
        frozen["release_id"],
        0,
        change_reason="synthetic indexes ready",
        **ACTOR,
    )

    assert release == frozen
    assert state["active_release_id"] == frozen["release_id"]
    assert state["activation_revision"] == 1
    with pytest.raises(ModelAccessStoreError, match="MODEL_RELEASE_CONFLICT"):
        store.activate_frozen_release(
            SCOPE,
            frozen["release_id"],
            0,
            change_reason="stale activation",
            **ACTOR,
        )


def test_parallel_publish_has_one_winner_across_stores(storage):
    store, sessions, _, _ = storage
    _save(store)
    barrier = Barrier(2)

    def publish():
        other = SQLiteModelAccessStore(sessions)
        barrier.wait(timeout=5)
        try:
            return _publish(other)[0]["release_id"]
        except ModelAccessStoreError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: publish(), range(2)))
    assert results.count("MODEL_RELEASE_CONFLICT") == 1
    assert len(store.list_releases(SCOPE)["items"]) == 1
    assert store.get_state(SCOPE)["activation_revision"] == 1


def test_audit_failure_rolls_back_draft_secret_and_release(storage):
    store, sessions, engine, _ = storage

    def fail_audit(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO model_access_audit"):
            raise RuntimeError("synthetic audit unavailable")

    event.listen(engine, "before_cursor_execute", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="audit unavailable"):
            _save(store)
        assert store.get_draft(SCOPE) is None
        with sessions() as session:
            assert session.scalar(select(ModelAccessCredentialRow)) is None
    finally:
        event.remove(engine, "before_cursor_execute", fail_audit)
    _save(store)
    event.listen(engine, "before_cursor_execute", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="audit unavailable"):
            _publish(store)
        assert store.get_state(SCOPE)["activation_revision"] == 0
        assert store.list_releases(SCOPE)["items"] == []
    finally:
        event.remove(engine, "before_cursor_execute", fail_audit)


def test_cipher_authenticates_scope_connection_revision_key_and_ciphertext(storage):
    store, sessions, _, _ = storage
    result = _save(store)
    ref = result["connections"][0]["credential_ref"]
    with sessions() as session:
        row = session.get(ModelAccessCredentialRow, ref)
    cipher = ModelAccessCipher(KEY, "test-key")
    for scope, connection, revision, key_id, ciphertext in (
        (
            ModelAccessScope("other", SCOPE.data_profile_id),
            "connection-1",
            1,
            row.key_id,
            row.ciphertext,
        ),
        (
            ModelAccessScope(SCOPE.workspace_id, "other"),
            "connection-1",
            1,
            row.key_id,
            row.ciphertext,
        ),
        (SCOPE, "other", 1, row.key_id, row.ciphertext),
        (SCOPE, "connection-1", 2, row.key_id, row.ciphertext),
        (SCOPE, "connection-1", 1, "wrong-key", row.ciphertext),
        (
            SCOPE,
            "connection-1",
            1,
            row.key_id,
            row.ciphertext[:-1] + bytes([row.ciphertext[-1] ^ 1]),
        ),
    ):
        with pytest.raises(ModelAccessSecretUnavailable):
            cipher.decrypt(scope, connection, revision, key_id, row.nonce, ciphertext)
    with pytest.raises(ModelAccessSecretUnavailable):
        SQLiteModelAccessStore(sessions).read_secret(SCOPE, "connection-1", ref)
    with pytest.raises(ModelAccessSecretUnavailable):
        ModelAccessCipher("not-base64", "test-key")
    with pytest.raises(ModelAccessSecretUnavailable):
        ModelAccessCipher(None, "test-key").encrypt(SCOPE, "connection-1", 1, SECRET)


def test_test_and_catalog_records_are_isolated_and_audited(storage):
    store, sessions, _, _ = storage
    test_result = {"test_id": "synthetic-test", "status": "passed"}
    store.record_connection_test(SCOPE, "opaque-fingerprint", test_result, **ACTOR)
    assert store.find_connection_test(SCOPE, "opaque-fingerprint") == test_result
    catalog = {"catalog_version": "v1", "entries": [], "refresh_state": "fresh"}
    store.save_catalog(SCOPE, "provider", None, catalog, **ACTOR)
    assert store.get_catalog(SCOPE, "provider") == catalog
    other = ModelAccessScope(SCOPE.workspace_id, "other")
    assert store.find_connection_test(other, "opaque-fingerprint") is None
    assert store.get_catalog(other, "provider") is None
    assert store.get_catalog(SCOPE, "provider", "connection") is None
    store.record_operation(SCOPE, "connection_test", "synthetic-test", "denied", **ACTOR)
    with sessions() as session:
        assert len(list(session.scalars(select(ModelAccessAuditRow)))) == 3


def test_migration_preserves_roles_roundtrips_empty_and_refuses_history_loss(tmp_path):
    path = tmp_path / "migration.db"
    config = _alembic_config(path)
    command.upgrade(config, "20260911_0043")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    with engine.connect() as connection:
        roles = connection.execute(
            text("SELECT * FROM role_capabilities ORDER BY role_id, capability_key")
        ).all()
    # Check this migration before later revisions intentionally change role grants.
    command.upgrade(config, "20260914_0044")
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT * FROM role_capabilities ORDER BY role_id, capability_key")
            ).all()
            == roles
        )
    command.upgrade(config, "head")
    init_db(engine)
    command.downgrade(config, "20260911_0043")
    command.upgrade(config, "head")
    sessions = make_session_factory(engine)
    store = SQLiteModelAccessStore(sessions, ModelAccessCipher(KEY, "test-key"))
    _save(store)
    _publish(store)
    with pytest.raises(RuntimeError, match="model access data exists"):
        command.downgrade(config, "20260911_0043")
    with sessions() as session:
        assert session.scalar(select(ModelAccessReleaseRow)) is not None
    with pytest.raises(IntegrityError, match="immutable"), engine.begin() as connection:
        connection.execute(text("DELETE FROM model_access_releases"))
    engine.dispose()
