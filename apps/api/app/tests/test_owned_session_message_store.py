from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app.api.sessions import resolve_session_principal
from app.application.bootstrap.container import get_container
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.context.session_store import (
    IdempotencyConflict,
    SessionNotFound,
    SessionRevisionConflict,
)
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_session_message_store import (
    SqliteSessionMessageStore,
)
from app.main import app

client = TestClient(app)


def _service(tmp_path: Path, *, actor_id: str | None, owned_mode: bool) -> SessionMessageService:
    engine = make_engine(f"sqlite:///{(tmp_path / 'sessions.db').as_posix()}")
    init_db(engine)
    return SessionMessageService(
        SqliteSessionMessageStore(make_session_factory(engine)),
        owned_mode=owned_mode,
        actor_id=actor_id,
    )


def _principal(user_id: str) -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id=user_id,
        username=user_id,
        display_name=user_id,
        email=None,
        department=None,
        role=UserRole.ANALYST,
        must_change_password=False,
        session_id=f"auth-{user_id}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def test_owned_store_isolates_actor_and_legacy_namespaces(tmp_path: Path) -> None:
    actor_a = _service(tmp_path, actor_id="actor-a", owned_mode=True)
    actor_b = _service(tmp_path, actor_id="actor-b", owned_mode=True)
    legacy = _service(tmp_path, actor_id=None, owned_mode=False)

    owned = actor_a.create_session(session_type="dialogue", title="A", session_id="owned-a")
    unowned = legacy.create_session(session_type="qa", title="Legacy", session_id="legacy-1")

    assert owned.owner_actor_id == "actor-a"
    assert unowned.owner_actor_id is None
    assert [item.session_id for item in actor_a.list_sessions()] == ["owned-a"]
    assert actor_b.list_sessions() == []
    assert [item.session_id for item in legacy.list_sessions()] == ["legacy-1"]

    for operation in (
        lambda: actor_b.list_messages("owned-a"),
        lambda: actor_b.rename_session("owned-a", "stolen"),
        lambda: actor_b.delete_session("owned-a"),
        lambda: actor_b.append_message(
            "owned-a",
            role="user",
            content="stolen",
            idempotency_key="b-1",
            expected_revision=0,
        ),
        lambda: legacy.list_messages("owned-a"),
    ):
        with pytest.raises(SessionNotFound):
            operation()


def test_owned_append_is_idempotent_and_does_not_advance_revision_twice(tmp_path: Path) -> None:
    service = _service(tmp_path, actor_id="actor-a", owned_mode=True)
    service.create_session(session_type="dialogue", title="A", session_id="owned-a")

    first = service.append_message(
        "owned-a",
        role="user",
        content="hello",
        request_id="request-1",
        idempotency_key="turn-1-user",
        expected_revision=0,
    )
    replay = service.append_message(
        "owned-a",
        role="user",
        content="hello",
        request_id="request-1",
        idempotency_key="turn-1-user",
        expected_revision=0,
    )

    assert first.idempotent_replay is False
    assert replay.idempotent_replay is True
    assert replay.message.message_id == first.message.message_id
    assert first.session_revision == replay.session_revision == 1
    assert service.current_revision("owned-a") == 1
    assert len(service.list_messages("owned-a")) == 1


def test_idempotency_payload_conflict_and_revision_conflict_do_not_write(tmp_path: Path) -> None:
    service = _service(tmp_path, actor_id="actor-a", owned_mode=True)
    service.create_session(session_type="dialogue", title="A", session_id="owned-a")
    service.append_message(
        "owned-a",
        role="user",
        content="first",
        idempotency_key="turn-1-user",
        expected_revision=0,
    )

    with pytest.raises(IdempotencyConflict):
        service.append_message(
            "owned-a",
            role="user",
            content="different payload",
            idempotency_key="turn-1-user",
            expected_revision=0,
        )

    with pytest.raises(SessionRevisionConflict) as conflict:
        service.append_message(
            "owned-a",
            role="assistant",
            content="stale",
            idempotency_key="turn-1-assistant",
            expected_revision=0,
        )

    assert conflict.value.expected_revision == 0
    assert conflict.value.current_revision == 1
    assert service.current_revision("owned-a") == 1
    assert [item.content for item in service.list_messages("owned-a")] == ["first"]


def test_structured_result_roundtrips_and_participates_in_idempotency(tmp_path: Path) -> None:
    service = _service(tmp_path, actor_id="actor-a", owned_mode=True)
    service.create_session(session_type="qa", title="A", session_id="owned-a")
    structured_result = {
        "version": "message-structured-result.v1",
        "blocks": [
            {
                "kind": "table",
                "payload": {
                    "type": "table",
                    "table_name": "销售订单明细",
                    "columns": ["订单号", "订单状态"],
                    "rows": [["RD3601803140042", "已完结"]],
                },
            }
        ],
    }

    first = service.append_message(
        "owned-a",
        role="assistant",
        content="查到 1 条记录。",
        structured_result=structured_result,
        idempotency_key="turn-1-assistant",
        expected_revision=0,
    )
    replay = service.append_message(
        "owned-a",
        role="assistant",
        content="查到 1 条记录。",
        structured_result=structured_result,
        idempotency_key="turn-1-assistant",
        expected_revision=0,
    )

    assert first.message.structured_result == structured_result
    assert service.list_messages("owned-a")[0].structured_result == structured_result
    assert replay.idempotent_replay is True
    with pytest.raises(IdempotencyConflict):
        service.append_message(
            "owned-a",
            role="assistant",
            content="查到 1 条记录。",
            structured_result={
                **structured_result,
                "blocks": [{"kind": "table", "payload": {"type": "table", "rows": []}}],
            },
            idempotency_key="turn-1-assistant",
            expected_revision=0,
        )


def test_enabled_api_returns_404_for_every_cross_actor_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "true")
    engine = make_engine(f"sqlite:///{(tmp_path / 'api-owned.db').as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(make_session_factory(engine))
    container = SimpleNamespace(session_message_store=store, state_sessions=None)
    current = {"principal": _principal("actor-a")}

    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    app.dependency_overrides[resolve_session_principal] = lambda: current["principal"]
    try:
        created = client.post(
            "/api/sessions",
            json={"session_id": "owned-a", "session_type": "dialogue", "title": "A"},
        )
        assert created.status_code == 201
        current["principal"] = _principal("actor-b")

        responses = [
            client.get("/api/sessions/owned-a/messages"),
            client.patch("/api/sessions/owned-a", json={"title": "stolen"}),
            client.post(
                "/api/sessions/owned-a/messages",
                json={
                    "role": "user",
                    "content": "stolen",
                    "idempotency_key": "b-1",
                    "expected_revision": 0,
                },
            ),
            client.delete("/api/sessions/owned-a"),
        ]

        assert all(response.status_code == 404 for response in responses)
        assert all(response.json()["detail"] == "session not found" for response in responses)
        assert client.get("/api/sessions").json() == []
    finally:
        app.dependency_overrides.clear()


def test_disabled_api_preserves_unowned_legacy_path_without_exposing_owned_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "false")
    engine = make_engine(f"sqlite:///{(tmp_path / 'api-legacy.db').as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(make_session_factory(engine))
    SessionMessageService(store, owned_mode=True, actor_id="actor-a").create_session(
        session_type="dialogue",
        title="private",
        session_id="owned-a",
    )
    container = SimpleNamespace(session_message_store=store, state_sessions=None)
    monkeypatch.setattr(
        "app.api.sessions.get_identity_service",
        lambda *_: (_ for _ in ()).throw(AssertionError("flag-off must not initialize identity")),
    )

    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    try:
        created = client.post(
            "/api/sessions",
            json={"session_id": "legacy-1", "session_type": "qa", "title": "legacy"},
        )
        appended = client.post(
            "/api/sessions/legacy-1/messages",
            json={"role": "user", "content": "old client payload"},
        )

        assert created.status_code == 201
        assert appended.status_code == 201
        assert appended.json()["ordinal"] is None
        assert [item["session_id"] for item in client.get("/api/sessions").json()] == ["legacy-1"]
        assert client.get("/api/sessions/owned-a/messages").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_enabled_api_requires_authenticated_principal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "true")
    engine = make_engine(f"sqlite:///{(tmp_path / 'api-auth.db').as_posix()}")
    init_db(engine)
    container = SimpleNamespace(
        session_message_store=SqliteSessionMessageStore(make_session_factory(engine)),
        state_sessions=None,
    )
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    app.dependency_overrides[resolve_session_principal] = lambda: None
    try:
        response = client.get("/api/sessions")
        assert response.status_code == 401
        assert response.json()["detail"] == "authentication required"
    finally:
        app.dependency_overrides.clear()


def test_enabled_api_keeps_old_client_payload_writable_with_atomic_ordinals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "true")
    engine = make_engine(f"sqlite:///{(tmp_path / 'api-compat.db').as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(make_session_factory(engine))
    container = SimpleNamespace(session_message_store=store, state_sessions=None)

    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    app.dependency_overrides[resolve_session_principal] = lambda: _principal("actor-a")
    try:
        created = client.post(
            "/api/sessions",
            json={"session_id": "owned-a", "session_type": "dialogue", "title": "A"},
        )
        user_message = client.post(
            "/api/sessions/owned-a/messages",
            json={"role": "user", "content": "old client payload"},
        )
        assistant_message = client.post(
            "/api/sessions/owned-a/messages",
            json={"role": "assistant", "content": "old client response"},
        )

        assert created.status_code == 201
        assert user_message.status_code == 201
        assert assistant_message.status_code == 201
        assert user_message.json()["ordinal"] == 1
        assert user_message.json()["session_revision"] == 1
        assert assistant_message.json()["ordinal"] == 2
        assert assistant_message.json()["session_revision"] == 2
        assert [
            item["content"] for item in client.get("/api/sessions/owned-a/messages").json()
        ] == ["old client payload", "old client response"]
    finally:
        app.dependency_overrides.clear()


def test_owned_write_rejects_partial_concurrency_fields(tmp_path: Path) -> None:
    service = _service(tmp_path, actor_id="actor-a", owned_mode=True)
    service.create_session(session_type="dialogue", title="A", session_id="owned-a")

    with pytest.raises(ValueError, match="require both"):
        service.append_message(
            "owned-a",
            role="user",
            content="partial",
            idempotency_key="message-1",
        )

    with pytest.raises(ValueError, match="require both"):
        service.append_message(
            "owned-a",
            role="user",
            content="partial",
            expected_revision=0,
        )


def test_compat_owned_append_concurrently_allocates_unique_ordinals(tmp_path: Path) -> None:
    service = _service(tmp_path, actor_id="actor-a", owned_mode=True)
    service.create_session(session_type="dialogue", title="A", session_id="owned-a")

    def append(index: int) -> tuple[int | None, int]:
        result = service.append_message(
            "owned-a",
            role="user",
            content=f"message-{index}",
        )
        return result.message.ordinal, result.session_revision

    with ThreadPoolExecutor(max_workers=4) as executor:
        revisions = list(executor.map(append, range(8)))

    assert sorted(revisions) == [(index, index) for index in range(1, 9)]
    assert service.current_revision("owned-a") == 8
    assert sorted(item.ordinal for item in service.list_messages("owned-a")) == list(range(1, 9))


def test_owned_session_migration_roundtrip_preserves_legacy_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "migration.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "20260717_0012")
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO chat_sessions "
                "(session_id, session_type, workspace_mode, title, created_at, updated_at) "
                "VALUES ('legacy-1', 'qa', 'knowledge', 'legacy', 't1', 't1')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO chat_messages "
                "(message_id, session_id, workspace_mode, role, content, created_at) "
                "VALUES ('message-1', 'legacy-1', 'knowledge', 'user', 'hello', 't1')"
            )
        )

    command.upgrade(cfg, "head")
    inspector = inspect(engine)
    session_columns = {item["name"] for item in inspector.get_columns("chat_sessions")}
    message_columns = {item["name"] for item in inspector.get_columns("chat_messages")}
    message_indexes = {item["name"] for item in inspector.get_indexes("chat_messages")}
    assert {
        "owner_actor_id",
        "message_revision",
        "active_correlation_id",
        "active_started_at",
    }.issubset(session_columns)
    assert {
        "ordinal",
        "idempotency_key",
        "actor_id",
        "delivery_status",
        "error_code",
        "structured_result_json",
    }.issubset(message_columns)
    assert {
        "uq_chat_messages_session_ordinal",
        "uq_chat_messages_session_idempotency",
    }.issubset(message_indexes)
    with engine.connect() as connection:
        session_row = connection.execute(
            text(
                "SELECT title, owner_actor_id, message_revision "
                "FROM chat_sessions WHERE session_id='legacy-1'"
            )
        ).one()
        message_row = connection.execute(
            text(
                "SELECT content, ordinal, idempotency_key, actor_id, structured_result_json "
                "FROM chat_messages WHERE message_id='message-1'"
            )
        ).one()
    assert tuple(session_row) == ("legacy", None, 0)
    assert tuple(message_row) == ("hello", None, None, None, None)

    command.downgrade(cfg, "20260717_0012")
    inspector = inspect(engine)
    assert "owner_actor_id" not in {item["name"] for item in inspector.get_columns("chat_sessions")}
    assert "ordinal" not in {item["name"] for item in inspector.get_columns("chat_messages")}
    assert "structured_result_json" not in {
        item["name"] for item in inspector.get_columns("chat_messages")
    }
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT content FROM chat_messages WHERE message_id='message-1'")
            ).scalar_one()
            == "hello"
        )

    command.upgrade(cfg, "head")
    assert _alembic_version(engine) == ScriptDirectory.from_config(cfg).get_current_head()


def _alembic_config(db_path: Path) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return cfg


def _alembic_version(engine) -> str:
    with engine.connect() as connection:
        return str(connection.execute(text("select version_num from alembic_version")).scalar_one())
