"""Port for conversation history sources.

The current HTTP request history is deliberately an adapter, rather than a
second persistence source. A server-side session store can implement this port
later without changing context selection.
"""

from __future__ import annotations

from typing import Protocol

from app.schemas.chat import ChatTurn


class SessionMessageStore(Protocol):
    def read(self, *, session_id: str | None) -> list[ChatTurn]: ...


class RequestHistorySessionStore:
    """Compatibility adapter for the existing ``ChatRequest.history`` contract."""

    def __init__(self, history: list[ChatTurn]) -> None:
        self._history = list(history)

    def read(self, *, session_id: str | None) -> list[ChatTurn]:
        del session_id
        return list(self._history)
