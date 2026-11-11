"""Synthetic, closed Analysis/Delivery fixtures; no customer source or model."""

import asyncio
import json
from pathlib import Path
from functools import lru_cache
from types import SimpleNamespace
import importlib

import pytest
import yaml
from pydantic import ValidationError

from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.delivery.delivery_incremental_stream_v1 import delivery_chunks
from app.application.delivery.delivery_view_stream_v1 import DeliveryViewCollectorV1
from app.core.config import FeatureFlags
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerViewEvent,
    DeliveryChunkEvent,
    DoneEvent,
    ErrorEvent,
    StartEvent,
    sse,
)
from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.tests.test_delivery_planner_v1 import _delivery_case
from app.tests.test_governed_sales_delivery import _analysis_output, _deliver


@lru_cache(maxsize=1)
def fixture_views():
    _, snapshot, output, catalog, _, result = _delivery_case("analytics")
    v1 = DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)
    _, v2, _ = _deliver(_analysis_output(months=3))
    assert v2 is not None
    return v1, v2


def test_presentation_capabilities_are_version_negotiated_without_changing_v1_wire():
    view = fixture_views()[0]
    legacy = list(delivery_chunks(view))[0]
    current = list(delivery_chunks(view, version="delivery-stream.v2"))[0]
    assert "capabilities" not in legacy.model_dump(mode="json")["payload"]
    assert current.schema_version == "delivery-stream.v2"
    assert current.payload.capabilities == view.capabilities
    assert (
        ChatRequest(
            message="synthetic", delivery_stream_version="delivery-stream.v2"
        ).delivery_stream_version
        == current.schema_version
    )
    assert current.payload.expected_content_hash == legacy.payload.expected_content_hash


@pytest.mark.parametrize("index", [0, 1])
def test_items_are_only_published_by_true_chunks_with_original_values(index):
    view = fixture_views()[index]
    chunks = list(delivery_chunks(view))
    assert [e.sequence for e in chunks] == list(range(1, len(chunks) + 1))
    assert all(e.request_id == e.trace_id == view.request_id for e in chunks)
    assert chunks[0].payload.operation == "begin"
    for e in chunks:
        assert DeliveryChunkEvent.model_validate_json(e.model_dump_json()).model_dump(
            mode="json"
        ) == e.model_dump(mode="json")
    for block in view.blocks:
        events = [
            e.payload for e in chunks if getattr(e.payload, "block_id", None) == block.block_id
        ]
        if block.kind in {"artifact", "actions"}:
            assert not events
            continue
        start = next(
            e.payload.header
            for e in chunks
            if e.payload.operation == "block_start" and e.payload.header.block_id == block.block_id
        )
        header = start.model_dump(mode="json")
        assert "rows" not in header and "body" not in header
        if block.kind == "summary":
            assert "".join(e.content for e in events if e.operation == "text") == block.body
        elif block.kind == "metric_grid":
            assert all("value" not in item for item in header["items"])
            assert [
                e.item.model_dump(mode="json") for e in events if e.operation == "metric"
            ] == block.model_dump(mode="json")["items"]
        elif block.kind == "data_table":
            assert [
                e.row.model_dump(mode="json") for e in events if e.operation == "row"
            ] == block.model_dump(mode="json")["rows"]
        elif block.kind == "chart":
            assert "accessible_summary" not in header
            assert all("values" not in series for series in header["series"])
            periods = [e for e in events if e.operation == "chart_period"]
            for period in periods:
                assert [v.series_id for v in period.values] == [s.series_id for s in block.series]
                assert [v.value for v in period.values] == [
                    s["values"][period.index] for s in block.model_dump(mode="json")["series"]
                ]
        assert events[-1].operation == "block_end"


def collect(view, *, enabled=True, fail=False, done=True, conflict=False):
    collector = DeliveryViewCollectorV1(view.request_id, incremental=enabled)
    collector.accept(view)
    if conflict:
        collector.accept(view.model_copy(update={"content_hash": "0" * 64}))

    async def source():
        yield StartEvent(
            request_id=view.request_id,
            session_id="synthetic-session",
            timestamp="2026-10-20T00:00:00Z",
        )
        if fail:
            yield ErrorEvent(code="synthetic_failure", message="test failure")
        if done:
            yield DoneEvent(request_id=view.request_id, latency_ms=1)

    async def run():
        return [event async for event in collector.wrap_stream(source())]

    return asyncio.run(run())


@pytest.mark.parametrize("enabled", [False, True])
def test_final_view_remains_once_and_disabled_path_is_unchanged(enabled):
    view = fixture_views()[0]
    events = collect(view, enabled=enabled)
    assert (
        sum(isinstance(e, DeliveryChunkEvent) for e in events) > 0
        if enabled
        else not any(isinstance(e, DeliveryChunkEvent) for e in events)
    )
    assert [e.view_model for e in events if isinstance(e, AnswerViewEvent)] == [view]
    assert isinstance(events[-1], DoneEvent)
    assert isinstance(events[-2], AnswerViewEvent)
    assert all(
        "event: delivery_chunk" in sse(e) for e in events if isinstance(e, DeliveryChunkEvent)
    )


@pytest.mark.parametrize("options", [{"fail": True}, {"done": False}, {"conflict": True}])
def test_failed_or_unsealed_input_never_becomes_draft(options):
    events = collect(fixture_views()[0], **options)
    assert not any(isinstance(e, DeliveryChunkEvent) for e in events)


def test_budget_degrades_explicitly_to_original_final_view(monkeypatch):
    monkeypatch.setattr(
        "app.application.delivery.delivery_incremental_stream_v1.MAX_DELIVERY_CHUNKS", 1
    )
    events = collect(fixture_views()[0])
    assert not any(isinstance(e, DeliveryChunkEvent) for e in events)
    assert any(getattr(e, "code", None) == "delivery_incremental_budget_exceeded" for e in events)
    assert sum(isinstance(e, AnswerViewEvent) for e in events) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": "delivery-stream.v999"},
        {"trace_id": "another-request"},
        {"sequence": 0},
        {"extra": True},
    ],
)
def test_schema_rejects_unknown_or_mismatched_envelope(change):
    event = next(delivery_chunks(fixture_views()[0])).model_dump(mode="json")
    with pytest.raises(ValidationError):
        DeliveryChunkEvent.model_validate({**event, **change})


def test_flag_contract_and_negotiation(monkeypatch):
    monkeypatch.delenv("FF_V2_DELIVERY_INCREMENTAL_SSE_V1", raising=False)
    assert FeatureFlags(_env_file=None).delivery_incremental_sse_v1 is False
    assert (
        FeatureFlags(
            delivery_incremental_sse_v1=True, delivery_view_sse_v1=True, _env_file=None
        ).delivery_incremental_sse_v1
        is True
    )
    with pytest.raises(ValidationError):
        FeatureFlags(delivery_incremental_sse_v1=True, _env_file=None)
    assert ChatRequest(message="synthetic").delivery_stream_version is None
    assert (
        ChatRequest(
            message="synthetic", delivery_stream_version="delivery-stream.v1"
        ).delivery_stream_version
        == "delivery-stream.v1"
    )
    with pytest.raises(ValidationError):
        ChatRequest(message="synthetic", delivery_stream_version="future")
    root = Path(__file__).resolve().parents[4]
    example = (root / ".env.example").read_text(encoding="utf-8")
    assert "FF_V2_DELIVERY_INCREMENTAL_SSE_V1=false" in example
    for relative, expected in [
        ("apps/api/config/application.example.yaml", False),
        ("apps/api/config/application.local.yaml", True),
    ]:
        path = configuration_surface_path(root, relative)
        flags = yaml.safe_load(path.read_text(encoding="utf-8"))["feature_flags"]
        assert flags["delivery_incremental_sse_v1"] is expected


@pytest.mark.parametrize(
    "enabled,negotiated,stream",
    [
        (e, n, s)
        for e in (False, True)
        for n in (None, "delivery-stream.v1", "delivery-stream.v2")
        for s in (False, True)
    ],
)
def test_actual_chat_route_requires_switch_stream_and_version(
    monkeypatch, enabled, negotiated, stream
):
    from app.tests.test_chat_ingress_compatibility import (
        _chat_container,
        _RuntimeProvider,
        _EnvelopeSessionStore,
        _principal,
    )
    from app.core.config import Settings
    from app.schemas.events import AnswerDeltaEvent, RouteEvent

    module = importlib.import_module("app.api.chat")
    view = fixture_views()[0]
    monkeypatch.setenv("FF_V2_QUERY_ENVELOPE_V1", "true")
    monkeypatch.setenv("FF_V2_DELIVERY_VIEW_SSE_V1", "true")
    monkeypatch.setenv("FF_V2_DELIVERY_INCREMENTAL_SSE_V1", str(enabled).lower())
    monkeypatch.setattr(module, "uuid", SimpleNamespace(uuid4=lambda: view.request_id))

    async def producer(request, **kwargs):
        yield StartEvent(
            request_id=view.request_id,
            session_id=request.session_id,
            timestamp="2026-10-20T00:00:00Z",
        )
        yield RouteEvent(route="chat", reason="synthetic controlled route", flags={})
        kwargs["delivery_view_consumer"](view)
        yield AnswerDeltaEvent(content="synthetic compatible text")
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    monkeypatch.setattr(module, "run_chat_stream", producer)
    settings = Settings(_env_file=None, server_session_memory_mode="disabled")
    container = _chat_container(
        runtime_snapshot_provider=_RuntimeProvider(), session_message_store=_EnvelopeSessionStore()
    )

    async def run():
        response = await module.chat(
            ChatRequest(
                message="synthetic",
                session_id="conversation-1",
                stream=stream,
                delivery_stream_version=negotiated,
            ),
            container=container,
            role="analyst",
            settings=settings,
            principal=_principal(),
        )
        if not stream:
            assert response.request_id == view.request_id
            assert "delivery_chunk" not in response.model_dump_json()
            return
        body = "".join([part async for part in response.body_iterator])
        assert ("event: delivery_chunk" in body) is bool(enabled and negotiated)
        if enabled and negotiated:
            chunks = [
                json.loads(line[6:])
                for event in body.split("\n\n")
                if event.startswith("event: delivery_chunk\n")
                for line in event.splitlines()
                if line.startswith("data: ")
            ]
            assert chunks and all(chunk["schema_version"] == negotiated for chunk in chunks)
            begin = chunks[0]["payload"]
            if negotiated == "delivery-stream.v2":
                assert begin["capabilities"] == [
                    item.model_dump(mode="json") for item in view.capabilities
                ]
            else:
                assert "capabilities" not in begin
        assert body.count("event: answer_view\n") == 1
        assert body.rstrip().endswith('"latency_ms": 1}')

    asyncio.run(run())


def export_fixture(path: Path):
    """Explicit test-only cross-language wire samples; all views use synthetic evidence."""
    path.write_text(
        json.dumps(
            [
                {
                    "view": v.model_dump(mode="json"),
                    "chunks": [e.model_dump(mode="json") for e in delivery_chunks(v)],
                }
                for v in fixture_views()
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
