"""Latency-bounded workspace routing plus fire-and-forget telemetry payloads."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

import anyio

from app.domain.observability.models import QueryLogRecord, utc_now_iso
from app.domain.observability.sink import NullSink, ObservabilitySink
from app.domain.observability.span import SpanRecord
from app.domain.workspace.intent_router import (
    WorkspaceIntentRouter,
    WorkspaceRouteDecision,
)
from app.domain.workspace.models import RoutingPreference


@dataclass(frozen=True)
class WorkspaceRouteTelemetry:
    query_log: QueryLogRecord
    route_span: SpanRecord


@dataclass(frozen=True)
class WorkspaceRoutingOutcome:
    trace_id: str
    decision: WorkspaceRouteDecision
    telemetry: WorkspaceRouteTelemetry


class WorkspaceRoutingService:
    def __init__(
        self,
        router: WorkspaceIntentRouter,
        *,
        observability_sink: ObservabilitySink | None = None,
        release_id: str | None = None,
        fallback_timeout_seconds: float = 3.0,
    ) -> None:
        self._router = router
        self._sink = observability_sink or NullSink()
        self._release_id = release_id
        self._fallback_timeout_seconds = max(0.01, fallback_timeout_seconds)

    async def decide(
        self,
        query: str,
        *,
        preference: RoutingPreference = "auto",
    ) -> WorkspaceRoutingOutcome:
        trace_id = str(uuid.uuid4())
        started_iso = utc_now_iso()
        started = time.perf_counter()
        decision: WorkspaceRouteDecision | None = None

        with anyio.move_on_after(self._fallback_timeout_seconds) as scope:
            decision = await anyio.to_thread.run_sync(
                lambda: self._router.resolve(query, preference=preference),
                abandon_on_cancel=True,
            )
        if scope.cancel_called or decision is None:
            decision = WorkspaceRouteDecision(
                route="clarify",
                decision_source="clarify",
                confidence=0.0,
                reason_codes=["NO_STRONG_RULE", "FALLBACK_TIMEOUT"],
                fallback_used=True,
            )

        elapsed_ms = max(0, round((time.perf_counter() - started) * 1000))
        ended_iso = utc_now_iso()
        telemetry = WorkspaceRouteTelemetry(
            query_log=QueryLogRecord(
                request_id=trace_id,
                route=decision.route,
                query_type="workspace_intent",
                release_id=self._release_id,
                latency_ms=elapsed_ms,
                semantic_query_type="workspace_intent",
                refused=decision.route == "clarify",
                reason_codes=decision.reason_codes,
                standalone_query=query,
            ),
            route_span=SpanRecord(
                trace_id=trace_id,
                name="workspace.route",
                start_ts=started_iso,
                end_ts=ended_iso,
                duration_ms=elapsed_ms,
                attributes={
                    "preference": preference,
                    "final_route": decision.route,
                    "decision_source": decision.decision_source,
                    "fallback_used": decision.fallback_used,
                    "confidence_milli": round(decision.confidence * 1000),
                    "reason_codes": ",".join(decision.reason_codes),
                    "rule_version": decision.rule_version,
                    "hybrid_task_count": (
                        len(decision.hybrid_plan.tasks) if decision.hybrid_plan else 0
                    ),
                },
                release_id=self._release_id,
            ),
        )
        return WorkspaceRoutingOutcome(
            trace_id=trace_id,
            decision=decision,
            telemetry=telemetry,
        )

    def record(self, telemetry: WorkspaceRouteTelemetry) -> None:
        """Best effort only: routing correctness never depends on telemetry IO."""

        try:
            self._sink.record_query(telemetry.query_log)
        except Exception:
            pass
        try:
            self._sink.record_span(telemetry.route_span)
        except Exception:
            pass
