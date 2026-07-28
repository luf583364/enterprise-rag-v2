"""Request-local D5 AnswerView publication boundary.

A future LangGraph node can call ``accept`` and reuse ``wrap_stream`` without
importing chat internals or creating a second orchestration chain.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from pydantic import BaseModel

from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.schemas.events import AnswerViewEvent, DoneEvent, WarningEvent


class DeliveryViewConflict(RuntimeError):
    """Compatibility marker for callers that still import the old exception."""


class DeliveryViewCollectorV1:
    def __init__(self, expected_request_id: str) -> None:
        self._expected_request_id = expected_request_id
        self._view_model: AnswerViewModelV1 | None = None
        self._attempted = False
        self._conflict_reason: str | None = None

    def mark_attempted(self) -> None:
        self._attempted = True

    def accept(self, view_model: AnswerViewModelV1) -> None:
        self._attempted = True
        if view_model.request_id != self._expected_request_id:
            self._conflict_reason = "answer view request_id does not match the stream"
            return
        if self._view_model is None:
            self._view_model = view_model
            return
        if self._view_model.content_hash != view_model.content_hash:
            self._conflict_reason = "conflicting answer view models for one request"
            return

    async def wrap_stream(
        self,
        events: AsyncIterator[BaseModel],
    ) -> AsyncIterator[BaseModel]:
        done: DoneEvent | None = None
        async for event in events:
            if isinstance(event, DoneEvent):
                if done is not None:
                    raise RuntimeError("SSE invariant violated: done emitted more than once")
                done = event
                continue
            yield event
        if self._conflict_reason is not None:
            yield WarningEvent(
                code="delivery_view_conflict",
                message="structured delivery view conflicted; compatible answer retained",
            )
        if done is None:
            return
        if self._view_model is not None and self._conflict_reason is None:
            yield AnswerViewEvent(view_model=self._view_model)
        elif self._attempted and self._conflict_reason is None:
            yield WarningEvent(
                code="delivery_view_unavailable",
                message="structured delivery view was unavailable; compatible answer retained",
            )
        yield done
