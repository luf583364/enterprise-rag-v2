from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.api.chat import _consume_delivery_view
from app.application.delivery.answer_view_projector_v1 import (
    DeterministicAnswerViewProjectorV1,
)
from app.application.conversation.chat_service import chat_response_from_stream
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.delivery.delivery_view_stream_v1 import DeliveryViewCollectorV1
from app.domain.agent_run.answer_view_model import ArtifactDescriptorV1
from app.domain.observability.sink import NullSink
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    DoneEvent,
    ErrorEvent,
    RouteEvent,
    StartEvent,
    WarningEvent,
)
from app.tests.test_delivery_planner_v1 import _delivery_case
from app.core.config import Settings
from app.domain.identity.models import IdentityPrincipal, UserRole


def _view():
    _, snapshot, output, catalog, _, result = _delivery_case("db")
    return DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )


def _report_view():
    _, snapshot, output, catalog, request, _ = _delivery_case("db", surface="report")
    result = DeterministicDeliveryPlannerV1(report_runtime_enabled=True).plan(
        request,
        snapshot,
    )
    return DeterministicAnswerViewProjectorV1(report_runtime_enabled=True).project(
        result, output, snapshot, catalog
    )


def test_answer_view_is_published_once_after_legacy_text_and_before_done() -> None:
    view = _view()
    collector = DeliveryViewCollectorV1(view.request_id)

    async def legacy_events():
        yield StartEvent(
            request_id=view.request_id,
            session_id="session-1",
            timestamp="2026-07-27T00:00:00Z",
        )
        yield AnswerDeltaEvent(content="compatible legacy answer")
        yield DoneEvent(request_id=view.request_id, latency_ms=9)
        collector.accept(view)
        collector.accept(view)

    async def collect():
        return [event async for event in collector.wrap_stream(legacy_events())]

    events = asyncio.run(collect())

    assert [event.type.value for event in events] == [
        "start",
        "answer_delta",
        "answer_view",
        "done",
    ]
    assert isinstance(events[-2], AnswerViewEvent)
    assert events[-2].view_model == view


def test_legacy_non_stream_response_ignores_answer_view_and_keeps_text() -> None:
    view = _view()

    async def events():
        yield StartEvent(
            request_id=view.request_id,
            session_id="session-1",
            timestamp="2026-07-27T00:00:00Z",
        )
        yield AnswerDeltaEvent(content="compatible legacy answer")
        yield AnswerViewEvent(view_model=view)
        yield DoneEvent(request_id=view.request_id, latency_ms=9)

    response = asyncio.run(chat_response_from_stream(events()))

    assert response.answer == "compatible legacy answer"
    assert response.request_id == view.request_id


def test_conflicting_view_models_keep_compatible_answer_and_emit_warning() -> None:
    view = _view()
    collector = DeliveryViewCollectorV1(view.request_id)
    collector.accept(view)
    collector.accept(view.model_copy(update={"content_hash": "f" * 64}))

    async def completed_stream():
        yield DoneEvent(request_id=view.request_id, latency_ms=9)

    async def consume():
        return [event async for event in collector.wrap_stream(completed_stream())]

    events = asyncio.run(consume())

    assert [event.type.value for event in events] == ["warning", "done"]
    assert events[0].code == "delivery_view_conflict"


def test_buffered_view_is_not_published_after_terminal_error() -> None:
    view = _view()
    collector = DeliveryViewCollectorV1(view.request_id)
    collector.accept(view)

    async def failed_stream():
        yield ErrorEvent(code="delivery_access_revoked", message="本次回答无法继续交付。")
        yield DoneEvent(request_id=view.request_id, latency_ms=9)

    async def consume():
        return [event async for event in collector.wrap_stream(failed_stream())]

    assert [event.type.value for event in asyncio.run(consume())] == ["error", "done"]


def test_collector_rejects_an_event_after_done() -> None:
    import pytest

    collector = DeliveryViewCollectorV1("request-1")

    async def invalid_stream():
        yield DoneEvent(request_id="request-1", latency_ms=9)
        yield AnswerDeltaEvent(content="late content")

    async def consume():
        return [event async for event in collector.wrap_stream(invalid_stream())]

    with pytest.raises(RuntimeError, match="event emitted after done"):
        asyncio.run(consume())


def test_unavailable_attachment_view_keeps_typed_analysis_terminal_stage() -> None:
    collector = DeliveryViewCollectorV1("request-attachment-analysis-failed")
    collector.mark_attempted()

    async def terminal_stream():
        yield RouteEvent(
            route="clarify",
            reason="ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
            terminal_stage="analysis",
            flags={"route_plan_disposition": "reject"},
        )
        yield DoneEvent(request_id="request-attachment-analysis-failed", latency_ms=29_220)

    async def consume():
        return [event async for event in collector.wrap_stream(terminal_stream())]

    events = asyncio.run(consume())

    assert [event.type.value for event in events] == ["route", "warning", "done"]
    assert isinstance(events[0], RouteEvent)
    assert events[0].terminal_stage == "analysis"
    assert isinstance(events[1], WarningEvent)
    assert events[1].code == "delivery_view_unavailable"


def test_governed_report_runtime_persists_only_report_artifact_views(monkeypatch) -> None:
    view = _view()
    report_view = view.model_copy(
        update={
            "artifacts": (
                ArtifactDescriptorV1(
                    artifact_id="report-artifact-1",
                    kind="report",
                    version="report-snapshot.v1-planned",
                    title="治理报告",
                    status="pending",
                    snapshot_ref=view.delivery_plan_ref,
                    available_formats=(),
                    created_at=view.created_at,
                ),
            )
        }
    )
    saved = []
    container = SimpleNamespace(
        report_service=SimpleNamespace(
            save_from_answer_view=lambda model, **kwargs: (
                saved.append((model, kwargs))
                or SimpleNamespace(report_id="report-artifact-1", content_hash="a" * 64)
            )
        )
    )
    monkeypatch.setenv("FF_V2_GOVERNED_REPORT_NARRATIVES_V1", "true")
    monkeypatch.setenv("FF_V2_DELIVERY_VIEW_MODEL_V1", "true")
    settings = Settings(_env_file=None)
    principal = IdentityPrincipal(
        user_id="owner-1",
        username="owner-1",
        display_name="Owner",
        email=None,
        department=None,
        role=UserRole.ANALYST,
        must_change_password=False,
        session_id="session-owner-1",
        expires_at=view.created_at,
    )

    _consume_delivery_view(
        view,
        delivery_view=None,
        settings=settings,
        principal=principal,
        role="analyst",
        container=container,
    )
    assert saved == []
    _consume_delivery_view(
        report_view,
        delivery_view=None,
        settings=settings,
        principal=principal,
        role="analyst",
        container=container,
    )
    assert saved == [(report_view, {"created_by": "owner-1", "created_by_role": "analyst"})]


def test_report_view_is_promoted_only_after_snapshot_is_persisted(monkeypatch) -> None:
    report_view = _report_view()
    collector = DeliveryViewCollectorV1(report_view.request_id)
    report_id = report_view.artifacts[0].artifact_id
    container = SimpleNamespace(
        observability_sink=NullSink(),
        release_id="release-test",
        report_service=SimpleNamespace(
            save_from_answer_view=lambda *_args, **_kwargs: SimpleNamespace(
                report_id=report_id,
                content_hash="b" * 64,
            )
        ),
    )
    monkeypatch.setenv("FF_V2_GOVERNED_REPORT_NARRATIVES_V1", "true")
    monkeypatch.setenv("FF_V2_DELIVERY_VIEW_MODEL_V1", "true")
    settings = Settings(_env_file=None)

    _consume_delivery_view(
        report_view,
        delivery_view=collector,
        settings=settings,
        principal=_principal(report_view),
        role="analyst",
        container=container,
    )
    published = _published_view(collector, report_view.request_id)

    assert report_view.artifacts[0].status == "pending"
    assert published.artifacts[0].status == "ready"
    assert published.artifacts[0].snapshot_ref.artifact_id == report_id
    assert published.artifacts[0].snapshot_ref.artifact_hash == "b" * 64
    assert set(published.artifacts[0].available_formats) == {"html", "xlsx", "csv"}
    actions = next(block for block in published.blocks if block.kind == "actions")
    assert all(action.enabled for action in actions.actions if action.action_type != "export_pdf")
    assert not next(
        action for action in actions.actions if action.action_type == "export_pdf"
    ).enabled


def test_report_store_failure_degrades_artifact_without_breaking_answer(monkeypatch) -> None:
    report_view = _report_view()
    collector = DeliveryViewCollectorV1(report_view.request_id)

    class FailingService:
        def save_from_answer_view(self, *_args, **_kwargs):
            raise RuntimeError("database unavailable")

    container = SimpleNamespace(
        observability_sink=NullSink(),
        release_id="release-test",
        report_service=FailingService(),
    )
    monkeypatch.setenv("FF_V2_GOVERNED_REPORT_NARRATIVES_V1", "true")
    monkeypatch.setenv("FF_V2_DELIVERY_VIEW_MODEL_V1", "true")
    settings = Settings(_env_file=None)

    _consume_delivery_view(
        report_view,
        delivery_view=collector,
        settings=settings,
        principal=_principal(report_view),
        role="analyst",
        container=container,
    )
    published = _published_view(collector, report_view.request_id)

    assert published.status == "partial"
    assert published.artifacts[0].status == "failed"
    assert "DELIVERY_REPORT_PERSISTENCE_FAILED" in published.reason_codes
    actions = next(block for block in published.blocks if block.kind == "actions")
    assert next(
        action for action in actions.actions if action.action_type == "view_evidence"
    ).enabled
    assert all(
        not action.enabled for action in actions.actions if action.action_type != "view_evidence"
    )


def test_report_ready_view_exposes_pdf_only_when_pdf_runtime_is_enabled(monkeypatch) -> None:
    report_view = _report_view()
    collector = DeliveryViewCollectorV1(report_view.request_id)
    report_id = report_view.artifacts[0].artifact_id
    container = SimpleNamespace(
        observability_sink=NullSink(),
        release_id="release-test",
        report_service=SimpleNamespace(
            save_from_answer_view=lambda *_args, **_kwargs: SimpleNamespace(
                report_id=report_id,
                content_hash="c" * 64,
            )
        ),
    )
    monkeypatch.setenv("FF_V2_GOVERNED_REPORT_NARRATIVES_V1", "true")
    monkeypatch.setenv("FF_V2_DELIVERY_VIEW_MODEL_V1", "true")
    monkeypatch.setenv("FF_V2_REPORT_PDF", "true")
    settings = Settings(_env_file=None)

    _consume_delivery_view(
        report_view,
        delivery_view=collector,
        settings=settings,
        principal=_principal(report_view),
        role="analyst",
        container=container,
    )
    published = _published_view(collector, report_view.request_id)

    assert "pdf" in published.artifacts[0].available_formats
    actions = next(block for block in published.blocks if block.kind == "actions")
    assert next(action for action in actions.actions if action.action_type == "export_pdf").enabled


def _principal(view):
    return IdentityPrincipal(
        user_id="owner-1",
        username="owner-1",
        display_name="Owner",
        email=None,
        department=None,
        role=UserRole.ANALYST,
        must_change_password=False,
        session_id="session-owner-1",
        expires_at=view.created_at,
    )


def _published_view(collector, request_id):
    async def completed_stream():
        yield DoneEvent(request_id=request_id, latency_ms=9)

    async def consume():
        return [event async for event in collector.wrap_stream(completed_stream())]

    events = asyncio.run(consume())
    return next(event.view_model for event in events if isinstance(event, AnswerViewEvent))
