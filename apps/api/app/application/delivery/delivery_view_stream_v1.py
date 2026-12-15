"""Request-local D5 AnswerView publication boundary.

A future LangGraph node can call ``accept`` and reuse ``wrap_stream`` without
importing chat internals or creating a second orchestration chain.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Literal

from pydantic import BaseModel

from app.schemas.events import (
    AnswerViewEvent,
    AnswerViewModel,
    DoneEvent,
    ErrorEvent,
    WarningEvent,
    VerifiedSectionEvent,
)
from app.application.delivery.delivery_incremental_stream_v1 import delivery_chunks


class DeliveryViewConflict(RuntimeError):
    """Compatibility marker for callers that still import the old exception."""


class DeliveryViewCollectorV1:
    def __init__(
        self,
        expected_request_id: str,
        *,
        incremental: bool = False,
        stream_version: Literal["delivery-stream.v1", "delivery-stream.v2"] = "delivery-stream.v1",
    ) -> None:
        self._expected_request_id = expected_request_id
        self._view_model: AnswerViewModel | None = None
        self._attempted = False
        self._conflict_reason: str | None = None
        self._incremental = incremental
        self._stream_version = stream_version

    def mark_attempted(self) -> None:
        self._attempted = True

    def accept(self, view_model: AnswerViewModel) -> None:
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
        failed = False
        sections_delivered = False
        async for event in events:
            if done is not None:
                raise RuntimeError("SSE invariant violated: event emitted after done")
            if isinstance(event, DoneEvent):
                done = event
                continue
            if isinstance(event, ErrorEvent):
                failed = True
            if isinstance(event, VerifiedSectionEvent):
                sections_delivered = True
            yield event
        if failed:
            if done is not None:
                yield done
            return
        if self._conflict_reason is not None:
            yield WarningEvent(
                code="delivery_view_conflict",
                message="structured delivery view conflicted; compatible answer retained",
            )
        if done is None:
            return
        if self._view_model is not None and self._conflict_reason is None:
            if self._incremental and not sections_delivered:
                try:
                    chunks = tuple(delivery_chunks(self._view_model, version=self._stream_version))
                except ValueError as exc:
                    code = (
                        "delivery_incremental_budget_exceeded"
                        if str(exc) == "delivery_incremental_budget_exceeded"
                        else "delivery_incremental_unavailable"
                    )
                    yield WarningEvent(
                        code=code, message="本次分项交付不可用，改为已验证的完整交付。"
                    )
                else:
                    for chunk in chunks:
                        yield chunk
            yield AnswerViewEvent(view_model=self._view_model)
        elif self._attempted and self._conflict_reason is None:
            yield WarningEvent(
                code="delivery_view_unavailable",
                message="structured delivery view was unavailable; compatible answer retained",
            )
        yield done
