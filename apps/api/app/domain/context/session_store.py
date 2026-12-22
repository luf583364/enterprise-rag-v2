"""Ports and immutable records for conversation session persistence.

Query Routing reads one actor/session-bound history snapshot through the
application service. Downstream modules receive a ContextPacket and must not
read this store directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.schemas.chat import ChatTurn

SessionType = Literal["dialogue", "qa"]
MessageRole = Literal["user", "assistant"]


@dataclass(frozen=True, slots=True)
class StoredConversationSession:
    session_id: str
    session_type: SessionType
    title: str
    owner_actor_id: str | None
    message_revision: int
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class StoredConversationMessage:
    message_id: str
    session_id: str
    role: MessageRole
    content: str
    citations: list[dict[str, Any]] | None
    structured_result: dict[str, Any] | None
    request_id: str | None
    ordinal: int | None
    actor_id: str | None
    idempotency_key: str | None
    delivery_status: str | None
    error_code: str | None
    created_at: str
    unbound_assistant_recall: bool = False


@dataclass(frozen=True, slots=True)
class AppendedConversationMessage:
    message: StoredConversationMessage
    session_revision: int
    idempotent_replay: bool = False


@dataclass(frozen=True, slots=True)
class StartedConversationTurn:
    user_message: StoredConversationMessage
    context_history: list[ChatTurn]
    session_revision: int
    idempotent_retry: bool = False
    history_messages: tuple[StoredConversationMessage, ...] = ()
    inaccessible_knowledge_messages: int = 0


@dataclass(frozen=True, slots=True)
class ConversationTurnState:
    session_revision: int
    active: bool
    active_started_at: str | None


class SessionNotFound(LookupError):
    """The session is absent from the caller's actor/legacy namespace."""


class SessionIdUnavailable(ValueError):
    """A requested session ID cannot be created without leaking its owner."""


class SessionRevisionConflict(RuntimeError):
    def __init__(self, *, expected_revision: int, current_revision: int) -> None:
        self.expected_revision = expected_revision
        self.current_revision = current_revision
        super().__init__(
            f"session revision conflict: expected {expected_revision}, current {current_revision}"
        )


class IdempotencyConflict(RuntimeError):
    """An idempotency key was already used with a different payload."""


class OwnedMessageInputRequired(ValueError):
    """Strict owned writes cannot provide only one concurrency field."""


class SessionTurnInProgress(RuntimeError):
    """A durable turn lease prevents a second writer for this session."""


class SessionTurnStateConflict(RuntimeError):
    """The caller no longer owns the active server-side turn."""


class SessionMessageStore(Protocol):
    def read(self, *, session_id: str | None) -> list[ChatTurn]: ...

    def read_owned(self, *, session_id: str, actor_id: str) -> list[ChatTurn]: ...

    def current_revision(self, *, session_id: str, actor_id: str) -> int: ...

    def append(
        self,
        *,
        session_id: str,
        actor_id: str,
        role: MessageRole,
        content: str,
        citations: list[dict[str, Any]] | None,
        request_id: str | None,
        idempotency_key: str,
        expected_revision: int,
        structured_result: dict[str, Any] | None = None,
    ) -> AppendedConversationMessage: ...

    def append_owned_compat(
        self,
        *,
        session_id: str,
        actor_id: str,
        role: MessageRole,
        content: str,
        citations: list[dict[str, Any]] | None,
        request_id: str | None,
        structured_result: dict[str, Any] | None = None,
    ) -> AppendedConversationMessage: ...


class SessionPersistenceStore(SessionMessageStore, Protocol):
    def find_attachment_analysis(
        self,
        *,
        session_id: str,
        actor_id: str,
        reuse_key: str,
        correlation_id: str | None = None,
    ) -> StoredConversationMessage | None: ...

    def list_sessions(
        self, *, actor_id: str | None, session_type: SessionType | None = None
    ) -> list[StoredConversationSession]: ...

    def first_title_inputs(
        self, *, actor_id: str, session_ids: list[str]
    ) -> dict[str, tuple[str, str | None]]: ...

    def create_session(
        self,
        *,
        actor_id: str | None,
        session_type: SessionType,
        title: str,
        session_id: str | None,
    ) -> StoredConversationSession: ...

    def rename_session(
        self,
        *,
        session_id: str,
        actor_id: str | None,
        title: str,
        expected_title: str | None = None,
    ) -> StoredConversationSession: ...

    def delete_session(self, *, session_id: str, actor_id: str | None) -> None: ...

    def list_messages(
        self, *, session_id: str, actor_id: str | None, limit: int
    ) -> list[StoredConversationMessage]: ...

    def append_legacy(
        self,
        *,
        session_id: str,
        role: MessageRole,
        content: str,
        citations: list[dict[str, Any]] | None,
        request_id: str | None,
        structured_result: dict[str, Any] | None = None,
    ) -> AppendedConversationMessage: ...

    def turn_state(self, *, session_id: str, actor_id: str) -> ConversationTurnState: ...

    def context_history(
        self,
        *,
        session_id: str,
        actor_id: str,
        limit: int,
    ) -> list[ChatTurn]: ...

    def context_history_messages(
        self,
        *,
        session_id: str,
        actor_id: str,
        limit: int,
    ) -> tuple[StoredConversationMessage, ...]: ...

    def begin_turn(
        self,
        *,
        session_id: str,
        actor_id: str,
        correlation_id: str,
        content: str,
        expected_revision: int,
        lease_seconds: int,
        history_limit: int,
        structured_result: dict[str, Any] | None = None,
    ) -> StartedConversationTurn: ...

    def renew_turn_lease(self, *, session_id: str, actor_id: str, correlation_id: str) -> bool: ...

    def complete_turn(
        self,
        *,
        session_id: str,
        actor_id: str,
        correlation_id: str,
        content: str,
        citations: list[dict[str, Any]] | None,
        request_id: str | None,
        expected_revision: int,
        structured_result: dict[str, Any] | None = None,
    ) -> AppendedConversationMessage: ...

    def fail_turn(
        self,
        *,
        session_id: str,
        actor_id: str,
        correlation_id: str,
        error_code: str,
        execution_progress: dict[str, Any] | None = None,
    ) -> bool: ...


class RequestHistorySessionStore:
    """Compatibility adapter for the existing ``ChatRequest.history`` contract."""

    def __init__(self, history: list[ChatTurn]) -> None:
        self._history = list(history)

    def read(self, *, session_id: str | None) -> list[ChatTurn]:
        del session_id
        return list(self._history)
