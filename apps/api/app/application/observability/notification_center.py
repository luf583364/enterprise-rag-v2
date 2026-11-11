"""Control-plane projections of existing results; no execution or analysis."""

from __future__ import annotations
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import aliased

from app.domain.context.conversation_outcome import CONVERSATION_OUTCOME_KEY
from app.infrastructure.persistence.notification_store import NotificationStore
from app.infrastructure.persistence.tables import ChatAttachmentJobRow, MessageRow, SessionRow
from app.schemas.notifications import NotificationItem, NotificationList

LIMIT = 200
WINDOW_DAYS = 30


class NotificationCenter:
    def __init__(self, store: NotificationStore, *, reports=None, report_control=None):
        self.store = store
        self.reports = reports
        self.report_control = report_control

    def list(self, actor, *, now: datetime | None = None) -> NotificationList:
        now = now or datetime.now(UTC)
        since = (now - timedelta(days=WINDOW_DAYS)).isoformat()
        items = self._personal(actor.actor_id, since)
        unavailable = []
        if actor.has_capability("report.read"):
            if self.reports is None or self.report_control is None:
                unavailable.append("report")
            else:
                try:
                    items.extend(self._reports(actor, since))
                except (SQLAlchemyError, OSError):
                    unavailable.append("report")
        for row in self.store.announcements(since, LIMIT + 1):
            items.append(
                NotificationItem(
                    id=f"system:{row.id}",
                    kind="system",
                    status="info",
                    title=row.title,
                    description=row.body[:160],
                    occurred_at=row.published_at,
                    target_id=row.id,
                    announcement_kind=row.kind,
                )
            )
        items.sort(key=lambda n: (n.occurred_at, n.id), reverse=True)
        truncated = len(items) > LIMIT
        items = items[:LIMIT]
        read = self.store.read_ids(actor.actor_id, [n.id for n in items])
        items = [n.model_copy(update={"read": n.id in read}) for n in items]
        return NotificationList(
            items=items,
            unread_count=sum(not n.read for n in items),
            truncated=truncated,
            unavailable_sources=unavailable,
        )

    def mark_read(self, actor, ids: list[str]) -> None:
        visible = {n.id for n in self.list(actor).items}
        # Validate the whole submitted set before writing any receipt.
        if not set(ids) <= visible:
            raise KeyError("notification_not_found")
        self.store.mark_read(actor.actor_id, ids)

    def _reports(self, actor, since: str) -> list[NotificationItem]:
        # The original service rechecks recipient, report and data-scope access.
        authorized = self.reports.list_notifications(actor=actor).items
        dates = {
            d.delivery_record_id: d.delivered_at or d.queued_at
            for d in self.report_control.list_latest_deliveries_for_recipient(actor.actor_id)
        }
        result = []
        for report in authorized:
            date = dates.get(report.delivery_record_id)
            if date is None or date < datetime.fromisoformat(since):
                continue
            result.append(
                NotificationItem(
                    id=f"report:{report.delivery_record_id}:{report.delivery_revision}",
                    kind="report",
                    status="partial" if "limited" in report.body.status else "complete",
                    title=f"{report.body.report_name}已交付",
                    description="报告包含交付限制，请查看报告说明。"
                    if "limited" in report.body.status
                    else "可查看完整报告及数据范围。",
                    occurred_at=date,
                    target_id=report.delivery_record_id,
                )
            )
        return result

    def _personal(self, actor_id: str, since: str) -> list[NotificationItem]:
        result = []
        with self.store.sessions() as db:
            assistant = aliased(MessageRow)
            has_reply = exists(
                select(assistant.message_id).where(
                    assistant.session_id == MessageRow.session_id,
                    assistant.request_id == MessageRow.request_id,
                    assistant.role == "assistant",
                )
            )
            messages = db.execute(
                select(MessageRow, SessionRow.title)
                .join(SessionRow, MessageRow.session_id == SessionRow.session_id)
                .where(
                    SessionRow.owner_actor_id == actor_id,
                    SessionRow.session_type == "dialogue",
                    MessageRow.actor_id == actor_id,
                    MessageRow.created_at >= since,
                    or_(
                        and_(
                            MessageRow.role == "assistant",
                            MessageRow.delivery_status.in_(["complete", "failed"]),
                        ),
                        and_(
                            MessageRow.role == "user",
                            MessageRow.delivery_status == "failed",
                            ~has_reply,
                        ),
                    ),
                )
                .order_by(MessageRow.created_at.desc())
                .limit(LIMIT + 1)
            )
            for row, title in messages:
                structured = row.structured_result_json or {}
                outcome = structured.get(CONVERSATION_OUTCOME_KEY) or {}
                view = structured.get("answer_view_model") or {}
                state = outcome.get("status") if isinstance(outcome, dict) else None
                state = state or (view.get("status") if isinstance(view, dict) else None)
                status = (
                    "failed"
                    if row.delivery_status == "failed"
                    else ("partial" if state == "partial" else "info")
                )
                label = {
                    "failed": "对话任务未完成",
                    "partial": "对话任务已部分完成",
                    "info": "对话有新结果",
                }[status]
                # No answer excerpts, errors, filenames or policy internals in global previews.
                result.append(
                    NotificationItem(
                        id=f"conversation:{row.message_id}",
                        kind="conversation",
                        status=status,
                        title=label,
                        description=title[:160] or "返回原会话查看结果及说明。",
                        occurred_at=row.created_at,
                        target_id=row.message_id,
                        session_id=row.session_id,
                    )
                )
            jobs = db.scalars(
                select(ChatAttachmentJobRow)
                .join(SessionRow, ChatAttachmentJobRow.session_id == SessionRow.session_id)
                .where(
                    ChatAttachmentJobRow.actor_id == actor_id,
                    SessionRow.owner_actor_id == actor_id,
                    ChatAttachmentJobRow.status == "failed",
                    ChatAttachmentJobRow.updated_at >= since,
                )
                .order_by(ChatAttachmentJobRow.updated_at.desc())
                .limit(LIMIT + 1)
            )
            for row in jobs:
                result.append(
                    NotificationItem(
                        id=f"attachment:{row.job_id}:{row.revision}",
                        kind="attachment",
                        status="failed",
                        title="附件处理失败",
                        description="返回原会话查看失败附件及处理说明。",
                        occurred_at=row.updated_at,
                        target_id=row.job_id,
                        session_id=row.session_id,
                    )
                )
        return result
