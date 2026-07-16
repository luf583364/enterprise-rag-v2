from __future__ import annotations

import asyncio
import time

import pytest

from app.application.workspace_routing_service import WorkspaceRoutingService
from app.domain.workspace.intent_router import WorkspaceIntentCandidate, WorkspaceIntentRouter


@pytest.mark.anyio
async def test_workspace_decision_builds_sanitized_query_log_and_route_span():
    sink = _Sink()
    service = WorkspaceRoutingService(
        WorkspaceIntentRouter(), observability_sink=sink, release_id="release-1"
    )

    outcome = await service.decide("2020年销售额是多少？", preference="auto")
    service.record(outcome.telemetry)

    assert outcome.decision.route == "analytics"
    assert outcome.trace_id == outcome.telemetry.query_log.request_id
    assert outcome.telemetry.query_log.standalone_query == "2020年销售额是多少？"
    assert outcome.telemetry.query_log.semantic_query_type == "workspace_intent"
    assert outcome.telemetry.query_log.release_id == "release-1"
    assert sink.spans[0].name == "workspace.route"
    assert sink.spans[0].trace_id == outcome.trace_id
    assert sink.spans[0].attributes["final_route"] == "analytics"
    assert "2020年销售额" not in str(sink.spans[0].attributes)


@pytest.mark.anyio
async def test_logging_failure_never_changes_the_route_result():
    service = WorkspaceRoutingService(WorkspaceIntentRouter(), observability_sink=_BrokenSink())

    outcome = await service.decide("产品说明书中的技术参数", preference="auto")
    service.record(outcome.telemetry)

    assert outcome.decision.route == "knowledge"


@pytest.mark.anyio
async def test_slow_llm_fallback_times_out_to_clarify():
    def slow_fallback(_query: str) -> WorkspaceIntentCandidate:
        time.sleep(0.2)
        return WorkspaceIntentCandidate(
            route="knowledge", confidence=0.99, reason_codes=["LATE_RESULT"]
        )

    service = WorkspaceRoutingService(
        WorkspaceIntentRouter(fallback=slow_fallback), fallback_timeout_seconds=0.01
    )

    started = time.perf_counter()
    outcome = await service.decide("这个怎么样？", preference="auto")

    assert outcome.decision.route == "clarify"
    assert "FALLBACK_TIMEOUT" in outcome.decision.reason_codes
    assert time.perf_counter() - started < 0.15
    await asyncio.sleep(0.25)


class _Sink:
    def __init__(self) -> None:
        self.queries = []
        self.spans = []

    def record_query(self, record) -> None:
        self.queries.append(record)

    def record_span(self, record) -> None:
        self.spans.append(record)

    def record_audit(self, record) -> None:
        del record


class _BrokenSink:
    def record_query(self, _record) -> None:
        raise OSError("disk full")

    def record_span(self, _record) -> None:
        raise OSError("disk full")

    def record_audit(self, _record) -> None:
        raise OSError("disk full")
