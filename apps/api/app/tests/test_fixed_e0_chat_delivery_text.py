"""A real fixed-E0 Delivery must survive every existing chat surface."""

import asyncio
from types import SimpleNamespace

from app.application.conversation.chat_service import (
    _answer_delta_chunks,
    chat_response_from_stream,
    run_chat_stream,
)
from app.application.delivery.delivery_view_stream_v1 import DeliveryViewCollectorV1
from app.application.orchestration.fixed_e0_chat_primary import FixedE0ChatPrimaryResult
from app.application.conversation.server_memory_service import ServerMemoryService
from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, AnswerViewEvent
from app.tests.test_knowledge_skill_selected_scope import (
    _Retrieval,
    _deliver,
    _runtime,
    _selected_packet,
)
from app.tests.test_route_plan_cutover import (
    _enable_shared_context,
    _env,
    _ExplodingAdapter,
    _FixedRoutePlanService,
    _ForbiddenTool,
    _planned_proceed,
)
from app.tests.test_server_memory_primary import _enable_memory_flags, _service


def test_fixed_e0_answer_text_matches_live_view_nonstream_and_saved_history(tmp_path, monkeypatch):
    _enable_shared_context(monkeypatch)
    _enable_memory_flags(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace(skill_fixed_e0_chat_primary_v1=True)),
    )
    packet = _selected_packet(("kb-default",))
    runtime, _ = _runtime(_Retrieval())
    delivered = _deliver(runtime, packet)
    view = delivered.delivery_artifact.answer_view
    planned = _planned_proceed().model_copy(
        update={"plan": packet.route_plan, "grant": packet.compile_request.scope_grant}
    )

    class ResourceRouter:
        def select(self, **_kwargs):
            return SimpleNamespace(
                plan=SimpleNamespace(selected_resource_ids=("kb-default",)),
                knowledge_base_snapshot_ref=None,
                knowledge_base_snapshot=None,
            )

        def bind_answer_service(self, service, _decision):
            return service

    class Primary:
        async def run(self, **_kwargs):
            # Only provider/routing setup is replaced; this is the actual sealed
            # output from Execution -> Evidence -> Analysis -> Delivery above.
            return FixedE0ChatPrimaryResult(
                view_model=view,
                citations=view.citations,
                skill_id="knowledge.answer-policy",
                skill_version="1.1.0",
            )

    sessions = _service(tmp_path)
    sessions.create_session(session_type="qa", title="QA", session_id="session-1")
    memory = ServerMemoryService(
        sessions, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            message="公司的年休假制度是什么",
            session_id="session-1",
            client_correlation_id="fixed-e0-text",
            expected_session_revision=0,
            stream=False,
        )
    )
    collector = DeliveryViewCollectorV1(view.request_id)

    async def collect():
        stream = run_chat_stream(
            prepared.request,
            query_envelope=_env(view.request_id),
            route_plan_service=_FixedRoutePlanService(planned),
            legacy_execution_intent_adapter=_ExplodingAdapter(),
            fixed_e0_chat_primary=Primary(),
            authorized_resource_routing_service=ResourceRouter(),
            answer_service=_ForbiddenTool(),
            db_service=_ForbiddenTool(),
            business_service=_ForbiddenTool(),
            delivery_view_consumer=collector.accept,
        )
        return [
            event
            async for event in memory.wrap_stream(
                collector.wrap_stream(stream), prepared, retrieval_progress_text="progress"
            )
        ]

    events = asyncio.run(collect())
    assert [event.view_model for event in events if isinstance(event, AnswerViewEvent)] == [view]
    deltas = [event.content for event in events if isinstance(event, AnswerDeltaEvent)]
    assert len(deltas) > 1
    streamed_text = "".join(deltas)
    assert "Employees in kb-default are entitled to paid annual leave." in streamed_text

    async def replay():
        for event in events:
            yield event

    response = asyncio.run(chat_response_from_stream(replay()))
    saved = sessions.list_messages("session-1")[-1]
    assert response.answer == saved.content == streamed_text
    assert saved.structured_result["answer_view_model"] == view.model_dump(mode="json")
    assert tuple(item.citation_id for item in response.citations) == tuple(
        item.citation_id for item in view.citations
    )


def test_verified_delivery_text_is_split_into_lossless_sse_frames():
    text = "First verified paragraph.\nSecond verified paragraph.\nThird verified paragraph."
    chunks = _answer_delta_chunks(text, max_chars=24)
    assert len(chunks) > 1
    assert "".join(chunks) == text
    assert all(len(chunk) <= 24 for chunk in chunks)
