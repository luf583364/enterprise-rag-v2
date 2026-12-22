"""Request-local observer for validated plans and actual executor/stage notifications."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
from collections import deque
from threading import Lock
from collections.abc import AsyncIterator, Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar
from app.domain.agent_run.verified_section import PendingSectionDelivery

from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    BusinessRecordsPayload,
    DocumentExcerptsPayload,
)
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.db.lf_order_detail import SALES_DETAIL, SHIPMENT_DETAIL
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.agent_run.task_progress_v2 import (
    ExecutionNodeProgressV2,
    ExecutionTaskProgressV2,
    NodeProgressStatus,
    ProgressPhase,
    ProgressStatus,
)
from app.domain.query_routing.hashing import canonical_sha256

_observer: ContextVar[ExecutionProgress | None] = ContextVar("execution_progress", default=None)
_T = TypeVar("_T")
_logger = logging.getLogger(__name__)
_detached_workers: set[asyncio.Task[object]] = set()


# Counts describe the returned payload, never an inferred answer or an estimate.
TRACE_QUERIES = {
    SALES_DETAIL: ("查询销售订单", "orders"),
    SHIPMENT_DETAIL: ("查询物流记录", "shipments"),
    "knowledge_search": ("检索企业知识库", "excerpts"),
    "descriptive_analytics": ("查询分析指标", "metrics"),
}


def query_activity(run_id, attempt, node, result: GoalToolResultV1 | None = None):
    label, kind = TRACE_QUERIES[node.capability_id]
    op = dict(
        operation_id="op-" + canonical_sha256([run_id, attempt, "query", node.node_id])[:16],
        tool_name=node.capability_id,
        label=label,
        kind="query",
        status="running",
    )
    if result is None:
        return dict(op, started_at=datetime.now(UTC).isoformat())
    op.update(
        started_at=result.started_at.astimezone(UTC).isoformat(),
        finished_at=result.completed_at.astimezone(UTC).isoformat(),
        elapsed_ms=result.duration_ms,
    )
    if result.status not in {"ok", "empty"}:
        op["status"] = (
            "blocked"
            if result.status in {"blocked", "denied"}
            else "cancelled"
            if result.status == "cancelled"
            else "failed"
        )
        return op
    op["status"] = "completed"
    payload = result.typed_payload
    if result.limitation_codes or result.tool_name != node.capability_id:
        return op
    if result.status == "empty":
        count = 0
    elif kind in {"orders", "shipments"} and isinstance(payload, BusinessRecordsPayload):
        key = "order_num" if kind == "orders" else "express_num"
        keys = [record.values.get(key) for record in payload.records]
        if payload.missing_fields or not all(keys) or len(set(keys)) != len(keys):
            return op
        count = len(keys)
    elif kind == "excerpts" and isinstance(payload, DocumentExcerptsPayload):
        count = len(payload.excerpts)
    elif kind == "metrics" and isinstance(payload, AggregateMetricsPayload):
        count = sum(item.value is not None for item in payload.metrics)
    else:
        return op
    return dict(op, observation={"kind": kind, "count": count})


class ExecutionProgress:
    def __init__(self, request_id: str, changed: Callable[[], None]) -> None:
        self.snapshot = ExecutionTaskProgressV2(
            request_id=request_id,
            sequence=1,
            plan_revision=0,
            phase="planning",
        )
        self._changed = changed
        self._node_ids: dict[str, str] = {}
        self.retrieval_invoked = False
        self.report_summary: ReportSummaryReadyV1 | None = None
        self.sections_enabled = False
        self.section_sequence = 0
        self._sections: deque[PendingSectionDelivery] = deque()
        self._sections_lock = Lock()
        self._section_count = 0

    def add_section(self, section: PendingSectionDelivery) -> None:
        with self._sections_lock:
            if not self.sections_enabled or self.snapshot.status != "running":
                return
            if self._section_count >= 128:
                return  # Bounded preview; the complete result still uses the final delivery path.
            self._sections.append(section)
            self._section_count += 1
        self._changed()

    def drain_sections(self):
        with self._sections_lock:
            sections = tuple(self._sections)
            self._sections.clear()
        return sections

    def update(self, **changes: object) -> None:
        if self.snapshot.status != "running":
            return
        payload = self.snapshot.model_dump()
        payload.update(changes, sequence=self.snapshot.sequence + 1)
        self.snapshot = ExecutionTaskProgressV2.model_validate(payload)
        try:
            self._changed()
        except Exception:
            _logger.warning("Execution progress observer unavailable")

    def bind(self, plan: ExecutionPlan, request_id: str, agent_run_id: str) -> None:
        if request_id != self.snapshot.request_id:
            return
        if self.snapshot.agent_run_id not in (None, agent_run_id):
            return
        if plan.revision <= self.snapshot.plan_revision:
            return
        self._node_ids = {
            node.node_id: f"step-{canonical_sha256(node.node_id)[:16]}" for node in plan.nodes
        }
        self.update(
            agent_run_id=agent_run_id,
            plan_revision=plan.revision,
            phase="execution",
            nodes=tuple(
                ExecutionNodeProgressV2(node_id=self._node_ids[node.node_id], ordinal=i)
                for i, node in enumerate(plan.nodes, 1)
            ),
        )

    def node(self, node_id: str, status: NodeProgressStatus) -> None:
        public_id = self._node_ids.get(node_id)
        if public_id is not None and status == "running":
            self.retrieval_invoked = True
        nodes = tuple(
            node.model_copy(update={"status": status})
            if node.node_id == public_id and node.status in {"pending", "running"}
            else node
            for node in self.snapshot.nodes
        )
        if nodes != self.snapshot.nodes:
            self.update(nodes=nodes)

    def business(self, evidence, outcome, *, include_queries: bool) -> None:
        """Publish only after the delivery source recheck. Never join raw records here."""
        run_id = self.snapshot.agent_run_id
        if not run_id or evidence.request_id != self.snapshot.request_id:
            return
        nodes = {node.node_id: node for node in outcome.compilation.plan.nodes}
        results = {result.content_hash: result for result in outcome.batch.results}
        operations = {op.operation_id: op.model_dump() for op in self.snapshot.operations}
        for entry in evidence.entries:
            result = results.get(entry.result_hash)
            if (
                not result
                or result.node_id != entry.node_id
                or result.request_id != evidence.request_id
            ):
                continue
            node = nodes[entry.node_id]
            if include_queries and node.capability_id in TRACE_QUERIES:
                op = query_activity(run_id, self.snapshot.plan_revision, node, result)
                operations[op["operation_id"]] = op
            for proof in entry.relation_proofs:
                parent = results.get(proof.source_result_hash)
                if (
                    parent is None
                    or parent.status != "ok"
                    or parent.limitation_codes
                    or result.status not in {"ok", "empty"}
                    or result.limitation_codes
                    or proof.relation.source_capability != SALES_DETAIL
                    or proof.relation.target_capability != SHIPMENT_DETAIL
                ):
                    continue
                links = proof.record_links
                matched = sum(bool(targets) for _, targets in links)
                identity = (
                    "op-"
                    + canonical_sha256(
                        [run_id, "matches", proof.source_result_hash, entry.result_hash]
                    )[:16]
                )
                operations[identity] = dict(
                    operation_id=identity,
                    kind="verify",
                    label="核对订单与物流记录",
                    status="completed",
                    finished_at=evidence.assessed_at.astimezone(UTC),
                    observation=dict(kind="matches", count=matched, unmatched=len(links) - matched),
                )
        if operations:
            self.update(
                operations=[dict(op, ordinal=i) for i, op in enumerate(operations.values(), 1)]
            )

    def finish(self, status: ProgressStatus) -> ExecutionTaskProgressV2:
        self.update(status=status)
        return self.snapshot

    def finish_delivery(
        self, status: Literal["ready", "partial", "refused", "failed"]
    ) -> ExecutionTaskProgressV2:
        outcomes: dict[str, ProgressStatus] = {
            "ready": "completed",
            "partial": "limited",
            "refused": "refused",
            "failed": "failed",
        }
        return self.finish(outcomes[status])


def observe_plan(plan: ExecutionPlan, request_id: str, agent_run_id: str) -> None:
    _notify("bind", plan, request_id, agent_run_id)


def observe_node(node_id: str, status: NodeProgressStatus) -> None:
    _notify("node", node_id, status)


def _notify(method: str, *args: object) -> None:
    observer = _observer.get()
    if observer is not None:
        try:
            getattr(observer, method)(*args)
        except Exception:
            # This projection is optional; mandatory authorization/audit is elsewhere.
            _logger.warning("Execution progress projection unavailable")


def observe_phase(request_id: str, phase: ProgressPhase) -> None:
    observer = _observer.get()
    if observer is not None and observer.snapshot.request_id == request_id:
        try:
            observer.update(phase=phase)
        except Exception:
            _logger.warning("Execution progress phase unavailable")


def current_section_observer(request_id: str) -> ExecutionProgress | None:
    observer = _observer.get()
    return (
        observer
        if observer is not None
        and observer.sections_enabled
        and observer.snapshot.request_id == request_id
        else None
    )


@dataclass(frozen=True)
class ObservedResult(Generic[_T]):
    value: _T | None
    progress: ExecutionProgress | None
    error: Exception | None = None


@dataclass(frozen=True)
class ReportSummaryReadyV1:
    view_model: AnswerViewModelV2


@dataclass(frozen=True)
class VerifiedSectionReadyV1:
    pending: PendingSectionDelivery
    sequence: int


class ProgressiveReportObserverV1:
    """Publish only the already validated, request-bound Delivery view."""

    def __init__(self, require_current: Callable[[], None]) -> None:
        self._require_current = require_current

    def publish(self, view: AnswerViewModelV2) -> None:
        self._require_current()
        if not view.artifacts or any(item.status != "pending" for item in view.artifacts):
            raise ValueError("progressive report requires a pending artifact")
        observer = _observer.get()
        if observer is not None:
            if (
                observer.snapshot.request_id != view.request_id
                or observer.report_summary is not None
            ):
                raise ValueError("report summary request or publication mismatch")
            observer.report_summary = ReportSummaryReadyV1(view)
            observer.update(phase="delivery")


async def stream_execution_progress(
    run: Callable[[], Awaitable[_T]],
    *,
    request_id: str,
    continue_on_disconnect: bool = False,
    heartbeat_seconds: float = 10.0,
    progress: ExecutionProgress | None = None,
    sections_enabled: bool = False,
) -> AsyncIterator[
    ExecutionTaskProgressV2 | ReportSummaryReadyV1 | VerifiedSectionReadyV1 | ObservedResult[_T]
]:
    """Coalesce intermediate snapshots in one slot; never block the executor.

    The caller seals completion only after its existing delivery consumer accepts
    the result. Report generation may continue after transport disconnect so its
    durable snapshot can be recovered by request ID; other work remains cancellable.
    """
    if heartbeat_seconds <= 0:
        raise ValueError("progress heartbeat must be positive")
    changed = asyncio.Event()
    loop = asyncio.get_running_loop()

    def notify() -> None:
        loop.call_soon_threadsafe(changed.set)

    if progress is not None and (
        progress.snapshot.request_id != request_id or progress.snapshot.status != "running"
    ):
        raise ValueError("progress continuation must belong to the same running request")
    observer = progress or ExecutionProgress(request_id, notify)
    observer.sections_enabled = sections_enabled
    if progress is not None:
        observer._changed = notify
        observer.update()

    async def execute() -> _T:
        token = _observer.set(observer)
        try:
            return await run()
        except asyncio.CancelledError:
            observer.finish("cancelled")
            raise
        except PermissionError:
            observer.finish("refused")
            raise
        except Exception:
            observer.finish("failed")
            raise
        finally:
            _observer.reset(token)
            changed.set()

    # Yield a real planning state before starting work; no unvalidated node list.
    yield observer.snapshot
    worker = asyncio.create_task(execute())
    delivered_sequence = observer.snapshot.sequence
    summary_delivered = False
    try:
        while True:
            try:
                await asyncio.wait_for(changed.wait(), timeout=heartbeat_seconds)
            except TimeoutError:
                # Advance only the payload-free progress sequence.  This keeps
                # the SSE connection visibly alive during bounded model calls
                # without exposing drafts or inventing execution facts.
                observer.update()
            changed.clear()
            pending_sections = observer.drain_sections()
            if observer.snapshot.status == "running":
                for section in pending_sections:
                    observer.section_sequence += 1
                    yield VerifiedSectionReadyV1(section, observer.section_sequence)
            if observer.report_summary is not None and not summary_delivered:
                summary_delivered = True
                yield observer.report_summary
            if observer.snapshot.sequence > delivered_sequence:
                delivered_sequence = observer.snapshot.sequence
                yield observer.snapshot
            if worker.done():
                try:
                    value = await worker
                except Exception as exc:
                    yield ObservedResult(None, observer, error=exc)
                else:
                    yield ObservedResult(value, observer)
                return
    finally:
        observer.sections_enabled = False
        observer.drain_sections()
        if continue_on_disconnect and not worker.done():
            detached = worker
            _detached_workers.add(detached)

            def discard(completed: asyncio.Task[object]) -> None:
                _detached_workers.discard(completed)
                try:
                    completed.result()
                except asyncio.CancelledError:
                    pass
                except Exception:
                    _logger.exception(
                        "Detached report generation failed",
                        extra={"request_id": request_id},
                    )

            detached.add_done_callback(discard)
        else:
            if not worker.done():
                worker.cancel()
            try:
                await worker
            except (asyncio.CancelledError, Exception):
                # The original worker failure is delivered by `await worker` above.
                pass
