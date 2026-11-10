"""Revocation after attachment analysis must stop new and cached delivery alike."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.application.delivery.attachment_delivery_access import (
    AttachmentDeliveryAccess,
    AttachmentDeliveryAccessDenied,
    revalidate_attachment_replay,
)
from app.domain.identity.models import UserStatus
from app.domain.observability.sink import NullSink
from app.schemas.events import AnswerDeltaEvent, DoneEvent, ErrorEvent
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_attachment_analysis_reuse import Attachments, envelope
from app.tests.test_attachment_document_template import document_result
from app.tests.test_server_memory_primary import _principal, _service


def _case(tmp_path):
    scope = envelope()
    principal = _principal("actor-a")
    sessions = _service(tmp_path)
    sessions.create_session(session_type="dialogue", title="test", session_id="session-1")
    state = SimpleNamespace(
        authorization=SimpleNamespace(
            actor_id=principal.user_id,
            user_status=UserStatus.ACTIVE,
            authorization_revision=scope.actor_context.authorization_revision,
            capability_keys=frozenset(),  # No knowledge capability is required for owned files.
        ),
        live_sessions=[SimpleNamespace(session_id=principal.session_id, user_id=principal.user_id)],
    )
    identity = SimpleNamespace(
        authorization=SimpleNamespace(resolve=lambda _: state.authorization),
        list_own_sessions=lambda **_: state.live_sessions,
    )
    attachments = Attachments()
    sink = RecordingAuditSink()
    access = AttachmentDeliveryAccess(
        envelope=scope,
        principal=principal,
        identity=identity,
        sessions=sessions,
        attachments=attachments,
        sink=sink,
    )
    return access, state, sessions, attachments, sink


def _mutate(fault, state, sessions, attachments):
    if fault == "disabled_user":
        state.authorization.user_status = UserStatus.DISABLED
    elif fault == "authorization_revision":
        state.authorization.authorization_revision += 1
    elif fault in {"revoked_login", "expired_login"}:
        # IdentityService.list_own_sessions is the authority filtering both.
        state.live_sessions = []
    elif fault == "wrong_login_owner":
        state.live_sessions[0].user_id = "other-actor"
    elif fault == "deleted_conversation":
        sessions.delete_session("session-1")
    elif fault == "revoked_attachment":
        attachments.missing = True
    elif fault == "changed_content":
        attachments.manifest = "new-content-version"


FAULTS = [
    "disabled_user",
    "authorization_revision",
    "revoked_login",
    "expired_login",
    "wrong_login_owner",
    "deleted_conversation",
    "revoked_attachment",
    "changed_content",
]


def test_owned_attachment_delivery_uses_current_identity_without_knowledge_permission(tmp_path):
    access, state, _, _, sink = _case(tmp_path)
    _, view, _ = document_result()
    access.require_current(view)
    assert state.authorization.capability_keys == frozenset()
    assert sink.records == []


@pytest.mark.parametrize("fault", FAULTS)
def test_changes_during_analysis_deny_final_delivery_and_record_audit(tmp_path, fault):
    access, state, sessions, attachments, sink = _case(tmp_path)
    _, view, _ = document_result()
    _mutate(fault, state, sessions, attachments)
    with pytest.raises(AttachmentDeliveryAccessDenied):
        access.require_current(view)
    assert len(sink.records) == 1
    assert sink.records[0].outcome == "denied"
    assert sink.records[0].request_id == envelope().request_context.request_id


@pytest.mark.parametrize("fault", FAULTS)
def test_cached_result_revalidates_when_stream_starts_and_never_opens_answer(tmp_path, fault):
    access, state, sessions, attachments, sink = _case(tmp_path)
    _, view, _ = document_result()
    opened = []

    async def replay():
        opened.append(True)
        yield AnswerDeltaEvent(content="private cached values")

    response = revalidate_attachment_replay(
        replay(), access=access, view=view, request_id="retry-request"
    )
    _mutate(fault, state, sessions, attachments)

    async def collect():
        return [event async for event in response]

    events = asyncio.run(collect())
    assert opened == []
    assert len(events) == 2
    assert isinstance(events[0], ErrorEvent)
    assert isinstance(events[1], DoneEvent)
    assert events[1].request_id == "retry-request"
    assert sink.records[-1].outcome == "denied"


def test_attachment_citation_cannot_switch_to_other_file_or_knowledge_source(tmp_path):
    access, _, _, _, _ = _case(tmp_path)
    _, view, _ = document_result()
    for change in ({"file_id": "other-file"}, {"source_type": "chunk"}):
        altered = view.model_copy(
            update={"citations": (view.citations[0].model_copy(update=change),)}
        )
        with pytest.raises(AttachmentDeliveryAccessDenied, match="CITATION_SCOPE_INVALID"):
            access.require_current(altered)


def test_principal_from_another_login_cannot_bind_attachment_delivery(tmp_path):
    access, _, _, _, sink = _case(tmp_path)
    access._principal = replace(access._principal, session_id="different-login")
    with pytest.raises(AttachmentDeliveryAccessDenied):
        access.require_current()
    assert sink.records[-1].outcome == "denied"


@pytest.mark.parametrize("no_op", [True, False])
def test_denial_audit_must_be_persisted_and_cached_result_remains_closed(tmp_path, no_op):
    access, state, _, _, _ = _case(tmp_path)
    _, view, _ = document_result()

    class BrokenAudit(NullSink):
        def record_audit(self, record):
            raise OSError("audit disk unavailable")

    access._sink = NullSink() if no_op else BrokenAudit()
    state.live_sessions = []
    opened = []

    async def replay():
        opened.append(True)
        yield AnswerDeltaEvent(content="private result")

    async def collect():
        return [
            event
            async for event in revalidate_attachment_replay(
                replay(),
                access=access,
                view=view,
                request_id="denied-request",
            )
        ]

    events = asyncio.run(collect())
    assert opened == []
    assert [type(event) for event in events] == [ErrorEvent, DoneEvent]
    assert events[0].code == "audit_persistence_unavailable"


@pytest.mark.parametrize("fault", FAULTS)
def test_api_view_publisher_never_accepts_a_result_after_access_changes(tmp_path, fault):
    from app.api.chat import _consume_delivery_view

    access, state, sessions, attachments, _ = _case(tmp_path)
    _, view, _ = document_result()
    accepted = []
    _mutate(fault, state, sessions, attachments)
    with pytest.raises(AttachmentDeliveryAccessDenied):
        _consume_delivery_view(
            view,
            delivery_view=SimpleNamespace(accept=accepted.append),
            settings=SimpleNamespace(flags=SimpleNamespace(governed_report_narratives_v1=False)),
            principal=_principal("actor-a"),
            role="analyst",
            container=SimpleNamespace(),
            attachment_access=access,
        )
    assert accepted == []


def test_source_changed_during_report_finalization_is_checked_before_collector_accepts(
    tmp_path, monkeypatch
):
    import app.api.chat as api

    access, _, _, attachments, _ = _case(tmp_path)
    _, view, _ = document_result()
    report_view = view.model_copy(update={"artifacts": (SimpleNamespace(kind="report"),)})
    accepted = []

    class Finalizer:
        def __init__(self, *args, **kwargs):
            pass

        def finalize(self, *args, **kwargs):
            attachments.manifest = "replaced-while-finalizing"
            return view

    monkeypatch.setattr(api, "ReportDeliveryFinalizerV1", Finalizer)
    with pytest.raises(AttachmentDeliveryAccessDenied, match="SOURCE_CHANGED"):
        api._consume_delivery_view(
            report_view,
            delivery_view=SimpleNamespace(accept=accepted.append),
            settings=SimpleNamespace(
                flags=SimpleNamespace(governed_report_narratives_v1=True, report_pdf=False)
            ),
            principal=_principal("actor-a"),
            role="analyst",
            container=SimpleNamespace(report_service=None),
            attachment_access=access,
        )
    assert accepted == []
