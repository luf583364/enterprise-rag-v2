from types import SimpleNamespace

from app.application.delivery.presentation_reuse import (
    build_presentation_access_binding,
    project_presentation_reuse,
    revalidate_presentation_access_binding,
    select_presentation_reuse_source,
)
from app.domain.context.session_store import StoredConversationMessage
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    RuntimeSnapshot,
)
from app.tests.test_answer_view_model_contract_v1 import _view


def _message(
    view,
    *,
    message_id="assistant-1",
    session_id="session-1",
    actor_id="actor-1",
    delivery_status="complete",
):
    return StoredConversationMessage(
        message_id=message_id,
        session_id=session_id,
        role="assistant",
        content="原始已核验结果",
        citations=None,
        structured_result={
            "version": "message-structured-result.v1",
            "answer_view_model": view.model_dump(mode="json"),
        },
        request_id="request-1",
        ordinal=1,
        actor_id=actor_id,
        idempotency_key="turn-1",
        delivery_status=delivery_status,
        error_code=None,
        created_at="2026-11-18T00:00:00+08:00",
    )


def test_presentation_followup_reuses_current_answer_view_without_new_execution():
    view = _view()
    source = select_presentation_reuse_source(
        (_message(view),),
        session_id="session-1",
        actor_id="actor-1",
        query="改成表格",
    )

    assert source is not None
    projection = project_presentation_reuse(
        source,
        query="改成表格",
        request_id="request-2",
    )

    assert projection.source_message_id == "assistant-1"
    assert projection.source_view_hash == view.content_hash
    assert projection.view.request_id == "request-2"
    assert projection.view.trace_id == "request-2"
    assert projection.view.content_hash != view.content_hash
    assert "DELIVERY_REUSED" in projection.view.reason_codes
    assert projection.view.citations == view.citations
    assert projection.view.blocks == view.blocks
    assert "RD3601803140042" in projection.text


def test_presentation_reuse_requires_same_session_actor_and_complete_delivery():
    view = _view()
    history = (
        _message(view, message_id="wrong-actor", actor_id="actor-2"),
        _message(view, message_id="wrong-session", session_id="session-2"),
        _message(view, message_id="failed", delivery_status="failed"),
    )

    assert (
        select_presentation_reuse_source(
            history,
            session_id="session-1",
            actor_id="actor-1",
            query="再简短一点",
        )
        is None
    )


def test_presentation_reuse_applies_current_source_revalidation():
    view = _view()
    message = _message(view)

    assert (
        select_presentation_reuse_source(
            (message,),
            session_id="session-1",
            actor_id="actor-1",
            query="再简短一点",
            source_revalidator=lambda _source: False,
        )
        is None
    )


def test_presentation_reuse_rejects_missing_or_changed_runtime_binding():
    view = _view()
    message = _message(view)
    assert (
        revalidate_presentation_access_binding(
            None,
            None,
            session_id="session-1",
            actor_id="actor-1",
        )
        is False
    )

    envelope = SimpleNamespace(
        actor_context=ActorContext(
            actor_id="actor-1",
            role="analyst",
            authorization_revision=3,
            formal_role_keys=(),
            department=None,
            primary_department_id=None,
            auth_session_id="auth-1",
            identity_version="identity.v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1",
            message_store_revision=2,
        ),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-1",
            capability_registry_version="capabilities-1",
            standard_business_model_version="business-1",
            data_profile_version="profile-1",
            source_binding_version="sources-1",
        ),
    )
    binding = build_presentation_access_binding(envelope)
    assert revalidate_presentation_access_binding(
        binding,
        envelope,
        session_id="session-1",
        actor_id="actor-1",
    )
    changed = dict(binding)
    changed["runtime_snapshot"] = {
        **binding["runtime_snapshot"],
        "source_binding_version": "sources-2",
    }
    assert not revalidate_presentation_access_binding(
        changed,
        envelope,
        session_id="session-1",
        actor_id="actor-1",
    )
    tampered = dict(binding)
    tampered["content_hash"] = "0" * 64
    assert not revalidate_presentation_access_binding(
        tampered,
        envelope,
        session_id="session-1",
        actor_id="actor-1",
    )


def test_non_presentation_query_does_not_select_reuse_source():
    assert (
        select_presentation_reuse_source(
            (_message(_view()),),
            session_id="session-1",
            actor_id="actor-1",
            query="查这个客户其他月份的订单",
        )
        is None
    )
