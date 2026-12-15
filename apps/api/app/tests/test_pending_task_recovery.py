"""Refresh resumes the same encrypted task; it never buys another attempt or query."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, event
from sqlalchemy.exc import SQLAlchemyError

from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.query_routing.pending_state import (
    PendingRouteStateConflict,
    PendingRouteStateUnavailable,
    hash_resume_token,
)
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.tables import (
    PendingOriginalGoalContextRow,
    PendingOriginalGoalContextAuditRow,
)
from app.tests.test_semantic_task_context import runtime, decision
from app.tests.test_multi_goal_slot_continuation import _reply


def pending(tmp_path=None):
    service, model, store, db, envelope, packet = runtime(
        "查询牌号 Y40 的销售记录，输出数量和交期", replies=[decision()], tmp_path=tmp_path
    )
    first = service.plan(envelope=envelope, packet=packet)
    kwargs = dict(
        envelope=envelope, goal_registry=service._goal_routing._goal_registry, now=service._clock()
    )
    return service, model, store, db, envelope, packet, first, kwargs


def test_refresh_rotates_credentials_and_completes_the_original_task_without_renewal():
    service, model, store, db, envelope, packet, first, kwargs = pending()
    clarification = service._clarification
    with db() as session:
        ciphertext = session.scalar(select(PendingOriginalGoalContextRow)).ciphertext
    view = clarification.pending_task(**kwargs)
    assert view.status == "awaiting_input"
    assert "resume_token" not in view.model_dump_json()
    recovered = clarification.recover_pending_task(
        **kwargs,
        pending_state_id=view.task.pending_route_state_id,
        expected_revision=view.task.revision,
    )
    assert recovered.expires_at == first.clarification.expires_at
    assert recovered.attempt == first.clarification.attempt
    assert recovered.resume_token != first.clarification.resume_token
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=kwargs["now"],
    )
    assert state.token_matches(recovered.resume_token)
    assert not state.token_matches(first.clarification.resume_token)
    with db() as session:
        assert session.scalar(select(PendingOriginalGoalContextRow)).ciphertext == ciphertext
    assert len(model.calls) == 1
    result = _reply(
        service,
        envelope,
        packet,
        RoutePlanningResult(status="clarify", clarification=recovered),
        request_id="request:recovered",
        text="2025年7月",
    )
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert clarification.pending_task(**kwargs).status == "none"


@pytest.mark.parametrize(
    "field", ["auth_session_id", "identity_version", "authorization_revision", "role"]
)
def test_reauthentication_or_revocation_cannot_disclose_or_rotate_a_task(field):
    service, model, _, _, envelope, _, _, kwargs = pending()
    before = service._clarification.pending_task(**kwargs)
    actor = envelope.actor_context.model_copy(
        update={field: 99 if field == "authorization_revision" else "changed"}
    )
    invalid = {**kwargs, "envelope": envelope.model_copy(update={"actor_context": actor})}
    assert service._clarification.pending_task(**invalid).status == "unavailable"
    with pytest.raises(PendingRouteStateUnavailable):
        service._clarification.recover_pending_task(
            **invalid,
            pending_state_id=before.task.pending_route_state_id,
            expected_revision=before.task.revision,
        )
    assert service._clarification.pending_task(**kwargs) == before
    assert len(model.calls) == 1


def test_expiry_and_concurrent_rotation_do_not_extend_or_overwrite_the_task():
    service, _, store, _, envelope, _, _, kwargs = pending()
    view = service._clarification.pending_task(**kwargs)
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=kwargs["now"],
    )
    service._clarification.recover_pending_task(
        **kwargs,
        pending_state_id=view.task.pending_route_state_id,
        expected_revision=view.task.revision,
    )
    with pytest.raises(PendingRouteStateConflict):
        store.rotate_resume_token(
            state,
            expected_state_hash=view.task.revision,
            new_token_hash=hash_resume_token("z" * 32),
            now=kwargs["now"],
        )
    assert (
        service._clarification.pending_task(**{**kwargs, "now": state.expires_at}).status == "none"
    )


def test_audit_failure_rolls_back_the_credential_update():
    service, _, store, _, envelope, _, _, kwargs = pending()
    view = service._clarification.pending_task(**kwargs)

    def fail_audit(*args):
        raise SQLAlchemyError("audit unavailable")

    event.listen(PendingOriginalGoalContextAuditRow, "before_insert", fail_audit)
    try:
        with pytest.raises(SQLAlchemyError):
            service._clarification.recover_pending_task(
                **kwargs,
                pending_state_id=view.task.pending_route_state_id,
                expected_revision=view.task.revision,
            )
    finally:
        event.remove(PendingOriginalGoalContextAuditRow, "before_insert", fail_audit)
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=kwargs["now"],
    )
    assert state.state_hash == view.task.revision


@pytest.mark.parametrize("version", [3, 4, 5])
def test_document_recovery_preserves_existing_state_version_and_confirmed_identities(
    tmp_path, version
):
    from app.application.query_routing.route_clarification_service import RouteClarificationService
    from app.tests.test_multi_goal_document_authorization import _case
    from app.tests.test_multi_goal_document_state_v5 import _v5
    from app.tests.test_multi_goal_original_context_store import _fixture
    from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY

    if version == 5:
        state, original, store, _, _, envelope = _v5(tmp_path)
        store.create_with_original_context(state, original)
    else:
        state, original, store, _, _ = _fixture(tmp_path)
        _, envelope, _ = _case()
        if version == 3:
            from app.domain.query_routing.pending_state import PendingRouteStateV3

            state = PendingRouteStateV3.model_validate(
                state.model_dump(
                    mode="json",
                    exclude={"authorization_scope_seal", "confirmed_document_identities"},
                )
                | {"schema_version": "pending-route-state.v3"}
            )
            store.create(state)
        else:
            store.create_with_original_context(state, original)
    service = RouteClarificationService(store)
    kwargs = dict(envelope=envelope, goal_registry=_GOAL_REGISTRY, now=state.created_at)
    before = service.pending_task(**kwargs)
    result = service.recover_pending_task(
        **kwargs, pending_state_id=state.pending_state_id, expected_revision=before.task.revision
    )
    after = store.find_open(
        actor_id=state.actor_id, session_id=state.conversation_session_id, now=state.created_at
    )
    assert after.model_dump(exclude={"resume_token_hash"}) == state.model_dump(
        exclude={"resume_token_hash"}
    )
    assert after.token_matches(result.resume_token)


def test_subject_recovery_keeps_choices_and_original_intent(tmp_path, monkeypatch):
    from app.tests.test_subject_clarification import _setup
    from app.tests.test_authorized_knowledge_base_snapshot import NOW

    service, model, _, envelope, packet, handoff, proof = _setup(tmp_path, monkeypatch)
    packet = packet.model_copy(
        update={
            "query_plan": packet.query_plan.model_copy(
                update={"conversation_action": "continue_topic"}
            )
        }
    )
    original = service.open_subject_clarification(handoff=handoff, proof=proof, now=NOW)
    clarification = service._clarification
    kwargs = dict(
        envelope=envelope, goal_registry=service._goal_routing._goal_registry, now=service._clock()
    )
    view = clarification.pending_task(**kwargs)
    result = clarification.recover_pending_task(
        **kwargs,
        pending_state_id=view.task.pending_route_state_id,
        expected_revision=view.task.revision,
    )
    assert result.subject_choice == original.subject_choice
    resumed = _reply(
        service,
        envelope,
        packet,
        SimpleNamespace(clarification=result),
        request_id="request:recovered-subject",
        text="样本科技有限公司",
    )
    assert resumed.status == "planned", resumed.reason_codes
    assert "负责人" in resumed.multi_goal_handoff.route.goals[0].standalone_query
    assert len(model.calls) == 1


def test_recovery_flag_is_default_off_and_requires_existing_owned_routing():
    from app.core.config import FeatureFlags
    from app.application.bootstrap.container import validate_query_routing_runtime_dependencies
    from app.tests._configuration_surface_fixtures import configuration_surface_path
    from pathlib import Path
    import yaml

    assert not FeatureFlags(_env_file=None).pending_task_recovery_v1
    with pytest.raises(RuntimeError, match="pending task recovery requires"):
        validate_query_routing_runtime_dependencies(
            FeatureFlags(_env_file=None, pending_task_recovery_v1=True),
            persistence_backend="sqlite",
        )
    root = Path(__file__).resolve().parents[4]
    for name, enabled in ((".env", True), (".env.example", False)):
        lines = configuration_surface_path(root, name).read_text("utf-8").splitlines()
        index = lines.index("FF_V2_PENDING_TASK_RECOVERY_V1=" + str(enabled).lower())
        assert "关闭" in lines[index - 1] and "数据" in lines[index - 1]
    for name, enabled in (("local", True), ("example", False)):
        data = yaml.safe_load(
            configuration_surface_path(root, f"apps/api/config/application.{name}.yaml").read_text(
                "utf-8"
            )
        )
        assert data["feature_flags"]["pending_task_recovery_v1"] is enabled


def test_http_recovery_is_owned_no_store_and_rejects_cross_site_writes(monkeypatch, tmp_path):
    from app.api import sessions as routes
    from app.api.auth import require_authenticated
    from app.application.bootstrap.container import get_container
    from app.core.config import get_settings
    from app.application.conversation.session_message_service import SessionMessageService
    from app.infrastructure.persistence.sqlite_session_message_store import (
        SqliteSessionMessageStore,
    )
    from app.tests.test_query_envelope_service import _principal

    service, _, _, db, envelope, _, _, _ = pending(tmp_path)
    principal = replace(
        _principal(envelope.actor_context.actor_id, UserRole(envelope.actor_context.role)),
        session_id=envelope.actor_context.auth_session_id,
    )
    messages = SessionMessageService(
        SqliteSessionMessageStore(db), owned_mode=True, actor_id=principal.user_id
    )
    sid = envelope.conversation_context.conversation_session_id
    messages.create_session(session_type="dialogue", title="test", session_id=sid)
    SessionMessageService(
        SqliteSessionMessageStore(db), owned_mode=True, actor_id="another-user"
    ).create_session(session_type="dialogue", title="private", session_id="another-session")
    app = FastAPI()
    app.include_router(routes.router)
    actor = SimpleNamespace(
        authorization_revision=envelope.actor_context.authorization_revision, role_keys=()
    )
    settings = SimpleNamespace(
        app_env="test",
        flags=SimpleNamespace(chat_api=True, pending_task_recovery_v1=True),
        cors_origin_list=[],
    )
    app.dependency_overrides.update(
        {
            get_settings: lambda: settings,
            require_authenticated: lambda: principal,
            routes.require_pending_task_actor: lambda: actor,
            routes.get_session_message_service: lambda: messages,
            get_container: lambda: SimpleNamespace(
                route_clarification_service=service._clarification,
                goal_registry=service._goal_routing._goal_registry,
                query_envelope_service=QueryEnvelopeService(
                    identity_version=envelope.actor_context.identity_version
                ),
                runtime_snapshot_provider=SimpleNamespace(
                    freeze=lambda context: envelope.runtime_snapshot
                ),
            ),
        }
    )
    monkeypatch.setattr(routes, "datetime", SimpleNamespace(now=lambda tz: service._clock()))
    with TestClient(app) as client:
        url = f"/api/sessions/{sid}/pending-task"
        response = client.get(url)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        task = response.json()["task"]
        body = {
            "pending_route_state_id": task["pending_route_state_id"],
            "expected_revision": task["revision"],
        }
        assert (
            client.post(
                url + "/resume", json=body, headers={"Origin": "https://attacker.invalid"}
            ).status_code
            == 403
        )
        response = client.post(url + "/resume", json=body, headers={"Origin": "http://testserver"})
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert client.post(url + "/resume", json=body).status_code == 409
        assert client.get("/api/sessions/another-session/pending-task").status_code == 404
        settings.flags.pending_task_recovery_v1 = False
        assert client.get(url).json() == {
            "schema_version": "pending-task-view.v1",
            "enabled": False,
            "status": "none",
            "task": None,
        }
        app.dependency_overrides.pop(require_authenticated)
        from app.api.auth import get_identity_service

        settings.auth_cookie_name = "v2_session"
        app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
            authenticate=lambda token: None
        )
        assert client.get(url, headers={"X-API-Key": "deployment-admin-key"}).status_code == 401
