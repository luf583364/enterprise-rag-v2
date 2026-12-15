"""SQLite persistence for safe, bounded PendingRouteState snapshots."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError

from app.domain.query_routing.pending_state import (
    PENDING_ROUTE_STATE_SCHEMA_VERSION,
    PENDING_ROUTE_STATE_V2_SCHEMA_VERSION,
    PENDING_ROUTE_STATE_V3_SCHEMA_VERSION,
    PENDING_ROUTE_STATE_V4_SCHEMA_VERSION,
    PENDING_ROUTE_STATE_V5_SCHEMA_VERSION,
    PendingRouteState,
    PendingRouteStateV2,
    PendingRouteStateV3,
    PendingRouteStateV4,
    PendingRouteStateV5,
    PendingRouteStateV6,
    PendingAttachmentShipmentV7,
    PendingRouteStateConflict,
    PendingRouteStateUnavailable,
)
from app.domain.query_routing.original_goal_context import (
    GoalSlotRoutingContextV1,
    GoalSlotRoutingContextV2,
    OriginalGoalRoutingContextV1,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.pending_original_goal_context_cipher import (
    OriginalGoalContextUnavailable,
    open_original_goal_context,
    seal_original_goal_context,
)
from app.infrastructure.persistence.tables import (
    GoalContinuationCheckpointRow,
    PendingOriginalGoalContextAuditRow,
    PendingOriginalGoalContextRow,
    PendingRouteStateRow,
)
from app.infrastructure.secrets import SecretProvider
from app.domain.query_routing.subject_continuation import SubjectRoutingContextV1


class SqlitePendingRouteStore:
    def __init__(
        self,
        sessions: SessionFactory,
        *,
        original_context_secrets: SecretProvider | None = None,
    ) -> None:
        self._sessions = sessions
        self._original_context_secrets = original_context_secrets

    def create(self, state: PendingRouteState) -> PendingRouteState:
        if type(state) in {PendingRouteStateV5, PendingRouteStateV6}:
            raise PendingRouteStateUnavailable("this state requires encrypted original context")
        with self._sessions() as session:
            _begin_immediate(session)
            existing = session.scalar(
                select(PendingRouteStateRow).where(
                    PendingRouteStateRow.actor_id == state.actor_id,
                    PendingRouteStateRow.conversation_session_id == state.conversation_session_id,
                    PendingRouteStateRow.status == "open",
                )
            )
            if existing is not None:
                raise PendingRouteStateConflict("an open pending state already exists")
            session.add(_row(state))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise PendingRouteStateConflict("pending-state create conflict") from exc
        return state

    def create_with_original_context(
        self,
        state: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
        context: OriginalGoalRoutingContextV1 | GoalSlotRoutingContextV1 | SubjectRoutingContextV1,
    ) -> PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5:
        """Atomically create a versioned initial state and its encrypted source."""

        if self._original_context_secrets is None:
            raise OriginalGoalContextUnavailable("original routing context key unavailable")
        if state.previous_pending_state_id is not None or state.route_plan_revision != 1:
            raise OriginalGoalContextUnavailable("only an initial state can capture context")
        sealed = seal_original_goal_context(state, context, self._original_context_secrets)
        with self._sessions() as session:
            _begin_immediate(session)
            existing = session.scalar(
                select(PendingRouteStateRow).where(
                    PendingRouteStateRow.actor_id == state.actor_id,
                    PendingRouteStateRow.conversation_session_id == state.conversation_session_id,
                    PendingRouteStateRow.status == "open",
                )
            )
            if existing is not None:
                raise PendingRouteStateConflict("an open pending state already exists")
            session.add_all((_row(state), sealed))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise PendingRouteStateConflict("pending context create conflict") from exc
        return state

    def read_original_context_for_resume(
        self,
        state: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
        *,
        now: datetime,
    ) -> OriginalGoalRoutingContextV1 | GoalSlotRoutingContextV1 | SubjectRoutingContextV1:
        """After token validation, read one current state and audit before disclosure."""

        if type(state) not in {
            PendingRouteStateV2,
            PendingRouteStateV4,
            PendingRouteStateV5,
            PendingRouteStateV6,
        }:
            raise PendingRouteStateUnavailable("pending state unavailable")
        context: (
            OriginalGoalRoutingContextV1 | GoalSlotRoutingContextV1 | SubjectRoutingContextV1 | None
        ) = None
        reason = "CONTEXT_UNAVAILABLE"
        with self._sessions() as session:
            _begin_immediate(session)
            current = session.scalar(
                select(PendingRouteStateRow).where(
                    PendingRouteStateRow.pending_state_id == state.pending_state_id,
                    PendingRouteStateRow.state_hash == state.state_hash,
                    PendingRouteStateRow.actor_id == state.actor_id,
                    PendingRouteStateRow.conversation_session_id == state.conversation_session_id,
                    PendingRouteStateRow.status == "open",
                )
            )
            if current is not None and not state.is_expired(now):
                source = session.scalar(
                    select(PendingOriginalGoalContextRow).where(
                        PendingOriginalGoalContextRow.original_request_id
                        == state.original_request_id,
                        PendingOriginalGoalContextRow.route_plan_id == state.route_plan_id,
                        PendingOriginalGoalContextRow.actor_id == state.actor_id,
                        PendingOriginalGoalContextRow.conversation_session_id
                        == state.conversation_session_id,
                    )
                )
                if source is not None and self._original_context_secrets is not None:
                    try:
                        context = open_original_goal_context(
                            source,
                            state,
                            self._original_context_secrets,
                            now=now,
                        )
                        reason = "READ_ALLOWED"
                    except OriginalGoalContextUnavailable:
                        reason = "CONTEXT_INTEGRITY_OR_KEY_UNAVAILABLE"
            session.add(
                PendingOriginalGoalContextAuditRow(
                    audit_id=f"pending-context-audit:{secrets.token_hex(16)}",
                    pending_state_id=state.pending_state_id,
                    actor_id=state.actor_id,
                    outcome="allowed" if context is not None else "denied",
                    reason_code=reason,
                    created_at=now.isoformat(),
                )
            )
            try:
                session.commit()
            except Exception as exc:
                session.rollback()
                raise PendingRouteStateUnavailable("pending context audit unavailable") from exc
        if context is None:
            raise PendingRouteStateUnavailable("pending original context unavailable")
        return context

    def purge_expired_original_contexts(self, *, now: datetime) -> int:
        """Physically remove expired encrypted context; safe to call repeatedly."""

        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("purge time must be timezone-aware")
        with self._sessions() as session:
            _begin_immediate(session)
            result = session.execute(
                delete(PendingOriginalGoalContextRow).where(
                    PendingOriginalGoalContextRow.expires_at
                    <= now.astimezone(timezone.utc).isoformat()
                )
            )
            session.execute(
                delete(GoalContinuationCheckpointRow).where(
                    GoalContinuationCheckpointRow.expires_at
                    <= now.astimezone(timezone.utc).isoformat()
                )
            )
            session.commit()
            return result.rowcount

    def find_open(
        self,
        *,
        actor_id: str,
        session_id: str,
        now: datetime,
    ) -> PendingRouteState | None:
        with self._sessions() as session:
            _begin_immediate(session)
            rows = session.scalars(
                select(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.actor_id == actor_id,
                    PendingRouteStateRow.conversation_session_id == session_id,
                    PendingRouteStateRow.status == "open",
                )
                .order_by(PendingRouteStateRow.created_at.desc())
            ).all()
            if len(rows) > 1:
                raise PendingRouteStateConflict("multiple open pending states detected")
            if not rows:
                return None
            row = rows[0]
            state = _state(row)
            if state.is_expired(now):
                _mark_row_terminal(row, status="expired", closed_at=now)
                _delete_original_context(session, state, terminal=True)
                session.commit()
                return None
            return state

    def get_for_resume(
        self,
        *,
        pending_state_id: str,
        actor_id: str,
        session_id: str,
        now: datetime,
    ) -> PendingRouteState:
        with self._sessions() as session:
            _begin_immediate(session)
            row = session.scalar(
                select(PendingRouteStateRow).where(
                    PendingRouteStateRow.pending_state_id == pending_state_id,
                    PendingRouteStateRow.actor_id == actor_id,
                    PendingRouteStateRow.conversation_session_id == session_id,
                    PendingRouteStateRow.status == "open",
                )
            )
            if row is None:
                raise PendingRouteStateUnavailable("pending state unavailable")
            state = _state(row)
            if state.is_expired(now):
                _mark_row_terminal(row, status="expired", closed_at=now)
                _delete_original_context(session, state, terminal=True)
                session.commit()
                raise PendingRouteStateUnavailable("pending state unavailable")
            return state

    def rotate_resume_token(
        self,
        state: PendingRouteStateV2,
        *,
        expected_state_hash: str,
        new_token_hash: str,
        now: datetime,
    ) -> PendingRouteStateV2:
        if not isinstance(
            state, (PendingRouteStateV2, PendingAttachmentShipmentV7)
        ) or state.is_expired(now):
            raise PendingRouteStateUnavailable("pending state unavailable")
        if new_token_hash == state.resume_token_hash:
            raise PendingRouteStateConflict("resume credential must change")
        rotated = type(state).model_validate(
            state.model_copy(
                update={
                    "resume_token_hash": new_token_hash,
                }
            ).model_dump(mode="json")
        )
        with self._sessions() as session:
            _begin_immediate(session)
            result = session.execute(
                update(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.pending_state_id == state.pending_state_id,
                    PendingRouteStateRow.actor_id == state.actor_id,
                    PendingRouteStateRow.conversation_session_id == state.conversation_session_id,
                    PendingRouteStateRow.state_hash == expected_state_hash,
                    PendingRouteStateRow.status == "open",
                )
                .values(**_values(rotated))
            )
            if result.rowcount != 1:
                session.rollback()
                raise PendingRouteStateConflict("pending-state revision conflict")
            session.add(
                PendingOriginalGoalContextAuditRow(
                    audit_id=f"pending-recovery-audit:{secrets.token_hex(16)}",
                    pending_state_id=state.pending_state_id,
                    actor_id=state.actor_id,
                    outcome="allowed",
                    reason_code="RESUME_CREDENTIAL_ROTATED",
                    created_at=now.isoformat(),
                )
            )
            session.commit()
        return rotated

    def supersede(
        self,
        previous: PendingRouteState,
        successor: PendingRouteState,
        *,
        expected_state_hash: str,
        context: GoalSlotRoutingContextV1 | None = None,
    ) -> PendingRouteState:
        sealed = None
        document_to_slots = (
            type(previous) is PendingRouteStateV4
            and type(successor) is PendingRouteStateV2
            and isinstance(context, GoalSlotRoutingContextV2)
            and context.document_origin_state_hash == previous.state_hash
            and context.authorization_scope_seal == previous.authorization_scope_seal
        )
        if context is not None:
            if self._original_context_secrets is None or (
                (type(previous) is not PendingRouteStateV2 and not document_to_slots)
                or type(successor) is not PendingRouteStateV2
                or successor.original_request_id != previous.original_request_id
                or successor.route_plan_id != previous.route_plan_id
                or successor.expires_at != previous.expires_at
            ):
                raise PendingRouteStateConflict("slot context successor unavailable")
            sealed = seal_original_goal_context(
                successor,
                context,
                self._original_context_secrets,
            )
        if (
            {
                PENDING_ROUTE_STATE_V4_SCHEMA_VERSION,
                PENDING_ROUTE_STATE_V5_SCHEMA_VERSION,
                "pending-route-state.v6",
            }
            & {previous.schema_version, successor.schema_version}
            and previous.schema_version != successor.schema_version
            and not document_to_slots
        ):
            raise PendingRouteStateConflict("pending-state version migration unavailable")
        with self._sessions() as session:
            _begin_immediate(session)
            result = session.execute(
                update(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.pending_state_id == previous.pending_state_id,
                    PendingRouteStateRow.state_hash == expected_state_hash,
                    PendingRouteStateRow.status == "open",
                )
                .values(
                    status="resumed",
                    closed_at=successor.created_at.isoformat(),
                )
            )
            if result.rowcount != 1:
                session.rollback()
                raise PendingRouteStateConflict("pending-state revision conflict")
            session.add(_row(successor))
            if sealed is not None:
                _delete_original_context(session, previous)
                session.add(sealed)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise PendingRouteStateConflict("pending-state supersede conflict") from exc
        return successor

    def supersede_with_original_context(
        self,
        previous: PendingRouteStateV2,
        successor: PendingRouteStateV2,
        *,
        expected_state_hash: str,
        context: GoalSlotRoutingContextV1,
    ) -> PendingRouteStateV2:
        return self.supersede(
            previous,
            successor,
            expected_state_hash=expected_state_hash,
            context=context,
        )

    def mark_terminal(
        self,
        state: PendingRouteState,
        *,
        status: str,
        expected_state_hash: str,
        closed_at: datetime,
        preserve_execution_results: bool = False,
    ) -> None:
        if status not in {"closed", "expired"}:
            raise ValueError("invalid pending terminal status")
        with self._sessions() as session:
            _begin_immediate(session)
            result = session.execute(
                update(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.pending_state_id == state.pending_state_id,
                    PendingRouteStateRow.state_hash == expected_state_hash,
                    PendingRouteStateRow.status == "open",
                )
                .values(status=status, closed_at=closed_at.isoformat())
            )
            if result.rowcount != 1:
                session.rollback()
                raise PendingRouteStateConflict("pending-state terminal transition conflict")
            if preserve_execution_results and status != "closed":
                raise ValueError("expired state cannot retain execution results")
            _delete_original_context(session, state, terminal=not preserve_execution_results)
            session.commit()


def _row(state: PendingRouteState) -> PendingRouteStateRow:
    return PendingRouteStateRow(
        pending_state_id=state.pending_state_id,
        **_values(state),
    )


def _values(state: PendingRouteState) -> dict:
    return {
        "actor_id": state.actor_id,
        "conversation_session_id": state.conversation_session_id,
        "route_plan_id": state.route_plan_id,
        "route_plan_revision": state.route_plan_revision,
        "attempt": state.attempt,
        "max_attempts": state.max_attempts,
        "status": state.status,
        "state_hash": state.state_hash,
        "resume_token_hash": state.resume_token_hash,
        "state_json": state.model_dump(mode="json"),
        "created_at": state.created_at.isoformat(),
        "expires_at": state.expires_at.isoformat(),
        "closed_at": None,
    }


def _begin_immediate(session) -> None:
    """Serialize the SQLite head check and write in one transaction."""

    session.execute(text("BEGIN IMMEDIATE"))


def _mark_row_terminal(
    row: PendingRouteStateRow,
    *,
    status: str,
    closed_at: datetime,
) -> None:
    row.status = status
    row.closed_at = closed_at.isoformat()


def _delete_original_context(session, state: PendingRouteState, *, terminal: bool = False) -> None:
    if type(state) not in {
        PendingRouteStateV2,
        PendingRouteStateV4,
        PendingRouteStateV5,
        PendingRouteStateV6,
    }:
        return
    session.execute(
        delete(PendingOriginalGoalContextRow).where(
            PendingOriginalGoalContextRow.original_request_id == state.original_request_id,
            PendingOriginalGoalContextRow.route_plan_id == state.route_plan_id,
            PendingOriginalGoalContextRow.actor_id == state.actor_id,
            PendingOriginalGoalContextRow.conversation_session_id == state.conversation_session_id,
        )
    )
    if terminal:
        session.execute(
            delete(GoalContinuationCheckpointRow).where(
                GoalContinuationCheckpointRow.original_request_id == state.original_request_id,
                GoalContinuationCheckpointRow.route_plan_id == state.route_plan_id,
                GoalContinuationCheckpointRow.actor_id == state.actor_id,
                GoalContinuationCheckpointRow.conversation_session_id
                == state.conversation_session_id,
            )
        )


def _state(row: PendingRouteStateRow) -> PendingRouteState:
    payload = row.state_json
    if not isinstance(payload, dict):
        raise PendingRouteStateUnavailable("pending state integrity check failed")
    version = payload.get("schema_version")
    if version == PENDING_ROUTE_STATE_SCHEMA_VERSION:
        state = PendingRouteState.model_validate(payload)
    elif version == PENDING_ROUTE_STATE_V2_SCHEMA_VERSION:
        state = PendingRouteStateV2.model_validate(payload)
    elif version == PENDING_ROUTE_STATE_V3_SCHEMA_VERSION:
        state = PendingRouteStateV3.model_validate(payload)
    elif version == PENDING_ROUTE_STATE_V4_SCHEMA_VERSION:
        state = PendingRouteStateV4.model_validate(payload)
    elif version == PENDING_ROUTE_STATE_V5_SCHEMA_VERSION:
        state = PendingRouteStateV5.model_validate(payload)
    elif version == "pending-route-state.v6":
        state = PendingRouteStateV6.model_validate(payload)
    elif version == "pending-route-state.v7":
        state = PendingAttachmentShipmentV7.model_validate(payload)
    else:
        raise PendingRouteStateUnavailable("unsupported pending state version")
    if state.state_hash != row.state_hash or state.resume_token_hash != row.resume_token_hash:
        raise PendingRouteStateUnavailable("pending state integrity check failed")
    return state
