"""SQLite implementation of the owned/unowned conversation persistence ports."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.domain.context.session_store import (
    AppendedConversationMessage,
    ConversationTurnState,
    IdempotencyConflict,
    MessageRole,
    SessionIdUnavailable,
    SessionNotFound,
    SessionPersistenceStore,
    SessionRevisionConflict,
    SessionTurnInProgress,
    SessionTurnStateConflict,
    SessionType,
    StartedConversationTurn,
    StoredConversationMessage,
    StoredConversationSession,
)
from app.domain.context.conversation_outcome import (
    HISTORY_RECALL_VALIDATED_KEY,
    assistant_delivery_failure_reason,
    assistant_is_history_eligible,
)
from app.domain.context.history_executor import is_assistant_history_quote
from app.domain.context.query_plan import history_recall_plan
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import ChatAttachmentCatalogRow, MessageRow, SessionRow
from app.schemas.chat import ChatTurn


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class SqliteSessionMessageStore(SessionPersistenceStore):
    """One store with disjoint namespaces: actor-owned or legacy-unowned."""

    def __init__(self, sessions: SessionFactory, *, turn_lease_seconds: int = 300) -> None:
        self._sessions = sessions
        self._turn_lease_seconds = turn_lease_seconds

    def list_sessions(
        self, *, actor_id: str | None, session_type: SessionType | None = None
    ) -> list[StoredConversationSession]:
        with self._sessions() as session:
            stmt = select(SessionRow).where(_owner_predicate(actor_id))
            if session_type is not None:
                stmt = stmt.where(SessionRow.session_type == session_type)
            rows = session.scalars(stmt.order_by(SessionRow.updated_at.desc())).all()
            return [_session_record(row) for row in rows]

    def first_title_inputs(
        self, *, actor_id: str, session_ids: list[str]
    ) -> dict[str, tuple[str, str | None]]:
        first_id = (
            select(MessageRow.message_id)
            .where(
                MessageRow.session_id == SessionRow.session_id,
                MessageRow.actor_id == actor_id,
                MessageRow.role == "user",
            )
            .order_by(
                MessageRow.ordinal.is_(None),
                MessageRow.ordinal,
                MessageRow.created_at,
                MessageRow.message_id,
            )
            .limit(1)
            .correlate(SessionRow)
            .scalar_subquery()
        )
        with self._sessions() as session:
            rows = session.execute(
                select(
                    SessionRow.session_id,
                    func.substr(MessageRow.content, 1, 2000),
                    MessageRow.structured_result_json,
                )
                .select_from(SessionRow)
                .join(MessageRow, MessageRow.message_id == first_id)
                .where(
                    SessionRow.session_id.in_(session_ids),
                    SessionRow.owner_actor_id == actor_id,
                    SessionRow.session_type == "dialogue",
                    SessionRow.title == "",
                )
            ).all()
            inputs = {}
            refs = {}
            for sid, question, structured in rows:
                inputs[sid] = (question, None)
                for block in (structured or {}).get("blocks", []):
                    if block.get("kind") == "attachments":
                        ids = (block.get("payload") or {}).get("attachment_refs", [])
                        if len(ids) == 1 and isinstance(ids[0], str):
                            refs[(sid, ids[0])] = question
            if refs:
                catalog = ChatAttachmentCatalogRow
                for sid, ref, name in session.execute(
                    select(
                        catalog.source_session_id, catalog.attachment_ref, catalog.file_name
                    ).where(
                        catalog.actor_id == actor_id,
                        catalog.state == "ready",
                        catalog.attachment_ref.in_([ref for _, ref in refs]),
                    )
                ):
                    if (sid, ref) in refs:
                        inputs[sid] = (refs[(sid, ref)], name)
            return inputs

    def create_session(
        self,
        *,
        actor_id: str | None,
        session_type: SessionType,
        title: str,
        session_id: str | None,
    ) -> StoredConversationSession:
        with self._sessions() as session:
            now = _now_iso()
            row = SessionRow(
                session_id=session_id or uuid.uuid4().hex,
                session_type=session_type,
                title=title,
                owner_actor_id=actor_id,
                message_revision=0,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise SessionIdUnavailable("session id unavailable") from exc
            return _session_record(row)

    def rename_session(
        self,
        *,
        session_id: str,
        actor_id: str | None,
        title: str,
        expected_title: str | None = None,
    ) -> StoredConversationSession:
        with self._sessions() as session:
            if expected_title is not None:
                # A manual rename from any tab takes precedence over a late model result.
                session.execute(
                    update(SessionRow)
                    .where(
                        SessionRow.session_id == session_id,
                        _owner_predicate(actor_id),
                        SessionRow.title == expected_title,
                    )
                    .values(title=title)
                )
                session.commit()
                row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
                return _session_record(row)
            row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            row.title = title
            row.updated_at = _now_iso()
            session.commit()
            return _session_record(row)

    def delete_session(self, *, session_id: str, actor_id: str | None) -> None:
        with self._sessions() as session:
            from sqlalchemy import text
            from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (
                revoke_session_in_transaction,
            )

            session.execute(text("BEGIN IMMEDIATE"))
            row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            if actor_id is not None:
                revoke_session_in_transaction(session, actor_id, session_id)
            session.execute(delete(MessageRow).where(MessageRow.session_id == session_id))
            session.delete(row)
            session.commit()

    def list_messages(
        self, *, session_id: str, actor_id: str | None, limit: int
    ) -> list[StoredConversationMessage]:
        with self._sessions() as session:
            session_row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            rows = session.scalars(
                select(MessageRow)
                .where(MessageRow.session_id == session_id)
                .order_by(
                    MessageRow.ordinal.is_(None),
                    MessageRow.ordinal,
                    MessageRow.created_at,
                    MessageRow.message_id,
                )
                .limit(limit)
            ).all()
            expired = session_row.active_correlation_id is not None and _lease_expired(
                session_row.active_started_at,
                now=_now_iso(),
                lease_seconds=self._turn_lease_seconds,
            )
            messages = _history_records(session, rows)
            # Reads project expiry; only the existing turn writer changes persisted state.
            return [
                replace(item, delivery_status="failed", error_code="turn_lease_expired")
                if expired
                and item.delivery_status == "pending"
                and item.idempotency_key == f"turn:{session_row.active_correlation_id}:user"
                else item
                for item in messages
            ]

    def find_attachment_analysis(
        self, *, session_id: str, actor_id: str, reuse_key: str, correlation_id: str | None = None
    ):
        with self._sessions() as session:
            _scoped_session(session, session_id=session_id, actor_id=actor_id)
            query = select(MessageRow).where(
                MessageRow.session_id == session_id,
                MessageRow.actor_id == actor_id,
                MessageRow.role == "assistant",
                MessageRow.delivery_status == "complete",
                MessageRow.error_code.is_(None),
                MessageRow.structured_result_json["attachment_analysis_reuse_key"].as_string()
                == reuse_key,
            )
            if correlation_id is not None:
                query = query.where(
                    MessageRow.idempotency_key == f"turn:{correlation_id}:assistant"
                )
            row = session.scalar(query.order_by(MessageRow.ordinal.desc()).limit(1))
            return _message_record(row) if row is not None else None

    def read(self, *, session_id: str | None) -> list[ChatTurn]:
        if session_id is None:
            return []
        return [
            ChatTurn(role=item.role, content=item.content)
            for item in self.list_messages(session_id=session_id, actor_id=None, limit=200)
        ]

    def read_owned(self, *, session_id: str, actor_id: str) -> list[ChatTurn]:
        return [
            ChatTurn(role=item.role, content=item.content)
            for item in self.list_messages(session_id=session_id, actor_id=actor_id, limit=200)
        ]

    def current_revision(self, *, session_id: str, actor_id: str) -> int:
        with self._sessions() as session:
            return _scoped_session(
                session,
                session_id=session_id,
                actor_id=actor_id,
            ).message_revision

    def turn_state(self, *, session_id: str, actor_id: str) -> ConversationTurnState:
        with self._sessions() as session:
            row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            return ConversationTurnState(
                session_revision=row.message_revision,
                active=row.active_correlation_id is not None
                and not _lease_expired(
                    row.active_started_at,
                    now=_now_iso(),
                    lease_seconds=self._turn_lease_seconds,
                ),
                active_started_at=row.active_started_at,
            )

    def context_history(
        self,
        *,
        session_id: str,
        actor_id: str,
        limit: int,
    ) -> list[ChatTurn]:
        return [
            ChatTurn(role=item.role, content=item.content)
            for item in self.context_history_messages(
                session_id=session_id, actor_id=actor_id, limit=limit
            )
        ]

    def context_history_messages(
        self, *, session_id: str, actor_id: str, limit: int
    ) -> tuple[StoredConversationMessage, ...]:
        with self._sessions() as session:
            _scoped_session(session, session_id=session_id, actor_id=actor_id)
            return _context_messages(session, session_id=session_id, limit=limit)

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
    ) -> StartedConversationTurn:
        correlation = _correlation(correlation_id)
        user_key = f"turn:{correlation}:user"
        with self._sessions() as session:
            session_row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            now = _now_iso()
            _release_expired_turn(
                session,
                session_row=session_row,
                now=now,
                lease_seconds=lease_seconds,
            )
            if session_row.active_correlation_id is not None:
                raise SessionTurnInProgress("session already has an active turn")

            existing = _message_by_idempotency_key(
                session,
                session_id=session_id,
                key=user_key,
            )
            history_messages = _context_messages(
                session,
                session_id=session_id,
                limit=history_limit,
                exclude_message_id=existing.message_id if existing is not None else None,
            )
            history = [ChatTurn(role=item.role, content=item.content) for item in history_messages]
            if existing is not None:
                _validate_turn_user(existing, actor_id=actor_id, content=content)
                original_metadata = dict(existing.structured_result_json or {})
                had_progress = original_metadata.pop("execution_progress", None) is not None
                if (
                    had_progress
                    and "version" not in (structured_result or {})
                    and original_metadata.get("version") == "message-structured-result.v1"
                    and original_metadata.get("blocks") == []
                ):
                    original_metadata.pop("version")
                    original_metadata.pop("blocks")
                if original_metadata != (structured_result or {}):
                    raise IdempotencyConflict("turn attachment payload conflict")
                if (
                    existing.delivery_status != "failed"
                    or existing.error_code == "turn_lease_expired"
                    or existing.ordinal != session_row.message_revision
                ):
                    raise SessionTurnStateConflict("conversation turn already closed")
                if session_row.message_revision != expected_revision:
                    raise SessionRevisionConflict(
                        expected_revision=expected_revision,
                        current_revision=session_row.message_revision,
                    )
                claimed = session.execute(
                    update(SessionRow)
                    .where(
                        SessionRow.session_id == session_id,
                        SessionRow.owner_actor_id == actor_id,
                        SessionRow.message_revision == expected_revision,
                        SessionRow.active_correlation_id.is_(None),
                    )
                    .values(
                        active_correlation_id=correlation,
                        active_started_at=now,
                        updated_at=now,
                    )
                )
                if claimed.rowcount != 1:
                    session.rollback()
                    raise SessionTurnInProgress("session turn claim lost")
                existing.delivery_status = "pending"
                existing.error_code = None
                existing.structured_result_json = structured_result
                existing.request_id = None
                session.commit()
                return StartedConversationTurn(
                    user_message=_message_record(existing),
                    context_history=history,
                    session_revision=session_row.message_revision,
                    idempotent_retry=True,
                    history_messages=history_messages,
                )

            if session_row.message_revision != expected_revision:
                raise SessionRevisionConflict(
                    expected_revision=expected_revision,
                    current_revision=session_row.message_revision,
                )
            next_revision = expected_revision + 1
            claimed = session.execute(
                update(SessionRow)
                .where(
                    SessionRow.session_id == session_id,
                    SessionRow.owner_actor_id == actor_id,
                    SessionRow.message_revision == expected_revision,
                    SessionRow.active_correlation_id.is_(None),
                )
                .values(
                    message_revision=next_revision,
                    active_correlation_id=correlation,
                    active_started_at=now,
                    updated_at=now,
                )
            )
            if claimed.rowcount != 1:
                session.rollback()
                raise SessionTurnInProgress("session turn claim lost")
            row = MessageRow(
                message_id=uuid.uuid4().hex,
                session_id=session_id,
                role="user",
                content=content,
                citations_json=None,
                structured_result_json=structured_result,
                request_id=None,
                ordinal=next_revision,
                actor_id=actor_id,
                idempotency_key=user_key,
                delivery_status="pending",
                error_code=None,
                created_at=now,
            )
            session.add(row)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise SessionTurnInProgress("session turn claim lost") from exc
            return StartedConversationTurn(
                user_message=_message_record(row),
                context_history=history,
                session_revision=next_revision,
                history_messages=history_messages,
            )

    def renew_turn_lease(self, *, session_id: str, actor_id: str, correlation_id: str) -> bool:
        correlation = _correlation(correlation_id)
        with self._sessions() as session:
            row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            now = _now_iso()
            if row.active_correlation_id != correlation or _lease_expired(
                row.active_started_at, now=now, lease_seconds=self._turn_lease_seconds
            ):
                return False
            # Expiry and completion may race a heartbeat from another connection.
            renewed = session.execute(
                update(SessionRow)
                .where(
                    SessionRow.session_id == session_id,
                    SessionRow.owner_actor_id == actor_id,
                    SessionRow.message_revision == row.message_revision,
                    SessionRow.active_correlation_id == correlation,
                    SessionRow.active_started_at == row.active_started_at,
                )
                .values(active_started_at=now)
            )
            session.commit()
            return renewed.rowcount == 1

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
    ) -> AppendedConversationMessage:
        correlation = _correlation(correlation_id)
        assistant_key = f"turn:{correlation}:assistant"
        with self._sessions() as session:
            session_row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            existing = _message_by_idempotency_key(
                session,
                session_id=session_id,
                key=assistant_key,
            )
            if existing is not None:
                return _idempotent_result(
                    existing,
                    session_revision=session_row.message_revision,
                    actor_id=actor_id,
                    role="assistant",
                    content=content,
                    citations=citations,
                    request_id=request_id,
                    structured_result=structured_result,
                )
            if session_row.message_revision != expected_revision:
                raise SessionRevisionConflict(
                    expected_revision=expected_revision,
                    current_revision=session_row.message_revision,
                )
            if session_row.active_correlation_id != correlation:
                raise SessionTurnStateConflict("caller does not own the active turn")
            if _release_expired_turn(
                session,
                session_row=session_row,
                now=_now_iso(),
                lease_seconds=self._turn_lease_seconds,
            ):
                session.commit()
                raise SessionTurnStateConflict("turn lease expired")

            user_row = _message_by_idempotency_key(
                session,
                session_id=session_id,
                key=f"turn:{correlation}:user",
            )
            if user_row is None or user_row.delivery_status != "pending":
                raise SessionTurnStateConflict("active user message is not pending")
            next_revision = expected_revision + 1
            now = _now_iso()
            completed = session.execute(
                update(SessionRow)
                .where(
                    SessionRow.session_id == session_id,
                    SessionRow.owner_actor_id == actor_id,
                    SessionRow.message_revision == expected_revision,
                    SessionRow.active_correlation_id == correlation,
                )
                .values(
                    message_revision=next_revision,
                    active_correlation_id=None,
                    active_started_at=None,
                    updated_at=now,
                )
            )
            if completed.rowcount != 1:
                session.rollback()
                raise SessionTurnStateConflict("active turn completion lost")
            user_row.delivery_status = "complete"
            failure_reason = assistant_delivery_failure_reason(structured_result)
            row = MessageRow(
                message_id=uuid.uuid4().hex,
                session_id=session_id,
                role="assistant",
                content=content,
                citations_json=citations,
                structured_result_json=structured_result,
                request_id=request_id,
                ordinal=next_revision,
                actor_id=actor_id,
                idempotency_key=assistant_key,
                delivery_status="failed" if failure_reason is not None else "complete",
                error_code=_safe_error_code(failure_reason) if failure_reason is not None else None,
                created_at=now,
            )
            session.add(row)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise SessionTurnStateConflict("active turn completion lost") from exc
            return AppendedConversationMessage(
                message=_message_record(row),
                session_revision=next_revision,
            )

    def fail_turn(
        self,
        *,
        session_id: str,
        actor_id: str,
        correlation_id: str,
        error_code: str,
        execution_progress: dict[str, Any] | None = None,
    ) -> bool:
        correlation = _correlation(correlation_id)
        with self._sessions() as session:
            _scoped_session(session, session_id=session_id, actor_id=actor_id)
            failed = session.execute(
                update(SessionRow)
                .where(
                    SessionRow.session_id == session_id,
                    SessionRow.owner_actor_id == actor_id,
                    SessionRow.active_correlation_id == correlation,
                )
                .values(
                    active_correlation_id=None,
                    active_started_at=None,
                    updated_at=_now_iso(),
                )
            )
            if failed.rowcount != 1:
                if execution_progress is not None:
                    user_row = _message_by_idempotency_key(
                        session, session_id=session_id, key=f"turn:{correlation}:user"
                    )
                    if (
                        user_row is not None
                        and user_row.actor_id == actor_id
                        and user_row.delivery_status == "failed"
                    ):
                        _store_failed_progress(user_row, execution_progress)
                        session.commit()
                        return False
                session.rollback()
                return False
            user_row = _message_by_idempotency_key(
                session,
                session_id=session_id,
                key=f"turn:{correlation}:user",
            )
            if user_row is None:
                session.rollback()
                raise SessionTurnStateConflict("active user message missing")
            user_row.delivery_status = "failed"
            user_row.error_code = _safe_error_code(error_code)
            if execution_progress is not None:
                _store_failed_progress(user_row, execution_progress)
            session.commit()
            return True

    def append_legacy(
        self,
        *,
        session_id: str,
        role: MessageRole,
        content: str,
        citations: list[dict[str, Any]] | None,
        request_id: str | None,
        structured_result: dict[str, Any] | None = None,
    ) -> AppendedConversationMessage:
        with self._sessions() as session:
            session_row = _scoped_session(session, session_id=session_id, actor_id=None)
            now = _now_iso()
            row = MessageRow(
                message_id=uuid.uuid4().hex,
                session_id=session_id,
                role=role,
                content=content,
                citations_json=citations,
                structured_result_json=structured_result,
                request_id=request_id,
                ordinal=None,
                actor_id=None,
                idempotency_key=None,
                created_at=now,
            )
            session.add(row)
            session_row.updated_at = now
            session.commit()
            return AppendedConversationMessage(
                message=_message_record(row),
                session_revision=session_row.message_revision,
            )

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
    ) -> AppendedConversationMessage:
        key = idempotency_key.strip()
        with self._sessions() as session:
            session_row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            existing = _message_by_idempotency_key(session, session_id=session_id, key=key)
            if existing is not None:
                return _idempotent_result(
                    existing,
                    session_revision=session_row.message_revision,
                    actor_id=actor_id,
                    role=role,
                    content=content,
                    citations=citations,
                    request_id=request_id,
                    structured_result=structured_result,
                )
            if session_row.message_revision != expected_revision:
                raise SessionRevisionConflict(
                    expected_revision=expected_revision,
                    current_revision=session_row.message_revision,
                )

            next_revision = expected_revision + 1
            now = _now_iso()
            updated = session.execute(
                update(SessionRow)
                .where(
                    SessionRow.session_id == session_id,
                    SessionRow.owner_actor_id == actor_id,
                    SessionRow.message_revision == expected_revision,
                )
                .values(message_revision=next_revision, updated_at=now)
            )
            if updated.rowcount != 1:
                session.rollback()
                return self._resolve_append_race(
                    session_id=session_id,
                    actor_id=actor_id,
                    role=role,
                    content=content,
                    citations=citations,
                    request_id=request_id,
                    idempotency_key=key,
                    expected_revision=expected_revision,
                    structured_result=structured_result,
                )

            row = MessageRow(
                message_id=uuid.uuid4().hex,
                session_id=session_id,
                role=role,
                content=content,
                citations_json=citations,
                structured_result_json=structured_result,
                request_id=request_id,
                ordinal=next_revision,
                actor_id=actor_id,
                idempotency_key=key,
                created_at=now,
            )
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                return self._resolve_append_race(
                    session_id=session_id,
                    actor_id=actor_id,
                    role=role,
                    content=content,
                    citations=citations,
                    request_id=request_id,
                    idempotency_key=key,
                    expected_revision=expected_revision,
                    structured_result=structured_result,
                )
            return AppendedConversationMessage(
                message=_message_record(row),
                session_revision=next_revision,
            )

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
    ) -> AppendedConversationMessage:
        """Keep pre-QR-02 clients writable without weakening actor isolation.

        Old clients do not send a revision or idempotency key. This transition
        path atomically allocates the next ordinal in SQLite, so concurrent
        fire-and-forget writes cannot overwrite each other. It intentionally
        does not promise retry deduplication; clients that need that guarantee
        must use ``append`` with both concurrency fields. QR-03 removes browser
        message writes and therefore this compatibility dependency.
        """

        with self._sessions() as session:
            _scoped_session(session, session_id=session_id, actor_id=actor_id)
            now = _now_iso()
            next_revision = session.execute(
                update(SessionRow)
                .where(
                    SessionRow.session_id == session_id,
                    SessionRow.owner_actor_id == actor_id,
                )
                .values(
                    message_revision=SessionRow.message_revision + 1,
                    updated_at=now,
                )
                .returning(SessionRow.message_revision)
            ).scalar_one()
            row = MessageRow(
                message_id=uuid.uuid4().hex,
                session_id=session_id,
                role=role,
                content=content,
                citations_json=citations,
                structured_result_json=structured_result,
                request_id=request_id,
                ordinal=next_revision,
                actor_id=actor_id,
                idempotency_key=f"compat:{uuid.uuid4().hex}",
                created_at=now,
            )
            session.add(row)
            session.commit()
            return AppendedConversationMessage(
                message=_message_record(row),
                session_revision=next_revision,
            )

    def _resolve_append_race(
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
    ) -> AppendedConversationMessage:
        with self._sessions() as session:
            session_row = _scoped_session(session, session_id=session_id, actor_id=actor_id)
            existing = _message_by_idempotency_key(
                session,
                session_id=session_id,
                key=idempotency_key,
            )
            if existing is not None:
                return _idempotent_result(
                    existing,
                    session_revision=session_row.message_revision,
                    actor_id=actor_id,
                    role=role,
                    content=content,
                    citations=citations,
                    request_id=request_id,
                    structured_result=structured_result,
                )
            raise SessionRevisionConflict(
                expected_revision=expected_revision,
                current_revision=session_row.message_revision,
            )


def _owner_predicate(actor_id: str | None):
    if actor_id is None:
        return SessionRow.owner_actor_id.is_(None)
    return SessionRow.owner_actor_id == actor_id


def _scoped_session(session, *, session_id: str, actor_id: str | None) -> SessionRow:
    row = session.scalar(
        select(SessionRow).where(
            SessionRow.session_id == session_id,
            _owner_predicate(actor_id),
        )
    )
    if row is None:
        raise SessionNotFound("session not found")
    return row


def _message_by_idempotency_key(session, *, session_id: str, key: str) -> MessageRow | None:
    return session.scalar(
        select(MessageRow).where(
            MessageRow.session_id == session_id,
            MessageRow.idempotency_key == key,
        )
    )


def _context_messages(
    session, *, session_id: str, limit: int, exclude_message_id: str | None = None
) -> tuple[StoredConversationMessage, ...]:
    rows = session.scalars(
        select(MessageRow)
        .where(MessageRow.session_id == session_id)
        .order_by(MessageRow.ordinal.desc(), MessageRow.created_at.desc())
        .limit(max(8, limit * 4))
    ).all()
    rows.reverse()
    messages = _history_records(session, rows)
    # Failed delivery does not invalidate user requirements; failed assistant facts remain excluded.
    eligible = tuple(
        message
        for message in messages
        if message.message_id != exclude_message_id
        and (
            message.role == "user"
            and message.delivery_status in {None, "complete", "failed"}
            or message.role == "assistant"
            and message.delivery_status in {None, "complete"}
            and assistant_is_history_eligible(message.structured_result)
        )
    )
    return eligible[-max(1, limit) :]


def _history_records(session, rows: list[MessageRow]) -> tuple[StoredConversationMessage, ...]:
    # Old primary turns persisted a quote without its source. Join the original user turn
    # even when the bounded history window no longer includes it.
    candidates = {
        row.message_id: key.removesuffix(":assistant") + ":user"
        for row in rows
        if row.role == "assistant"
        and row.actor_id is not None
        and row.ordinal is not None
        and row.request_id is not None
        and not row.citations_json
        and (key := row.idempotency_key or "").startswith("turn:")
        and key.endswith(":assistant")
        and (row.structured_result_json or {}).get(HISTORY_RECALL_VALIDATED_KEY) is not True
        and is_assistant_history_quote(row.content)
    }
    if not candidates:
        return tuple(_message_record(row) for row in rows)
    questions = {
        user.idempotency_key: user
        for user in session.scalars(
            select(MessageRow).where(
                MessageRow.session_id == rows[0].session_id,
                MessageRow.role == "user",
                MessageRow.idempotency_key.in_(candidates.values()),
            )
        )
    }
    records = []
    for row in rows:
        record = _message_record(row)
        user = questions.get(candidates.get(row.message_id))
        if user is not None and user.actor_id == row.actor_id and user.ordinal == row.ordinal - 1:
            plan = history_recall_plan(user.content, [])
            if plan is not None and plan.memory_target.role == "assistant":
                record = replace(record, unbound_assistant_recall=True)
        records.append(record)
    return tuple(records)


def _correlation(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized or len(normalized) > 64:
        raise ValueError("correlation_id must contain 1 to 64 characters")
    return normalized


def _validate_turn_user(row: MessageRow, *, actor_id: str, content: str) -> None:
    if row.actor_id != actor_id or row.role != "user" or row.content != content:
        raise IdempotencyConflict("turn correlation payload conflict")


def _release_expired_turn(
    session,
    *,
    session_row: SessionRow,
    now: str,
    lease_seconds: int,
) -> bool:
    correlation = session_row.active_correlation_id
    if correlation is None or not _lease_expired(
        session_row.active_started_at,
        now=now,
        lease_seconds=lease_seconds,
    ):
        return False
    released = session.execute(
        update(SessionRow)
        .where(
            SessionRow.session_id == session_row.session_id,
            SessionRow.owner_actor_id == session_row.owner_actor_id,
            SessionRow.message_revision == session_row.message_revision,
            SessionRow.active_correlation_id == correlation,
            SessionRow.active_started_at == session_row.active_started_at,
        )
        .values(active_correlation_id=None, active_started_at=None, updated_at=now)
    )
    if released.rowcount != 1:
        session.refresh(session_row)
        return False
    user_row = _message_by_idempotency_key(
        session,
        session_id=session_row.session_id,
        key=f"turn:{correlation}:user",
    )
    if user_row is not None and user_row.delivery_status == "pending":
        user_row.delivery_status = "failed"
        user_row.error_code = "turn_lease_expired"
    return True


def _lease_expired(started_at: str | None, *, now: str, lease_seconds: int) -> bool:
    if not started_at:
        return True
    try:
        started = datetime.fromisoformat(started_at)
        current = datetime.fromisoformat(now)
        return (current - started).total_seconds() >= max(1, lease_seconds)
    except (ValueError, TypeError):
        return True


def _store_failed_progress(row: MessageRow, value: dict[str, Any]) -> None:
    from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2

    progress = ExecutionTaskProgressV2.model_validate(value)
    stored = {
        "version": "message-structured-result.v1",
        "blocks": [],
        **(row.structured_result_json or {}),
    }
    previous = stored.get("execution_progress")
    if previous is not None:
        previous = ExecutionTaskProgressV2.model_validate(previous)
        if (
            previous.request_id != progress.request_id
            or previous.agent_run_id != progress.agent_run_id
        ):
            raise SessionTurnStateConflict("failed progress identity changed")
        if progress.sequence <= previous.sequence or previous.status != "running":
            return
    if row.request_id is not None and row.request_id != progress.request_id:
        raise SessionTurnStateConflict("failed progress request changed")
    row.request_id = progress.request_id
    row.structured_result_json = {**stored, "execution_progress": progress.model_dump(mode="json")}


def _safe_error_code(value: str) -> str:
    normalized = str(value or "").strip()[:64]
    if normalized and all(char.isalnum() or char in "._-" for char in normalized):
        return normalized
    return "server_memory_failed"


def _idempotent_result(
    row: MessageRow,
    *,
    session_revision: int,
    actor_id: str,
    role: MessageRole,
    content: str,
    citations: list[dict[str, Any]] | None,
    request_id: str | None,
    structured_result: dict[str, Any] | None = None,
) -> AppendedConversationMessage:
    if (
        row.actor_id != actor_id
        or row.role != role
        or row.content != content
        or row.citations_json != citations
        or row.structured_result_json != structured_result
        or row.request_id != request_id
    ):
        raise IdempotencyConflict("idempotency key payload conflict")
    return AppendedConversationMessage(
        message=_message_record(row),
        session_revision=session_revision,
        idempotent_replay=True,
    )


def _session_record(row: SessionRow) -> StoredConversationSession:
    return StoredConversationSession(
        session_id=row.session_id,
        session_type=row.session_type,  # type: ignore[arg-type]
        title=row.title,
        owner_actor_id=row.owner_actor_id,
        message_revision=row.message_revision,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _message_record(row: MessageRow) -> StoredConversationMessage:
    delivery_status, error_code = row.delivery_status, row.error_code
    if row.role == "assistant" and delivery_status in {None, "complete"}:
        # Read-only compatibility for pre-fix rows; never rewrite historical evidence.
        failure_reason = assistant_delivery_failure_reason(row.structured_result_json)
        if failure_reason is not None:
            delivery_status, error_code = "failed", _safe_error_code(failure_reason)
    return StoredConversationMessage(
        message_id=row.message_id,
        session_id=row.session_id,
        role=row.role,  # type: ignore[arg-type]
        content=row.content,
        citations=row.citations_json,
        structured_result=row.structured_result_json,
        request_id=row.request_id,
        ordinal=row.ordinal,
        actor_id=row.actor_id,
        idempotency_key=row.idempotency_key,
        delivery_status=delivery_status,
        error_code=error_code,
        created_at=row.created_at,
    )
