from types import SimpleNamespace
from pathlib import Path

import asyncio
import pytest

from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.api import chat as chat_api
from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.application.delivery.presentation_reuse import (
    project_presentation_reuse,
    select_presentation_reuse_source,
)
from app.core.config import Settings
from app.domain.observability.sink import NullSink
from app.schemas.chat import ChatRequest
from app.schemas.events import DoneEvent, StartEvent
from app.tests.test_delivery_planner_v1 import _delivery_case
from app.tests.test_server_memory_primary import _principal, _service


def test_presentation_reuse_flag_defaults_off_and_is_mirrored():
    from app.core.config import FeatureFlags

    root = Path(__file__).resolve().parents[4]
    assert FeatureFlags(_env_file=None).presentation_delivery_reuse_v1 is False
    assert "FF_V2_PRESENTATION_DELIVERY_REUSE_V1=false" in (root / ".env.example").read_text(
        encoding="utf8"
    )
    assert "FF_V2_PRESENTATION_DELIVERY_REUSE_V1=false" in configuration_surface_path(
        root, ".env"
    ).read_text(encoding="utf8")
    for filename in ("application.local.yaml", "application.example.yaml"):
        assert "presentation_delivery_reuse_v1: false" in configuration_surface_path(
            root, f"apps/api/config/{filename}"
        ).read_text(encoding="utf8")


def _view():
    _, snapshot, output, catalog, _, result = _delivery_case("db")
    from app.application.delivery.answer_view_projector_v1 import (
        DeterministicAnswerViewProjectorV1,
    )

    return DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )


def test_history_filters_internal_presentation_binding_without_changing_saved_result():
    from app.api.sessions import _to_message_dto
    from app.domain.context.session_store import StoredConversationMessage

    view = _view()
    binding = {
        "schema_version": "presentation-access-binding.v1",
        "actor_context": {"actor_id": "owner"},
    }
    saved = {
        "version": "message-structured-result.v2",
        "answer_view_model": view.model_dump(mode="json"),
        "presentation_access_binding": binding,
    }
    record = StoredConversationMessage(
        message_id="message-1",
        session_id="session-1",
        role="assistant",
        content="Answer",
        citations=[],
        structured_result=saved,
        request_id=view.request_id,
        ordinal=1,
        actor_id="owner",
        idempotency_key=None,
        delivery_status="complete",
        error_code=None,
        created_at="2026-12-03T00:00:00Z",
    )
    public = _to_message_dto(record).model_dump(mode="json")
    assert "presentation_access_binding" not in public["structured_result"]
    assert public["structured_result"]["answer_view_model"] == view.model_dump(mode="json")
    assert record.structured_result["presentation_access_binding"] == binding


@pytest.mark.parametrize("layout", ["intro", "leading", "trailing"])
@pytest.mark.parametrize("delivery_status", ["complete", "failed"])
def test_goal_history_moves_only_its_own_legacy_notice_without_rewriting_storage(
    layout, delivery_status
):
    from app.api.sessions import _to_message_dto
    from app.application.delivery.goal_delivery_projection import (
        DOCUMENT_DATE_NOTICE,
        LEGACY_DATE_ONLY_INTRO,
        LEGACY_DOCUMENT_DATE_NOTICE,
        reflow_goal_delivery_history,
    )
    from app.domain.agent_run.answer_view_model import AnswerViewModelV1, SummaryBlockV1
    from app.domain.context.session_store import StoredConversationMessage
    from app.schemas.sessions import MessageDTO

    original = _view()
    summary = next(block for block in original.blocks if isinstance(block, SummaryBlockV1))
    body = (
        (LEGACY_DATE_ONLY_INTRO + "\n\n" if layout == "intro" else "")
        + LEGACY_DOCUMENT_DATE_NOTICE
        + "\n\n"
        + summary.body
    )
    if layout == "trailing":
        body = summary.body + "\n\n> " + DOCUMENT_DATE_NOTICE
    view = AnswerViewModelV1.create(
        **original.model_dump(exclude={"blocks", "view_model_id", "status"}),
        view_model_id="goal-answer-synthetic",
        status="partial",
        blocks=(summary.model_copy(update={"body": body}),),
    )
    saved = {
        "version": "message-structured-result.v2",
        "answer_view_model": view.model_dump(mode="json"),
    }
    record = StoredConversationMessage(
        message_id="message-1",
        session_id="session-1",
        role="assistant",
        content=body,
        citations=[],
        structured_result=saved,
        request_id=view.request_id,
        ordinal=1,
        actor_id="owner",
        idempotency_key=None,
        delivery_status=delivery_status,
        error_code=None,
        created_at="2026-12-03T00:00:00Z",
    )
    before = view.model_dump_json()
    public = _to_message_dto(record)
    reading = public.structured_result.answer_view_model
    MessageDTO.model_validate(public.model_dump())
    assert reading.citations == view.citations
    assert reading.status == view.status
    assert reading.blocks[0].binding == view.blocks[0].binding
    if delivery_status == "complete":
        assert public.content == "> " + DOCUMENT_DATE_NOTICE + "\n\n" + summary.body
        assert reading.reason_codes == view.reason_codes
        assert reading.blocks[0].body == public.content
        assert reading.content_hash != view.content_hash
        assert reading.view_model_id != view.view_model_id
        assert reflow_goal_delivery_history(reading, public.content) is None
    else:
        assert public.content == body and reading == view
    assert reflow_goal_delivery_history(view, "Other content") is None
    assert record.content == body
    assert record.structured_result["answer_view_model"] == view.model_dump(mode="json")
    assert view.model_dump_json() == before


def test_presentation_reuse_rebinds_delivery_identity_without_changing_citations():
    view = _view()
    message = SimpleNamespace(
        message_id="assistant-1",
        session_id="session-1",
        role="assistant",
        actor_id="actor-a",
        delivery_status="complete",
        structured_result={"answer_view_model": view.model_dump(mode="json")},
    )

    source = select_presentation_reuse_source(
        (message,),
        session_id="session-1",
        actor_id="actor-a",
        query="改成表格",
    )
    assert source is not None

    projection = project_presentation_reuse(
        source,
        query="改成表格",
        request_id="new-request",
    )

    assert projection.view.request_id == "new-request"
    assert projection.view.trace_id == "new-request"
    assert projection.view.content_hash != view.content_hash
    assert projection.view.citations == view.citations
    assert projection.text


def test_chat_presentation_followup_requires_persisted_access_binding(tmp_path, monkeypatch):
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    view = _view()
    started = service.begin_turn(
        "session-1",
        correlation_id="first",
        role="user",
        content="查询订单",
        expected_revision=0,
        lease_seconds=60,
    )
    service.complete_turn(
        "session-1",
        correlation_id="first",
        content="原始回答",
        citations=[item.model_dump(mode="json") for item in view.citations],
        request_id=view.request_id,
        expected_revision=started.session_revision,
        structured_result={
            "version": "message-structured-result.v2",
            "answer_view_model": view.model_dump(mode="json"),
        },
    )
    calls = []

    async def unexpected(*args, **kwargs):
        calls.append((args, kwargs))
        yield StartEvent(
            request_id="unexpected",
            session_id="session-1",
            timestamp="now",
        )
        yield DoneEvent(request_id="unexpected", latency_ms=0)

    monkeypatch.setattr(chat_api, "run_chat_stream", unexpected)
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "true")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "true")
    monkeypatch.setenv("FF_V2_CONVERSATION_MEMORY_ACTIONS", "true")
    monkeypatch.setenv("FF_V2_DELIVERY_VIEW_SSE_V1", "true")
    monkeypatch.setenv("FF_V2_PRESENTATION_DELIVERY_REUSE_V1", "true")
    settings = Settings(
        _env_file=None,
        server_session_memory_mode="primary",
    )
    container = SimpleNamespace(
        session_message_store=service._store,
        legacy_chat_ingress_adapter=LegacyChatIngressAdapter(),
        observability_sink=NullSink(),
        release_id="test-release",
        answer_service=None,
        db_service=None,
        generator=None,
        report_service=None,
    )
    request = ChatRequest(
        message="改成表格",
        session_id="session-1",
        stream=False,
        client_correlation_id="second",
        expected_session_revision=service.current_revision("session-1"),
    )
    response = asyncio.run(
        chat_api.chat(
            request,
            role="analyst",
            container=container,
            settings=settings,
            principal=_principal("actor-a"),
        )
    )

    assert len(calls) == 1
    assert response.request_id
