"""Observability sink protocol.

The default sink is deliberately inert. P4-A turns on the JSONL implementation
only when `FF_V2_OBSERVABILITY=true`.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
import time
import inspect
from functools import wraps

from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.domain.observability.span import SpanRecord


@runtime_checkable
class ObservabilitySink(Protocol):
    def record_query(self, record: QueryLogRecord) -> None: ...

    def record_audit(self, record: AuditRecord) -> None: ...

    def record_span(self, record: SpanRecord) -> None: ...


class NullSink:
    def record_query(self, record: QueryLogRecord) -> None:
        return None

    def record_audit(self, record: AuditRecord) -> None:
        return None

    def record_span(self, record: SpanRecord) -> None:
        return None


class DiagnosticPersistenceError(RuntimeError):
    code = "diagnostic_persistence_unavailable"

    def __init__(self) -> None:
        super().__init__(self.code)


# The observer is request-local, like the existing model/progress scopes. It
# travels with AnyIO/copy_context workers and is removed before yielding SSE.
_observation: ContextVar[tuple[ObservabilitySink, str, str | None] | None] = ContextVar(
    "request_observation", default=None
)


@contextmanager
def observation_scope(sink: ObservabilitySink, trace_id: str | None, release_id: str | None):
    token = _observation.set((sink, trace_id, release_id) if trace_id else None)
    try:
        yield
    finally:
        _observation.reset(token)


def require_recording_available() -> None:
    """Recheck the request's failure latch before starting another external action."""
    binding = _observation.get()
    if binding is not None:
        check = getattr(binding[0], "check_persistence", None)
        if check is not None:
            check()


@contextmanager
def observe_stage(name: str, **attributes: str | int | bool):
    """Time actual work; callers supply aggregate metadata only, never text.

    Also usable as a decorator on synchronous stage functions. Nested spans
    overlap and must not be summed as request wall time.
    """
    binding = _observation.get()
    if binding is None:
        yield attributes
        return
    started_at, started = datetime.now(UTC), time.monotonic()
    sink, trace_id, release_id = binding
    pending = SpanRecord(
        trace_id=trace_id,
        release_id=release_id,
        name="operation.started",
        start_ts=started_at.isoformat(),
        end_ts=started_at.isoformat(),
        attributes={**attributes, "operation_pending": True, "stage_name": name},
    )
    if getattr(sink, "required", False):
        sink.record_span(pending)
    status = "ok"
    try:
        yield attributes
    except BaseException as exc:
        status = "error"
        # Keep a boundary's classification of this exception, not a prior success reason.
        if attributes.get("error_type") != type(exc).__name__ or not attributes.get("reason_code"):
            attributes["reason_code"] = (
                "STEP_CANCELLED"
                if isinstance(exc, GeneratorExit) or type(exc).__name__ == "CancelledError"
                else "STEP_TIMEOUT"
                if isinstance(exc, TimeoutError)
                else "STEP_FAILED"
            )
        raise
    finally:
        sink, trace_id, release_id = binding
        try:
            sink.record_span(
                SpanRecord(
                    span_id=pending.span_id,
                    trace_id=trace_id,
                    release_id=release_id,
                    name=name,
                    start_ts=started_at.isoformat(),
                    end_ts=datetime.now(UTC).isoformat(),
                    duration_ms=max(0, int((time.monotonic() - started) * 1000)),
                    status=status,
                    attributes=attributes,
                )
            )
        except DiagnosticPersistenceError:
            raise
        except Exception:
            # Optional observation cannot affect authorization or the result.
            pass


def record_operation_stage(stage, *, started_at: datetime, duration_ms: int) -> None:
    """Publish an already measured, typed boundary result in the current request."""
    binding = _observation.get()
    if binding is None:
        return
    sink, trace_id, release_id = binding
    try:
        from app.domain.observability.operation_snapshot import OperationStageV1

        stage = OperationStageV1.model_validate(stage.model_dump(mode="json"))
        ended = datetime.now(UTC)
        sink.record_span(
            SpanRecord(
                trace_id=trace_id,
                release_id=release_id,
                name=f"operation.{stage.layer}",
                start_ts=started_at.isoformat(),
                end_ts=ended.isoformat(),
                duration_ms=duration_ms,
                attributes={"operation_stage": stage.model_dump_json()},
            )
        )
    except DiagnosticPersistenceError:
        raise
    except Exception:
        if getattr(sink, "required", False):
            sink.record_span(
                SpanRecord(
                    trace_id=trace_id,
                    release_id=release_id,
                    name="operation.projection_rejected",
                    start_ts=started_at.isoformat(),
                    end_ts=datetime.now(UTC).isoformat(),
                    status="error",
                    attributes={"projection_rejected": True},
                )
            )


def observe_result(name, project):
    """Observe the typed return value, including refusals that do not raise.

    Projectors return OperationStageV1, never the business result payload.
    Optional observation preserves the result; required recording rejects a failed projection.
    """

    def decorate(function):
        def retain(attributes, result):
            from app.domain.observability.operation_snapshot import OperationStageV1
            from app.domain.observability.operation_result_projection import with_result_reference

            try:
                stage = with_result_reference(project(result), result)
                stage = OperationStageV1.model_validate(stage.model_dump(mode="json"))
                attributes["operation_stage"] = stage.model_dump_json()
            except Exception:
                attributes["projection_rejected"] = True

        if inspect.iscoroutinefunction(function):

            @wraps(function)
            async def asynchronous(*args, **kwargs):
                with observe_stage(name) as attributes:
                    result = await function(*args, **kwargs)
                    retain(attributes, result)
                    return result

            return asynchronous

        @wraps(function)
        def synchronous(*args, **kwargs):
            with observe_stage(name) as attributes:
                result = function(*args, **kwargs)
                retain(attributes, result)
                return result

        return synchronous

    return decorate


class AuditPersistenceError(RuntimeError):
    """Mandatory audit could not be retained; no business result may be released."""

    code = "audit_persistence_unavailable"

    def __init__(self) -> None:
        super().__init__(self.code)


def require_audit_sink(sink: ObservabilitySink) -> None:
    """Optional telemetry's no-op sink cannot acknowledge mandatory audit."""
    if getattr(sink.record_audit, "__func__", None) is NullSink.record_audit:
        raise AuditPersistenceError()
