"""Durable notification receipts and explicitly published announcements."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import String, Text, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.persistence.db import Base, SessionFactory
from app.infrastructure.persistence.tables import UserActivityRow
from app.schemas.notifications import AnnouncementDetail, AnnouncementWrite


class AnnouncementRow(Base):
    __tablename__ = "system_announcements"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    publication_key: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(100))
    body: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[str] = mapped_column(String(64))
    published_at: Mapped[str] = mapped_column(String(64), index=True)
    withdrawn_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class NotificationReceiptRow(Base):
    __tablename__ = "notification_receipts"
    actor_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    notification_id: Mapped[str] = mapped_column(String(320), primary_key=True)
    read_at: Mapped[str] = mapped_column(String(64))


class NotificationStore:
    def __init__(self, sessions: SessionFactory):
        self.sessions = sessions

    def read_ids(self, actor_id: str, ids: list[str]) -> set[str]:
        with self.sessions() as db:
            return set(
                db.scalars(
                    select(NotificationReceiptRow.notification_id).where(
                        NotificationReceiptRow.actor_id == actor_id,
                        NotificationReceiptRow.notification_id.in_(ids),
                    )
                )
            )

    def mark_read(self, actor_id: str, ids: list[str]) -> None:
        with self.sessions.begin() as db:
            db.execute(
                insert(NotificationReceiptRow)
                .values(
                    [
                        dict(
                            actor_id=actor_id,
                            notification_id=i,
                            read_at=datetime.now(UTC).isoformat(),
                        )
                        for i in set(ids)
                    ]
                )
                .on_conflict_do_nothing()
            )

    def announcements(self, since: str, limit: int) -> list[AnnouncementRow]:
        with self.sessions() as db:
            return list(
                db.scalars(
                    select(AnnouncementRow)
                    .where(
                        AnnouncementRow.withdrawn_at.is_(None),
                        AnnouncementRow.published_at >= since,
                    )
                    .order_by(AnnouncementRow.published_at.desc())
                    .limit(limit)
                )
            )

    def announcement(self, identifier: str) -> AnnouncementDetail:
        with self.sessions() as db:
            row = db.get(AnnouncementRow, identifier)
            if row is None or row.withdrawn_at is not None:
                raise KeyError(identifier)
            return AnnouncementDetail(
                id=row.id,
                kind=row.kind,
                title=row.title,
                body=row.body,
                published_at=row.published_at,
            )

    def publish(self, payload: AnnouncementWrite, actor) -> AnnouncementDetail:
        with self.sessions.begin() as db:
            # A repeated browser submission must not publish a second announcement.
            identifier = uuid4().hex
            db.execute(
                insert(AnnouncementRow)
                .values(
                    id=identifier,
                    publication_key=payload.publication_key,
                    kind=payload.kind,
                    title=payload.title,
                    body=payload.body,
                    actor_id=actor.actor_id,
                    published_at=datetime.now(UTC).isoformat(),
                    withdrawn_at=None,
                )
                .on_conflict_do_nothing(index_elements=["publication_key"])
            )
            row = db.scalar(
                select(AnnouncementRow).where(
                    AnnouncementRow.publication_key == payload.publication_key
                )
            )
            if (row.actor_id, row.kind, row.title, row.body, row.withdrawn_at) != (
                actor.actor_id,
                payload.kind,
                payload.title,
                payload.body,
                None,
            ):
                raise ValueError("announcement_submission_conflict")
            if row.id == identifier:
                self._audit(db, actor, "announcement_publish", row.id)
            result = AnnouncementDetail(
                id=row.id,
                kind=row.kind,
                title=row.title,
                body=row.body,
                published_at=row.published_at,
            )
        return result

    def withdraw(self, identifier: str, actor) -> None:
        with self.sessions.begin() as db:
            row = db.get(AnnouncementRow, identifier)
            if row is None:
                raise KeyError(identifier)
            if row.withdrawn_at is None:
                row.withdrawn_at = datetime.now(UTC).isoformat()
                self._audit(db, actor, "announcement_withdraw", row.id)

    @staticmethod
    def _audit(db, actor, action: str, identifier: str) -> None:
        db.add(
            UserActivityRow(
                user_id=actor.actor_id,
                username=actor.actor_username,
                actor_user_id=actor.actor_id,
                action=action,
                module="notifications",
                outcome="success",
                detail="",
                metadata_json={"announcement_id": identifier},
                created_at=datetime.now(UTC),
            )
        )
