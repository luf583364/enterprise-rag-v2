"""Request-local model accounting and deadline checks; never retain model content."""

from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
import time
from typing import Callable
from uuid import uuid4

from app.domain.observability.sink import observe_stage


@dataclass
class _RequestScope:
    record: Callable[[dict], None]
    check_live: Callable[[], None]
    deadline: float | None
    closed: bool = False


_request: ContextVar[_RequestScope | None] = ContextVar("model_request_observation", default=None)
_role: ContextVar[str] = ContextVar("model_call_role", default="downstream")
_step: ContextVar[str | None] = ContextVar("model_step_id", default=None)
_business_stage: ContextVar[str | None] = ContextVar("model_business_stage_id", default=None)


def start_model_request_scope(*, record, check_live, deadline: float) -> Token:
    return _request.set(_RequestScope(record, check_live, deadline))


def end_model_request_scope(token: Token) -> None:
    scope = _request.get()
    if scope is not None:
        scope.closed = True  # Worker contexts share this latch after cancellation.
    _request.reset(token)


def remaining_model_request_seconds() -> float | None:
    scope = _request.get()
    if scope is None:
        return None
    if scope.closed:
        raise RuntimeError("MODEL_REQUEST_SCOPE_CLOSED")
    scope.check_live()
    if scope.deadline is None:
        return None
    remaining = scope.deadline - time.time()
    if remaining <= 0:
        raise TimeoutError("MODEL_REQUEST_DEADLINE_EXCEEDED")
    return remaining


@contextmanager
def model_call_role(role: str, *, step_id: str | None = None, stage_id: str | None = None):
    if role not in {"main_loop", "downstream"}:
        raise ValueError("unknown model call role")
    token = _role.set(role)
    step_token = _step.set(step_id)
    stage_token = _business_stage.set(stage_id)
    try:
        yield
    finally:
        _business_stage.reset(stage_token)
        _step.reset(step_token)
        _role.reset(token)


@contextmanager
def model_call_measurement(
    *, purpose: str, operation: str, model: str, streaming: bool, usage: dict
):
    """One actual provider attempt; streaming frames update one final measurement."""
    remaining_model_request_seconds()
    scope = _request.get()
    started = time.perf_counter()
    values = {
        "call_id": uuid4().hex,
        "purpose": purpose,
        "operation": operation,
        "model": model,
        "role": _role.get(),
        "streaming": streaming,
        "started_at": time.time(),
        "status": "completed",
    }
    if _step.get() is not None:
        values["step_id"] = _step.get()
    if _business_stage.get() is not None:
        values["business_stage_id"] = _business_stage.get()
    if scope is not None:
        scope.record({**values, "status": "running", "usage_available": False})
    with observe_stage(
        "model.provider_call",
        purpose=purpose,
        operation=operation,
        model=model,
        role=_role.get(),
        streaming=streaming,
    ) as attributes:
        try:
            yield
            remaining_model_request_seconds()  # A late response cannot be accepted.
        except BaseException as exc:
            values["status"] = (
                "cancelled"
                if isinstance(exc, GeneratorExit) or type(exc).__name__ == "CancelledError"
                else "failed"
            )
            values["error_type"] = type(exc).__name__
            raise
        finally:
            values["elapsed_ms"] = max(0, int((time.perf_counter() - started) * 1000))
            for key in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
                value = usage.get(key)
                if type(value) is int and value >= 0:
                    values[key] = value
            if "prompt_tokens" in values and "completion_tokens" in values:
                values["total_tokens"] = values["prompt_tokens"] + values["completion_tokens"]
            reason = usage.get("finish_reason")
            if reason in {
                "stop",
                "length",
                "tool_calls",
                "function_call",
                "content_filter",
                "unknown",
            }:
                values["finish_reason"] = reason
            values["usage_available"] = "total_tokens" in values
            attributes.update(
                {key: value for key, value in values.items() if isinstance(value, (str, int, bool))}
            )
            if scope is not None:
                scope.record(values)
