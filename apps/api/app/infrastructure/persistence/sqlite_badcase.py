"""SQLite-backed bad-case store (P0-4 skeleton).

Contract owner: Claude (docs/decisions/p0_p4_alignment_plan.md §P0-4).
Implementation: Codex — replace NotImplementedError bodies, keep signatures.

Drop-in for domain.observability.badcase.BadCaseStore (same 3 public methods).
The isolation gate stays in the domain: promote() MUST call
domain.observability.badcase.assert_isolated(query, frozen_eval_texts) and let
IsolationBlocked propagate — persistence must not weaken iron law #6 (frozen
eval isolation, Jaccard >= 0.8 blocks).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, func, literal, select, update
from sqlalchemy.orm import aliased

from app.domain.observability.badcase import (
    BadCaseNotPending,
    BadCaseRecord,
    BadCaseReviewConflict,
    apply_governed_review,
    assert_isolated,
    require_governed_review_revision,
)
from app.domain.observability.badcase_review_link import BadCaseReviewLinkV1
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    BadCaseRow,
    MessageFeedbackRow,
    MessageRow,
    SessionRow,
    UserActivityRow,
    UserRow,
)
from app.domain.observability.message_feedback import (
    FEEDBACK_DAY_LIMIT,
    FEEDBACK_MINUTE_LIMIT,
    MessageFeedback,
    FeedbackReviewItem,
    FeedbackReviewPage,
    FeedbackValue,
    MessageFeedbackError,
    MessageFeedbackWrite,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SqliteBadCaseStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def feedback_request_id(self, *, actor_id: str, session_id: str, message_id: str) -> str:
        with self._sessions() as session:
            return _feedback_message(session, actor_id, session_id, message_id).request_id

    def read_feedback(
        self, *, actor_id: str, session_id: str, message_id: str
    ) -> MessageFeedback | None:
        with self._sessions() as session:
            _feedback_message(session, actor_id, session_id, message_id)
            row = session.scalar(
                select(MessageFeedbackRow).where(
                    MessageFeedbackRow.actor_id == actor_id,
                    MessageFeedbackRow.message_id == message_id,
                )
            )
            return _feedback_view(row) if row is not None else None

    def feedback_reviews(
        self,
        *,
        days: int,
        value: FeedbackValue | None,
        offset: int,
        limit: int,
        include_question: bool,
    ) -> FeedbackReviewPage:
        now = datetime.now(timezone.utc)
        feedback = MessageFeedbackRow
        window = feedback.updated_at >= now - timedelta(days=days)
        reason = case((feedback.text_expires_at > now, feedback.reason))
        with self._sessions() as session:
            groups = session.execute(
                select(feedback.value, reason, func.count())
                .where(window)
                .group_by(feedback.value, reason)
            ).all()
            counts = {key: 0 for key in ("like", "dislike", "withdrawn")}
            reasons = {}
            for rating, label, count in groups:
                counts[rating] += count
                if rating == "dislike" and label:
                    reasons[label] = count

            query = select(feedback, MessageRow.request_id).join(
                MessageRow,
                and_(
                    MessageRow.message_id == feedback.message_id,
                    MessageRow.actor_id == feedback.actor_id,
                ),
            )
            if include_question:
                question = aliased(MessageRow)
                query = query.outerjoin(
                    question,
                    and_(
                        question.session_id == MessageRow.session_id,
                        question.actor_id == feedback.actor_id,
                        question.role == "user",
                        question.idempotency_key
                        == func.substr(
                            MessageRow.idempotency_key,
                            1,
                            func.length(MessageRow.idempotency_key) - len(":assistant"),
                        )
                        + literal(":user"),
                    ),
                ).add_columns(func.substr(question.content, 1, 160))
            else:
                query = query.add_columns(literal(None))
            rows = session.execute(
                query.where(
                    window, feedback.value == value if value else feedback.value != "withdrawn"
                )
                .order_by(feedback.updated_at.desc(), feedback.feedback_id)
                .offset(offset)
                .limit(limit)
            )
            return FeedbackReviewPage(
                likes=counts["like"],
                dislikes=counts["dislike"],
                reasons=reasons,
                total=counts[value] if value else counts["like"] + counts["dislike"],
                items=[
                    FeedbackReviewItem(
                        **_feedback_view(row, now=now).model_dump(),
                        request_id=request_id,
                        question_preview=preview,
                        case_id=row.case_id,
                    )
                    for row, request_id, preview in rows
                ],
            )

    def save_feedback(
        self,
        *,
        actor_id: str,
        session_id: str,
        message_id: str,
        payload: MessageFeedbackWrite,
        now: datetime | None = None,
    ) -> MessageFeedback:
        now = now or datetime.now(timezone.utc)
        with self._sessions() as session:
            # Like identity lifecycle writes, serialize quota/CAS/case/audit in one transaction.
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            message = _feedback_message(session, actor_id, session_id, message_id)
            row = session.scalar(
                select(MessageFeedbackRow).where(
                    MessageFeedbackRow.actor_id == actor_id,
                    MessageFeedbackRow.message_id == message_id,
                )
            )
            if row is not None:
                current = _feedback_view(row, now=now)
                if (current.value, current.reason, current.correction) == (
                    payload.value,
                    payload.reason,
                    payload.correction,
                ):
                    return current
            if payload.expected_revision != (row.revision if row is not None else 0):
                raise MessageFeedbackError("feedback_revision_conflict", 409)
            for seconds, maximum in ((60, FEEDBACK_MINUTE_LIMIT), (86400, FEEDBACK_DAY_LIMIT)):
                count = session.scalar(
                    select(func.count())
                    .select_from(UserActivityRow)
                    .where(
                        UserActivityRow.actor_user_id == actor_id,
                        UserActivityRow.action == "message_feedback",
                        UserActivityRow.created_at > now - timedelta(seconds=seconds),
                    )
                )
                if count >= maximum:
                    raise MessageFeedbackError("feedback_rate_limited", 429)
            if row is None:
                row = MessageFeedbackRow(
                    feedback_id=uuid.uuid4().hex,
                    actor_id=actor_id,
                    message_id=message_id,
                    revision=0,
                    value="withdrawn",
                    correction="",
                    updated_at=now,
                    text_expires_at=now,
                )
                session.add(row)
            row.revision += 1
            row.value, row.reason, row.correction = (
                payload.value,
                payload.reason,
                payload.correction,
            )
            row.updated_at = now
            if row.case_id is None and payload.value == "dislike":
                question = session.scalar(
                    select(MessageRow).where(
                        MessageRow.session_id == session_id,
                        MessageRow.idempotency_key
                        == message.idempotency_key.removesuffix(":assistant") + ":user",
                        MessageRow.actor_id == actor_id,
                        MessageRow.role == "user",
                    )
                )
                if question is None:
                    raise MessageFeedbackError("feedback_message_unavailable", 404)
                case = BadCaseRow(
                    case_id=uuid.uuid4().hex,
                    status="pending",
                    query=question.content,
                    label="user_feedback",
                    created_at=now.isoformat(),
                    metadata_json={
                        "source_request_id": message.request_id,
                        "feedback_id": row.feedback_id,
                    },
                )
                session.add(case)
                session.flush()
                row.case_id = case.case_id
            row.text_expires_at = now + timedelta(days=90 if row.case_id else 30)
            # Do not duplicate correction text into BadCase metadata or account audit.
            session.add(
                UserActivityRow(
                    user_id=actor_id,
                    username="",
                    actor_user_id=actor_id,
                    action="message_feedback",
                    module="feedback",
                    outcome="ok",
                    detail="",
                    created_at=now,
                    metadata_json={
                        "feedback_id": row.feedback_id,
                        "request_id": message.request_id,
                        "revision": row.revision,
                        "value": row.value,
                        "ownership_verified": True,
                    },
                )
            )
            session.commit()
            return _feedback_view(row, now=now)

    def purge_expired_feedback(self, *, now: datetime) -> int:
        with self._sessions.begin() as session:
            result = session.execute(
                update(MessageFeedbackRow)
                .where(
                    MessageFeedbackRow.text_expires_at <= now,
                    (MessageFeedbackRow.correction != "") | MessageFeedbackRow.reason.is_not(None),
                )
                .values(correction="", reason=None)
            )
            return result.rowcount

    def capture_pending(
        self, query: str, *, label: str = "", metadata: dict | None = None
    ) -> BadCaseRecord:
        """Insert a pending BadCaseRow (uuid case_id, created_at now, status
        pending). Return the pydantic record — same shape as the in-memory
        store so /api/observability/badcases needs no changes."""
        record = BadCaseRecord(
            case_id=str(uuid.uuid4()),
            query=query,
            label=label,
            metadata=metadata or {},
            created_at=_now_iso(),
        )
        with self._sessions() as session:
            session.add(
                BadCaseRow(
                    case_id=record.case_id,
                    status=record.status,
                    query=record.query,
                    label=record.label,
                    metadata_json=record.metadata,
                    created_at=record.created_at,
                    promoted_at=record.promoted_at,
                )
            )
            session.commit()
        return record

    def list(self, *, status: str | None = None) -> list[BadCaseRecord]:
        """Newest first; optional status filter (pending|promoted)."""
        with self._sessions() as session:
            statement = select(BadCaseRow)
            if status is not None:
                statement = statement.where(BadCaseRow.status == status)
            rows = session.scalars(statement.order_by(BadCaseRow.created_at.desc())).all()
            feedback = (
                {
                    item.case_id: item
                    for item in session.scalars(
                        select(MessageFeedbackRow).where(
                            MessageFeedbackRow.case_id.in_([row.case_id for row in rows])
                        )
                    )
                }
                if rows
                else {}
            )
            return [_to_record(row, feedback.get(row.case_id)) for row in rows]

    def get(self, case_id: str) -> BadCaseRecord | None:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            feedback = session.scalar(
                select(MessageFeedbackRow).where(MessageFeedbackRow.case_id == case_id)
            )
            return _to_record(row, feedback) if row is not None else None

    def update_review(
        self,
        case_id: str,
        *,
        label: str | None = None,
        metadata: dict | None = None,
    ) -> BadCaseRecord:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            if row.status != "pending":
                raise BadCaseNotPending(case_id, row.status)
            if label is not None:
                row.label = label
            if metadata:
                next_metadata = dict(row.metadata_json or {})
                next_metadata.update(metadata)
                row.metadata_json = next_metadata
            session.commit()
            return _to_record(row)

    def save_governed_review(
        self,
        case_id: str,
        *,
        review: BadCaseReviewLinkV1,
        expected_revision: int | None,
    ) -> BadCaseRecord:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            record = _to_record(row)
            reviewed = apply_governed_review(
                record,
                review=review,
                expected_revision=expected_revision,
            )
            result = session.execute(
                update(BadCaseRow)
                .where(
                    BadCaseRow.case_id == case_id,
                    BadCaseRow.status == "pending",
                    BadCaseRow.metadata_json == record.metadata,
                )
                .values(label=reviewed.label, metadata_json=reviewed.metadata)
            )
            if result.rowcount != 1:
                session.rollback()
                raise BadCaseReviewConflict(
                    case_id,
                    expected_revision=expected_revision,
                    current_revision=None,
                    reason="concurrent_write",
                )
            session.commit()
            return reviewed

    def promote(self, case_id: str, *, frozen_eval_texts: list[str]) -> BadCaseRecord:
        """assert_isolated first (IsolationBlocked propagates untouched), then
        flip status→promoted + set promoted_at. KeyError when case_id absent
        (matches in-memory store, which the route maps to 404); BadCaseNotPending
        when the case already left the pending state (route maps to 409)."""
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            if row.status != "pending":
                raise BadCaseNotPending(case_id, row.status)
            assert_isolated(row.query, frozen_eval_texts)
            row.status = "promoted"
            row.promoted_at = _now_iso()
            session.commit()
            return _to_record(row)

    def reject(self, case_id: str) -> BadCaseRecord:
        """Terminal, no isolation check. KeyError when case_id absent;
        BadCaseNotPending when already promoted/rejected."""
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            if row.status != "pending":
                raise BadCaseNotPending(case_id, row.status)
            row.status = "rejected"
            session.commit()
            return _to_record(row)

    def promote_governed(
        self,
        case_id: str,
        *,
        expected_review_revision: int,
        frozen_eval_texts: list[str],
    ) -> BadCaseRecord:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            record = _to_record(row)
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            require_governed_review_revision(record, expected_review_revision)
            assert_isolated(record.query, frozen_eval_texts)
            promoted_at = _now_iso()
            result = session.execute(
                update(BadCaseRow)
                .where(
                    BadCaseRow.case_id == case_id,
                    BadCaseRow.status == "pending",
                    BadCaseRow.metadata_json == record.metadata,
                )
                .values(status="promoted", promoted_at=promoted_at)
            )
            if result.rowcount != 1:
                session.rollback()
                raise BadCaseReviewConflict(
                    case_id,
                    expected_revision=expected_review_revision,
                    current_revision=None,
                    reason="concurrent_write",
                )
            session.commit()
            return record.model_copy(update={"status": "promoted", "promoted_at": promoted_at})

    def reject_governed(
        self,
        case_id: str,
        *,
        expected_review_revision: int,
    ) -> BadCaseRecord:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            record = _to_record(row)
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            require_governed_review_revision(record, expected_review_revision)
            result = session.execute(
                update(BadCaseRow)
                .where(
                    BadCaseRow.case_id == case_id,
                    BadCaseRow.status == "pending",
                    BadCaseRow.metadata_json == record.metadata,
                )
                .values(status="rejected")
            )
            if result.rowcount != 1:
                session.rollback()
                raise BadCaseReviewConflict(
                    case_id,
                    expected_revision=expected_review_revision,
                    current_revision=None,
                    reason="concurrent_write",
                )
            session.commit()
            return record.model_copy(update={"status": "rejected"})


def _feedback_message(session, actor_id: str, session_id: str, message_id: str) -> MessageRow:
    row = session.scalar(
        select(MessageRow)
        .join(SessionRow, SessionRow.session_id == MessageRow.session_id)
        .join(UserRow, UserRow.user_id == SessionRow.owner_actor_id)
        .where(
            SessionRow.session_id == session_id,
            SessionRow.owner_actor_id == actor_id,
            MessageRow.message_id == message_id,
            MessageRow.actor_id == actor_id,
            MessageRow.role == "assistant",
            MessageRow.delivery_status == "complete",
            MessageRow.request_id.is_not(None),
            UserRow.status == "ACTIVE",
            UserRow.is_active.is_(True),
        )
    )
    key = row.idempotency_key if row is not None else None
    if (
        not row
        or not row.request_id
        or not key
        or not key.startswith("turn:")
        or not key.endswith(":assistant")
    ):
        raise MessageFeedbackError("feedback_message_unavailable", 404)
    return row


def _feedback_view(row: MessageFeedbackRow, *, now: datetime | None = None) -> MessageFeedback:
    now = now or datetime.now(timezone.utc)
    expires = row.text_expires_at.replace(tzinfo=timezone.utc)
    return MessageFeedback(
        feedback_id=row.feedback_id,
        revision=row.revision,
        value=row.value,
        reason=row.reason if expires > now else None,
        correction=row.correction if expires > now else "",
        updated_at=row.updated_at.replace(tzinfo=timezone.utc),
    )


def _to_record(row: BadCaseRow, feedback: MessageFeedbackRow | None = None) -> BadCaseRecord:
    metadata = dict(row.metadata_json or {})
    if feedback is not None:
        metadata["message_feedback"] = _feedback_view(feedback).model_dump(mode="json")
    return BadCaseRecord(
        case_id=row.case_id,
        status=row.status,
        query=row.query,
        label=row.label,
        metadata=metadata,
        created_at=row.created_at,
        promoted_at=row.promoted_at,
    )
