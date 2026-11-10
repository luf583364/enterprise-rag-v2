from dataclasses import replace
from datetime import UTC, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import get_identity_service
from app.api.sessions import router
from app.application.bootstrap.container import get_container
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import Settings, get_settings
from app.domain.identity.models import UserRole
from app.domain.observability.message_feedback import MessageFeedbackError, MessageFeedbackWrite
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_badcase import SqliteBadCaseStore
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.persistence.tables import (
    MessageFeedbackRow,
    UserActivityRow,
    MessageRow,
    UserRow,
    BadCaseRow,
)
from app.tests.test_operation_snapshot_api_v1 import _IdentityService, _principal


@pytest.fixture
def env(tmp_path, monkeypatch):
    database = tmp_path / "feedback.db"
    engine = make_engine(f"sqlite:///{database.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    identity = IdentityStore(sessions)
    actor = identity.create_user(
        username="reader",
        display_name="Reader",
        password_hash="test-hash",
        role=UserRole.VIEWER,
        email=None,
        department=None,
        must_change_password=False,
        created_by=None,
    )
    service = SessionMessageService(
        SqliteSessionMessageStore(sessions), owned_mode=True, actor_id=actor.user_id
    )
    service.create_session(session_type="dialogue", title="Synthetic", session_id="s1")
    service.begin_turn(
        "s1",
        correlation_id="c1",
        role="user",
        content="synthetic question",
        expected_revision=0,
        lease_seconds=300,
    )
    reply = service.complete_turn(
        "s1",
        correlation_id="c1",
        content="synthetic answer",
        citations=None,
        request_id="r1",
        expected_revision=1,
    )
    target = dict(actor_id=actor.user_id, session_id="s1", message_id=reply.message.message_id)
    return SimpleNamespace(
        engine=engine,
        sessions=sessions,
        actor=actor,
        target=target,
        store=SqliteBadCaseStore(sessions),
        database=database,
        monkeypatch=monkeypatch,
    )


def put(env, value="dislike", revision=0, **kwargs):
    return env.store.save_feedback(
        **env.target,
        payload=MessageFeedbackWrite(expected_revision=revision, value=value, **kwargs),
    )


def test_roundtrip_idempotency_reopen_withdraw_and_manual_review_are_separate(env):
    first = put(env, reason="incorrect", correction="review this")
    assert put(env, reason="incorrect", correction="review this") == first
    assert len(env.store.list()) == 1
    reopened = SqliteBadCaseStore(
        make_session_factory(make_engine(f"sqlite:///{env.database.as_posix()}"))
    )
    assert reopened.read_feedback(**env.target) == first
    case = env.store.list()[0]
    assert case.status == "pending" and case.query == "synthetic question"
    assert case.metadata["source_request_id"] == "r1"
    assert case.metadata["message_feedback"]["correction"] == "review this"
    with env.sessions() as db:
        assert "review this" not in str(db.get(BadCaseRow, case.case_id).metadata_json)
    put(env, "withdrawn", 1)
    assert env.store.get(case.case_id).metadata["message_feedback"]["value"] == "withdrawn"
    assert env.store.get(case.case_id).status == "pending"
    put(env, revision=2)
    env.store.reject(case.case_id)
    put(env, "withdrawn", 3)
    assert env.store.get(case.case_id).status == "rejected"
    assert len(env.store.list()) == 1
    with env.sessions() as db:
        audits = db.scalars(
            select(UserActivityRow).where(UserActivityRow.action == "message_feedback")
        ).all()
        assert len(audits) == 4 and "review this" not in str([a.metadata_json for a in audits])


def test_concurrent_edits_have_one_winner_and_do_not_duplicate_badcase(env):
    def attempt(value):
        try:
            return put(env, correction=value).revision
        except MessageFeedbackError as exc:
            return exc.status

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(attempt, ["first", "second"]))
    assert sorted(results) == [1, 409]
    assert len(env.store.list()) == 1


def test_feedback_review_api_counts_current_ratings_and_respects_text_access(env):
    from app.api.observability import router as observability_router, require_badcase_manage
    from app.application.access.effective_capability_service import AuthorizationContext
    from app.domain.identity.models import UserStatus

    env.monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    client = api_client(env)
    client.app.include_router(observability_router)
    endpoint = "/api/observability/answer-feedback"
    assert client.get(endpoint).status_code == 403
    context = AuthorizationContext(
        env.actor.user_id,
        "reviewer",
        UserStatus.ACTIVE,
        (),
        frozenset({"system.badcase.manage"}),
        1,
    )
    client.app.dependency_overrides[require_badcase_manage] = lambda: context
    put(env, reason="incorrect", correction="check result")
    page = client.get(endpoint).json()
    assert (page["dislikes"], page["reasons"], page["total"]) == (1, {"incorrect": 1}, 1)
    assert page["items"][0]["question_preview"] is None
    context = replace(context, capability_keys=context.capability_keys | {"system.audit.read"})
    assert client.get(endpoint).json()["items"][0]["question_preview"] == "synthetic question"
    assert client.get(endpoint, params={"offset": 1}).json()["items"] == []
    with env.sessions.begin() as db:
        db.execute(
            update(MessageFeedbackRow).values(text_expires_at=datetime.now(UTC) - timedelta(days=1))
        )
    expired = client.get(endpoint).json()
    assert expired["reasons"] == {} and expired["items"][0]["correction"] == ""
    put(env, "like", 1)
    page = client.get(endpoint, params={"value": "dislike"}).json()
    assert (page["likes"], page["dislikes"], page["total"]) == (1, 0, 0)
    put(env, "withdrawn", 2)
    assert client.get(endpoint).json()["total"] == 0
    assert client.get(endpoint, params={"value": "withdrawn"}).json()["total"] == 1


@pytest.mark.parametrize(
    "field,value", [("actor_id", "another"), ("session_id", "another"), ("message_id", "another")]
)
def test_cross_identity_reads_and_writes_are_not_found(env, field, value):
    target = {**env.target, field: value}
    with pytest.raises(MessageFeedbackError) as error:
        env.store.read_feedback(**target)
    assert error.value.status == 404
    with pytest.raises(MessageFeedbackError):
        env.store.save_feedback(
            **target, payload=MessageFeedbackWrite(expected_revision=0, value="dislike")
        )
    assert not env.store.list()


@pytest.mark.parametrize(
    "changes",
    [
        {"delivery_status": "pending"},
        {"request_id": None},
        {"role": "user"},
        {"idempotency_key": "compat:client-message"},
    ],
)
def test_incomplete_legacy_or_client_messages_cannot_create_cases(env, changes):
    with env.sessions.begin() as db:
        row = db.get(MessageRow, env.target["message_id"])
        for key, value in changes.items():
            setattr(row, key, value)
    with pytest.raises(MessageFeedbackError):
        put(env)


def test_disabled_actor_cannot_reuse_prior_feedback(env):
    put(env)
    with env.sessions.begin() as db:
        db.get(UserRow, env.actor.user_id).status = "DISABLED"
        db.get(UserRow, env.actor.user_id).is_active = False
    with pytest.raises(MessageFeedbackError):
        env.store.read_feedback(**env.target)


def test_audit_failure_rolls_back_feedback_and_case(env):
    def fail(_mapper, _connection, _target):
        raise SQLAlchemyError("synthetic audit failure")

    event.listen(UserActivityRow, "before_insert", fail)
    try:
        with pytest.raises(SQLAlchemyError):
            put(env)
    finally:
        event.remove(UserActivityRow, "before_insert", fail)
    assert env.store.read_feedback(**env.target) is None and not env.store.list()


@pytest.mark.parametrize("seconds,limit", [(1, 10), (65, 100)])
def test_quota_survives_store_reopen_and_counts_actual_writes(env, seconds, limit):
    now = datetime.now(UTC)
    for index in range(limit):
        env.store.save_feedback(
            **env.target,
            payload=MessageFeedbackWrite(
                expected_revision=index, value="like" if index % 2 == 0 else "withdrawn"
            ),
            now=now + timedelta(seconds=seconds * index),
        )
    reopened = SqliteBadCaseStore(env.sessions)
    with pytest.raises(MessageFeedbackError) as exc:
        reopened.save_feedback(
            **env.target,
            payload=MessageFeedbackWrite(expected_revision=limit, value="dislike"),
            now=now + timedelta(seconds=seconds * limit),
        )
    assert exc.value.status == 429 and not env.store.list()


def test_expired_text_is_hidden_before_purge_and_purged_without_rewriting_review(env):
    now = datetime.now(UTC) - timedelta(days=91)
    env.store.save_feedback(
        **env.target,
        payload=MessageFeedbackWrite(
            expected_revision=0, value="dislike", reason="other", correction="expired text"
        ),
        now=now,
    )
    assert env.store.read_feedback(**env.target).correction == ""
    assert env.store.list()[0].metadata["message_feedback"]["correction"] == ""
    assert env.store.purge_expired_feedback(now=datetime.now(UTC)) == 1
    assert env.store.purge_expired_feedback(now=datetime.now(UTC)) == 0
    with env.sessions() as db:
        row = db.scalar(select(MessageFeedbackRow))
        assert (row.correction, row.reason, row.revision) == ("", None, 1)


def api_client(env, *, enabled=True, principal=True, runtime_actor=None):
    app = FastAPI()
    app.include_router(router)
    actor = replace(_principal(UserRole.VIEWER), user_id=env.actor.user_id) if principal else None
    identity = _IdentityService(actor)
    identity.store = IdentityStore(env.sessions)
    env.monkeypatch.setenv("FF_V2_CHAT_API", "true")
    env.monkeypatch.setenv("FF_V2_MESSAGE_FEEDBACK_V1", str(enabled).lower())
    settings = Settings(_env_file=None)
    container = SimpleNamespace(
        badcase_store=env.store,
        observability_sink=SimpleNamespace(
            read_query=lambda **_: SimpleNamespace(
                record_source="runtime",
                session_id="s1",
                actor_id=runtime_actor or env.actor.user_id,
            )
        ),
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_identity_service] = lambda: identity
    app.dependency_overrides[get_container] = lambda: container
    return TestClient(app)


def test_employee_api_requires_owned_runtime_request_and_strict_fields(env):
    path = f"/api/sessions/s1/messages/{env.target['message_id']}/feedback"
    client = api_client(env)
    assert client.get(path).json() == {"enabled": True, "feedback": None}
    write = {"expected_revision": 0, "value": "dislike", "correction": "check"}
    result = client.put(path, json=write)
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    assert client.get(path).json() == result.json()
    assert client.put(path, json={**write, "request_id": "forged"}).status_code == 422
    assert client.put(path, json={**write, "correction": "x" * 1001}).status_code == 422
    assert (
        client.put(path, json=write, headers={"Origin": "https://untrusted.invalid"}).status_code
        == 403
    )
    assert api_client(env, principal=False).get(path).status_code == 401
    assert api_client(env, runtime_actor="someone-else").put(path, json=write).status_code == 404
    with env.sessions() as db:
        denied = db.scalar(
            select(UserActivityRow).where(UserActivityRow.action == "message_feedback_rejected")
        )
        assert denied.metadata_json == {
            "code": "feedback_message_unavailable",
            "ownership_verified": False,
        }
    assert api_client(env, enabled=False).get(path).json() == {"enabled": False, "feedback": None}
    assert api_client(env, enabled=False).put(path, json=write).status_code == 503


def test_migration_preserves_messages_and_refuses_lossy_downgrade(env):
    from alembic import command
    from app.prepare_database import migration_config

    config = migration_config(env.database)
    with env.engine.begin() as db:
        before = db.execute(text("SELECT message_id, content FROM chat_messages")).all()
        db.execute(text("DROP TABLE message_feedback"))
    command.stamp(config, "20261022_0057")
    # The fixture already contains the later tables. Exercise only the feedback migration.
    command.upgrade(config, "20261022_0058")
    with env.engine.connect() as db:
        assert db.execute(text("SELECT message_id, content FROM chat_messages")).all() == before
    put(env)
    with pytest.raises(RuntimeError, match="retain feedback"):
        command.downgrade(config, "20261022_0057")
    assert len(env.store.list()) == 1


def test_retention_lifecycle_does_not_depend_on_new_feedback_writes(env):
    import asyncio
    from app.main import _purge_pending_original_contexts

    env.store.save_feedback(
        **env.target,
        payload=MessageFeedbackWrite(expected_revision=0, value="dislike", correction="expired"),
        now=datetime.now(UTC) - timedelta(days=91),
    )
    env.monkeypatch.setenv("FF_V2_MESSAGE_FEEDBACK_V1", "false")

    async def exercise():
        worker = asyncio.create_task(
            _purge_pending_original_contexts(None, feedback_store=env.store, interval_seconds=1)
        )
        try:
            async with asyncio.timeout(5):
                while True:
                    with env.sessions() as db:
                        if db.scalar(select(MessageFeedbackRow)).correction == "":
                            break
                    await asyncio.sleep(0.02)
        finally:
            worker.cancel()
            with pytest.raises(asyncio.CancelledError):
                await worker

    asyncio.run(exercise())
