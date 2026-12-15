from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.application.delivery.delivery_view_stream_v1 import DeliveryViewCollectorV1
from app.application.delivery.governed_sales_delivery import project_governed_answer_blocks_v2
from app.application.conversation.server_memory_service import ServerMemoryService
from app.core.config import Settings
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2, MetricGridBlockV2
from app.domain.agent_run.delivery_v2 import DeliveryContentInventoryV2, DeliveryPlanV2
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, AnswerViewEvent, DoneEvent, StartEvent
from app.schemas.sessions import MessageStructuredResultV2DTO
from app.tests.test_chat_delivery_view_sse_v1 import _view as _view_v1
from app.tests.test_governed_period_sum_downstream import _case as _period_sum_case
from app.tests.test_server_memory_primary import _enable_memory_flags, _service


def _view_v2() -> AnswerViewModelV2:
    snapshot, output, catalog, request = _period_sum_case()
    sections, blocks, degraded = project_governed_answer_blocks_v2(
        output,
        delivery_request=request,
        citation_catalog=catalog,
    )
    assert degraded == ()
    inventory = DeliveryContentInventoryV2.from_sources(
        snapshot=snapshot,
        analysis_output=output,
        citation_catalog=catalog,
    )
    plan = DeliveryPlanV2.create(
        delivery_plan_id="delivery-plan-answer-view-sse-v2",
        analysis_output_ref=output.to_ref(),
        analysis_output_hash=output.content_hash,
        request_ref=output.request_ref,
        content_inventory=inventory,
        surface=request.surface,
        format=request.format,
        detail_level=request.detail_level,
        locale=request.locale,
        timezone=request.timezone,
        sections=sections,
        citation_ids=inventory.citation_ids,
        created_at=request.requested_at,
    )
    return AnswerViewModelV2.create_from_plan(
        view_model_id="answer-view-sse-v2",
        delivery_plan=plan,
        content_inventory=inventory,
        analysis_output=output,
        verified_snapshot=snapshot,
        citation_catalog=catalog,
        status="partial",
        blocks=blocks,
        reason_codes=("DELIVERY_ANALYSIS_OUTPUT_LIMITED",),
        created_at=request.requested_at,
    )


def test_answer_view_event_version_dispatches_v1_and_v2() -> None:
    v1_event = AnswerViewEvent(view_model=_view_v1())
    v2_event = AnswerViewEvent(view_model=_view_v2())

    assert isinstance(v1_event.view_model, AnswerViewModelV1)
    assert v1_event.view_model.schema_version == "answer-view-model.v1"
    assert isinstance(v2_event.view_model, AnswerViewModelV2)
    assert v2_event.view_model.schema_version == "answer-view-model.v2"
    grid = next(
        block for block in v2_event.view_model.blocks if isinstance(block, MetricGridBlockV2)
    )
    wire_value = v2_event.model_dump(mode="json")["view_model"]["blocks"][0]["items"][0]["value"]
    assert wire_value == str(grid.items[0].value)
    assert isinstance(wire_value, str)


def test_existing_collector_publishes_v2_once_before_done() -> None:
    view = _view_v2()
    collector = DeliveryViewCollectorV1(view.request_id)
    collector.accept(view)
    collector.accept(view)

    async def completed_stream():
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    async def collect():
        return [event async for event in collector.wrap_stream(completed_stream())]

    events = asyncio.run(collect())

    assert [event.type.value for event in events] == ["answer_view", "done"]
    assert events[0].view_model == view


def test_existing_structured_result_v2_restores_answer_view_model_v2() -> None:
    view = _view_v2()
    payload = {
        "version": "message-structured-result.v2",
        "answer_view_model": view.model_dump(mode="json"),
    }

    restored = MessageStructuredResultV2DTO.model_validate(payload)

    assert isinstance(restored.answer_view_model, AnswerViewModelV2)
    assert restored.attachment_analysis_request is None
    assert restored.model_dump(mode="json") == {
        **payload,
        "attachment_analysis_request": None,
        "office_skill_run": None,
        "agent_files": None,
        "execution_progress": None,
        "shipment_followup": None,
        "supervisor_plan": None,
        "supervisor_state": None,
    }


def test_existing_structured_result_json_persists_and_restores_v2_without_migration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_memory_flags(monkeypatch)
    sessions = _service(tmp_path)
    sessions.create_session(session_type="qa", title="QA", session_id="session-v2")
    memory = ServerMemoryService(
        sessions,
        Settings(server_session_memory_mode="primary", _env_file=None),
    )
    view = _view_v2()
    prepared = memory.prepare(
        ChatRequest(
            message="2025 sales amount",
            session_id="session-v2",
            client_correlation_id="correlation-answer-view-v2",
            expected_session_revision=0,
        )
    )

    async def events():
        yield StartEvent(
            request_id=view.request_id,
            session_id="session-v2",
            timestamp="2026-08-24T00:00:00Z",
        )
        yield AnswerDeltaEvent(content="compatible analytics answer")
        yield AnswerViewEvent(view_model=view)
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    async def collect():
        return [
            event
            async for event in memory.wrap_stream(
                events(),
                prepared,
                retrieval_progress_text="progress",
            )
        ]

    asyncio.run(collect())

    assistant = sessions.list_messages("session-v2")[-1]
    restored = MessageStructuredResultV2DTO.model_validate(assistant.structured_result)
    assert isinstance(restored.answer_view_model, AnswerViewModelV2)
    assert restored.answer_view_model == view


def test_answer_view_event_rejects_unknown_view_version() -> None:
    payload = _view_v2().model_dump(mode="json")
    payload["schema_version"] = "answer-view-model.v3"

    with pytest.raises(ValidationError):
        AnswerViewEvent.model_validate({"type": "answer_view", "view_model": payload})
