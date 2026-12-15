"""Application boundary for legacy-unowned and actor-owned conversation state."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from app.application.access.conversation_knowledge_access import (
    ConversationKnowledgeAccess,
    conversation_history_turn,
)

from app.domain.context.session_store import (
    AppendedConversationMessage,
    ConversationTurnState,
    MessageRole,
    OwnedMessageInputRequired,
    SessionPersistenceStore,
    SessionType,
    StartedConversationTurn,
    StoredConversationMessage,
    StoredConversationSession,
)
from app.schemas.chat import ChatTurn


class SessionMessageService:
    def __init__(
        self,
        store: SessionPersistenceStore,
        *,
        owned_mode: bool,
        actor_id: str | None,
        knowledge_access: ConversationKnowledgeAccess | None = None,
    ) -> None:
        if owned_mode and not actor_id:
            raise ValueError("owned session mode requires an authenticated actor")
        self._store = store
        self._owned_mode = owned_mode
        self._actor_id = actor_id if owned_mode else None
        self._knowledge_access = knowledge_access

    def list_sessions(
        self, session_type: SessionType | None = None
    ) -> list[StoredConversationSession]:
        return self._store.list_sessions(actor_id=self._actor_id, session_type=session_type)

    def create_session(
        self,
        *,
        session_type: SessionType,
        title: str,
        session_id: str | None = None,
    ) -> StoredConversationSession:
        return self._store.create_session(
            actor_id=self._actor_id,
            session_type=session_type,
            title=title,
            session_id=session_id,
        )

    def first_title_inputs(self, session_ids: list[str]) -> dict[str, tuple[str, str | None]]:
        if not self._actor_id or not session_ids:
            return {}
        return self._store.first_title_inputs(actor_id=self._actor_id, session_ids=session_ids)

    def rename_session(
        self, session_id: str, title: str, *, expected_title: str | None = None
    ) -> StoredConversationSession:
        return self._store.rename_session(
            session_id=session_id,
            actor_id=self._actor_id,
            title=title,
            **({"expected_title": expected_title} if expected_title is not None else {}),
        )

    def delete_session(self, session_id: str) -> None:
        self._store.delete_session(session_id=session_id, actor_id=self._actor_id)

    def list_messages(
        self, session_id: str, *, limit: int = 200
    ) -> list[StoredConversationMessage]:
        return self._store.list_messages(
            session_id=session_id,
            actor_id=self._actor_id,
            limit=limit,
        )

    def current_revision(self, session_id: str) -> int:
        if self._actor_id is None:
            return 0
        return self._store.current_revision(session_id=session_id, actor_id=self._actor_id)

    def find_attachment_analysis(
        self, session_id: str, reuse_key: str, *, correlation_id: str | None = None
    ):
        return self._store.find_attachment_analysis(
            session_id=session_id,
            actor_id=self._require_owned_actor(),
            reuse_key=reuse_key,
            correlation_id=correlation_id,
        )

    def turn_state(self, session_id: str) -> ConversationTurnState:
        actor_id = self._require_owned_actor()
        return self._store.turn_state(session_id=session_id, actor_id=actor_id)

    def context_history(self, session_id: str, *, limit: int = 40) -> list[ChatTurn]:
        actor_id = self._require_owned_actor()
        if self._knowledge_access is not None:
            messages = self._store.context_history_messages(
                session_id=session_id,
                actor_id=actor_id,
                limit=limit,
            )
            return [
                conversation_history_turn(item)
                for item in self._knowledge_access.for_context(messages)
            ]
        return self._store.context_history(
            session_id=session_id,
            actor_id=actor_id,
            limit=limit,
        )

    def begin_turn(
        self,
        session_id: str,
        *,
        correlation_id: str,
        role: MessageRole,
        content: str,
        expected_revision: int,
        lease_seconds: int,
        history_limit: int = 40,
        structured_result: dict[str, Any] | None = None,
    ) -> StartedConversationTurn:
        if role != "user":
            raise ValueError("a server memory turn must begin with a user message")
        actor_id = self._require_owned_actor()
        started = self._store.begin_turn(
            session_id=session_id,
            actor_id=actor_id,
            correlation_id=correlation_id,
            content=content,
            expected_revision=expected_revision,
            lease_seconds=lease_seconds,
            history_limit=history_limit,
            structured_result=structured_result,
        )
        if self._knowledge_access is None:
            return started
        messages = self._knowledge_access.for_context(started.history_messages)
        return replace(
            started,
            context_history=[conversation_history_turn(item) for item in messages],
            history_messages=messages,
            inaccessible_knowledge_messages=len(started.history_messages) - len(messages),
        )

    def _renew_agent_turn_lease(self, session_id: str, *, correlation_id: str) -> bool:
        return self._store.renew_turn_lease(
            session_id=session_id,
            actor_id=self._require_owned_actor(),
            correlation_id=correlation_id,
        )

    def complete_turn(
        self,
        session_id: str,
        *,
        correlation_id: str,
        content: str,
        citations: list[dict[str, Any]] | None,
        request_id: str | None,
        expected_revision: int,
        structured_result: dict[str, Any] | None = None,
    ) -> AppendedConversationMessage:
        actor_id = self._require_owned_actor()
        return self._store.complete_turn(
            session_id=session_id,
            actor_id=actor_id,
            correlation_id=correlation_id,
            content=content,
            citations=citations,
            request_id=request_id,
            expected_revision=expected_revision,
            structured_result=structured_result,
        )

    def fail_turn(
        self,
        session_id: str,
        *,
        correlation_id: str,
        error_code: str,
        execution_progress: dict | None = None,
    ) -> bool:
        actor_id = self._require_owned_actor()
        return self._store.fail_turn(
            session_id=session_id,
            actor_id=actor_id,
            correlation_id=correlation_id,
            error_code=error_code,
            execution_progress=execution_progress,
        )

    def append_message(
        self,
        session_id: str,
        *,
        role: MessageRole,
        content: str,
        citations: list[dict[str, Any]] | None = None,
        structured_result: dict[str, Any] | None = None,
        request_id: str | None = None,
        idempotency_key: str | None = None,
        expected_revision: int | None = None,
    ) -> AppendedConversationMessage:
        if self._actor_id is None:
            return self._store.append_legacy(
                session_id=session_id,
                role=role,
                content=content,
                citations=citations,
                structured_result=structured_result,
                request_id=request_id,
            )
        normalized_key = str(idempotency_key or "").strip()
        if not normalized_key and expected_revision is None:
            return self._store.append_owned_compat(
                session_id=session_id,
                actor_id=self._actor_id,
                role=role,
                content=content,
                citations=citations,
                structured_result=structured_result,
                request_id=request_id,
            )
        if not normalized_key or expected_revision is None:
            raise OwnedMessageInputRequired(
                "strict owned writes require both idempotency_key and expected_revision"
            )
        return self._store.append(
            session_id=session_id,
            actor_id=self._actor_id,
            role=role,
            content=content,
            citations=citations,
            structured_result=structured_result,
            request_id=request_id,
            idempotency_key=normalized_key,
            expected_revision=expected_revision,
        )

    def _require_owned_actor(self) -> str:
        if self._actor_id is None:
            raise ValueError("server memory turns require owned session mode")
        return self._actor_id
