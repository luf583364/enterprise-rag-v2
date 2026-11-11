"""One request-local diagnostic record for every chat transport and runtime branch."""

from __future__ import annotations

import logging
import time
from threading import Lock
from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel

from app.domain.identity.models import IdentityPrincipal
from app.domain.observability.models import (
    ANSWER_PREVIEW_CHARS,
    AuditRecord,
    QueryLogRecord,
    RETRIEVAL_RESULT_COUNTS,
    utc_now_iso,
)
from app.domain.observability.sink import (
    DiagnosticPersistenceError,
    ObservabilitySink,
    observation_scope,
)
from app.domain.observability.span import SpanRecord
from app.domain.observability.operation_result_projection import stage_result
from app.domain.observability.operation_snapshot import SafeArtifactRefV1
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    ContextEvent,
    DoneEvent,
    ErrorEvent,
    OfficeSkillRunEventV1,
    RetrievalEvent,
    RouteEvent,
    StartEvent,
)

logger = logging.getLogger(__name__)

# These events describe an explicitly skipped retrieval, not a backend call.
RETRIEVAL_SKIPPED_PLANNERS = frozenset({"p1_stub", "route_plan_guard", "direct_answer_no_tools"})


def answer_view_text(view: dict[str, Any]) -> str:
    """Read existing display text only; never serialize bindings or internal metadata."""
    parts: list[str] = []
    for block in view.get("blocks", []):
        kind = block.get("kind")
        if kind == "summary":
            parts.extend(str(block[key]) for key in ("headline", "body") if block.get(key))
        elif kind in {"key_findings", "limitations"}:
            text_key = "message" if kind == "limitations" else "text"
            parts.extend(
                str(item[text_key]) for item in block.get("items", []) if item.get(text_key)
            )
        elif kind == "refusal":
            parts.extend(str(block[key]) for key in ("title", "message") if block.get(key))
        elif kind == "metric_grid":
            parts.extend(
                f"{item.get('label', '')}: {item['formatted_value']}"
                for item in block.get("items", [])
                if item.get("formatted_value") is not None
            )
        elif kind == "data_table":
            parts.append(
                " | ".join(str(item.get("label", "")) for item in block.get("columns", []))
            )
            for row in block.get("rows", []):
                parts.append(
                    " | ".join(
                        str(cell.get("formatted_value") or "") for cell in row.get("cells", [])
                    )
                )
        elif kind == "chart" and block.get("accessible_summary"):
            parts.append(str(block["accessible_summary"]))
        elif kind == "artifact" and block.get("title"):
            parts.append(str(block["title"]))
    return "\n".join(parts)


class QueryLogStream:
    """Preserve detailed legacy metrics, filling missing records from emitted events.

    Done is published only after upstream finalizers and this write complete. This
    avoids losing after-Done logs when an SSE consumer stops at its terminal event.
    Required mode persists acceptance first and fails closed on diagnostic loss.
    Optional mode preserves the legacy best-effort behavior.
    """

    def __init__(
        self,
        sink: ObservabilitySink,
        *,
        request: ChatRequest,
        principal: IdentityPrincipal | None,
        release_id: str | None,
        request_id: str | None = None,
        required: bool = False,
        reused_request_id: str | None = None,
    ) -> None:
        self._sink = sink
        self.required = required
        self._reused_request_id = reused_request_id
        self._persistence_failed = False
        self._begun = False
        self._request = request
        self._principal = principal
        self._release_id = release_id
        self._request_id = request_id
        self._started = time.monotonic()
        self._ts = utc_now_iso()
        self._record: QueryLogRecord | None = None
        self._values: dict[str, Any] = {
            "route": "unknown",
            "query_type": "unknown",
            "standalone_query": request.message,
        }
        self._preview = ""
        self._view: dict[str, Any] | None = None
        self._error: str | None = None
        self._office_run_id: str | None = None
        self._retrieval_results: list[SpanRecord] = []
        self._metrics_lock = Lock()

    def record_query(self, record: QueryLogRecord) -> None:
        self._record = record

    def record_audit(self, record: AuditRecord) -> None:
        self.check_persistence()
        try:
            self._sink.record_audit(record)
        except Exception as exc:
            if self.required:
                self._persistence_failed = True
                raise DiagnosticPersistenceError() from exc
            raise

    def record_span(self, record: SpanRecord) -> None:
        self.check_persistence()
        if record.name == "retrieval.result" and record.trace_id == self._request_id:
            with self._metrics_lock:
                self._retrieval_results.append(record)
        try:
            self._sink.record_span(record)
            if self.required and record.attributes.get("projection_rejected") is True:
                self._persistence_failed = True
                raise DiagnosticPersistenceError()
        except Exception as exc:
            if self.required:
                self._persistence_failed = True
                raise DiagnosticPersistenceError() from exc
            raise

    def check_persistence(self) -> None:
        if self.required and self._persistence_failed:
            raise DiagnosticPersistenceError()

    def begin(self) -> None:
        self.check_persistence()
        if self._begun:
            return
        if not self._request_id or not getattr(self._sink, "durable", False):
            raise DiagnosticPersistenceError()
        actor = self._principal
        try:
            self._sink.record_query(
                QueryLogRecord(
                    request_id=self._request_id,
                    ts=self._ts,
                    session_id=self._request.session_id,
                    release_id=self._release_id,
                    actor_id=actor.user_id if actor else None,
                    actor_username=actor.username if actor else None,
                    actor_display_name=actor.display_name if actor else None,
                    route="unknown",
                    query_type="pending",
                    latency_ms=0,
                    reason_codes=["REQUEST_OUTCOME_PENDING"],
                )
            )
            if self._reused_request_id:
                self._values.update(
                    route="attachment_reuse",
                    query_type="authorized_result_reuse",
                    terminal_stage="delivery",
                )
                for layer in ("execution", "evidence", "analysis"):
                    stage = stage_result(layer, "partial", authority="legacy").model_copy(
                        update={
                            "status": "not_applicable",
                            "reason_codes": ("AUTHORIZED_RESULT_REUSED",),
                        }
                    )
                    self.record_span(
                        SpanRecord(
                            trace_id=self._request_id,
                            name=f"operation.{layer}",
                            start_ts=self._ts,
                            end_ts=self._ts,
                            release_id=self._release_id,
                            attributes={
                                "operation_stage": stage.model_dump_json(),
                                "reused_request_id": self._reused_request_id,
                            },
                        )
                    )
            self._begun = True
        except Exception as exc:
            self._persistence_failed = True
            raise DiagnosticPersistenceError() from exc

    def accept_view(self, view: BaseModel) -> None:
        self._view = view.model_dump(mode="json")

    async def wrap_stream(
        self, events: AsyncIterator[BaseModel], *, progress_text: str
    ) -> AsyncIterator[BaseModel]:
        started = False
        stream = self._run_stream(events, progress_text=progress_text)
        try:
            if self.required:
                self.begin()
            async for event in stream:
                started = started or isinstance(event, StartEvent)
                yield event
        except DiagnosticPersistenceError:
            if not started and self._request_id:
                yield StartEvent(
                    request_id=self._request_id,
                    session_id=self._request.session_id,
                    timestamp=self._ts,
                )
            yield ErrorEvent(
                code=DiagnosticPersistenceError.code,
                message="诊断记录不可用，本次请求已停止。请联系管理员检查日志存储。",
            )
        finally:
            await stream.aclose()

    async def _run_stream(
        self, events: AsyncIterator[BaseModel], *, progress_text: str
    ) -> AsyncIterator[BaseModel]:
        done: DoneEvent | None = None
        try:
            while True:
                try:
                    with observation_scope(self, self._request_id, self._release_id):
                        event = await anext(events)
                    self.check_persistence()
                except StopAsyncIteration:
                    break
                if isinstance(event, StartEvent):
                    if self._reused_request_id == event.request_id:
                        event = event.model_copy(
                            update={"request_id": self._request_id, "timestamp": self._ts}
                        )
                    if self.required and event.request_id != self._request_id:
                        raise DiagnosticPersistenceError()
                    self._request_id = event.request_id
                    self._ts = event.timestamp
                elif isinstance(event, ContextEvent):
                    self._values["standalone_query"] = event.standalone_query
                elif isinstance(event, RouteEvent):
                    self._values.update(route=event.route, query_type=event.reason)
                    if event.terminal_stage is not None:
                        self._values["terminal_stage"] = event.terminal_stage
                elif isinstance(event, RetrievalEvent):
                    self._values.update(
                        table_fact_hits=event.table_fact_hits,
                        vector_hits=event.vector_hits,
                        rerank_hits=event.rerank_hits,
                        retrieval_invoked=event.planner not in RETRIEVAL_SKIPPED_PLANNERS,
                        execution_invoked=event.planner not in RETRIEVAL_SKIPPED_PLANNERS,
                    )
                elif isinstance(event, AnswerDeltaEvent) and event.content != progress_text:
                    self._preview = (self._preview + event.content)[:ANSWER_PREVIEW_CHARS]
                elif isinstance(event, AnswerViewEvent):
                    self.accept_view(event.view_model)
                elif isinstance(event, OfficeSkillRunEventV1):
                    self._office_run_id = event.run_id
                elif isinstance(event, ErrorEvent):
                    self._error = event.code
                    if self._values["route"] == "unknown":
                        self._values["terminal_stage"] = (
                            "authorization"
                            if event.code.startswith(("network_", "egress_"))
                            else "routing"
                        )
                elif isinstance(event, DoneEvent):
                    if self._reused_request_id == event.request_id:
                        event = event.model_copy(update={"request_id": self._request_id})
                    if self.required and event.request_id != self._request_id:
                        raise DiagnosticPersistenceError()
                    done = event
                    self._request_id = event.request_id
                    continue
                yield event
        finally:
            try:
                close = getattr(events, "aclose", None)
                if close is not None:
                    with observation_scope(self, self._request_id, self._release_id):
                        await close()
            finally:
                self._write(done)
        if done is not None:
            yield done

    def _write(self, done: DoneEvent | None) -> None:
        if self._request_id is None:
            return
        try:
            record = self._record or QueryLogRecord(
                request_id=self._request_id,
                ts=self._ts,
                session_id=self._request.session_id,
                kb_id=self._request.kb_id,
                workspace_trace_id=str(self._request.routing_trace_id)
                if self._request.routing_trace_id
                else None,
                release_id=self._release_id,
                latency_ms=done.latency_ms
                if done
                else int((time.monotonic() - self._started) * 1000),
                answer_preview=answer_view_text(self._view) if self._view else self._preview,
                **self._values,
            )
            payload = record.model_dump()
            # Goal payloads intentionally exclude backend metrics. Observe the
            # actual retrieval result before that projection, without changing
            # Evidence/Delivery/SSE or counting raw-recall spans twice.
            with self._metrics_lock:
                results = {span.span_id: span for span in self._retrieval_results}.values()
                results = tuple(results)
            if results:
                for field in RETRIEVAL_RESULT_COUNTS:
                    payload[field] = sum(int(span.attributes.get(field, 0)) for span in results)
                query_types = {
                    str(span.attributes.get("query_type", "unknown")) for span in results
                }
                payload["semantic_query_type"] = (
                    next(iter(query_types)) if len(query_types) == 1 else "mixed"
                )
                modes = {str(span.attributes.get("context_selection_mode", "")) for span in results}
                payload["context_selection_mode"] = (
                    next(iter(modes)) if len(modes) == 1 else "mixed"
                )
                payload.update(execution_invoked=True, retrieval_invoked=True)
            if done is not None:
                payload["latency_ms"] = max(record.latency_ms, done.latency_ms)
            actor = self._principal
            payload.update(
                actor_id=actor.user_id if actor else None,
                actor_username=actor.username if actor else None,
                actor_display_name=actor.display_name if actor else None,
                actor_department=(
                    actor.primary_department.display_name
                    if actor and actor.primary_department
                    else actor.department
                    if actor
                    else None
                ),
                session_id=self._request.session_id,
            )
            if self._view is not None:
                payload["answer_preview"] = (
                    answer_view_text(self._view) or payload["answer_preview"]
                )
                if self._view.get("status") in {"refused", "failed"}:
                    payload["refused"] = True
                    payload["disposition"] = "reject"
                payload["reason_codes"] = list(
                    dict.fromkeys(payload["reason_codes"] + self._view.get("reason_codes", []))
                )
            error = self._error or ("STREAM_INTERRUPTED" if done is None else None)
            if error:
                payload.update(refused=True, disposition="reject")
                payload["reason_codes"] = list(dict.fromkeys(payload["reason_codes"] + [error]))
            if self._office_run_id:
                payload["reason_codes"] = list(
                    dict.fromkeys(payload["reason_codes"] + ["OFFICE_TASK_ACCEPTED"])
                )
            # Revalidate after enrichment so preview sanitization always applies.
            final_record = QueryLogRecord.model_validate(payload)
            # This proves server transport completion, not evidence verification or browser receipt.
            terminal = stage_result("delivery", "failed" if error else "ready", authority="legacy")
            terminal = terminal.model_copy(
                update={
                    "reason_codes": (
                        "TRANSPORT_INTERRUPTED"
                        if done is None
                        else "TRANSPORT_ERROR"
                        if error
                        else "SERVER_OUTPUT_COMPLETED",
                    )
                }
            )
            if self._office_run_id and not error:
                terminal = terminal.model_copy(
                    update={
                        "status": "limited",
                        "reason_codes": ("OFFICE_TASK_ACCEPTED",),
                    }
                )
            if self._view and self._view.get("view_model_id") and self._view.get("content_hash"):
                terminal = terminal.model_copy(
                    update={
                        "artifact_refs": (
                            SafeArtifactRefV1(
                                artifact_type="answer_view",
                                artifact_id=self._view["view_model_id"],
                                artifact_hash=self._view["content_hash"],
                            ),
                        )
                    }
                )
            now = utc_now_iso()
            self.record_span(
                SpanRecord(
                    trace_id=self._request_id,
                    name="chat.delivery_transport",
                    start_ts=now,
                    end_ts=now,
                    status="error" if error else "ok",
                    release_id=self._release_id,
                    attributes={
                        "operation_stage": terminal.model_dump_json(),
                        **({"office_run_id": self._office_run_id} if self._office_run_id else {}),
                    },
                )
            )
            self.check_persistence()
            self._sink.record_query(final_record)
        except Exception:
            logger.warning("query diagnostic write failed", extra={"request_id": self._request_id})
            if self.required:
                self._persistence_failed = True
                raise DiagnosticPersistenceError() from None
