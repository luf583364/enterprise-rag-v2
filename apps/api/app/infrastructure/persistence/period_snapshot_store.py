"""Atomic compare-and-swap prevents an overlapping reader from restoring stale data."""

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import delete, update
from sqlalchemy.dialects.sqlite import insert

from app.domain.analytics.period_dataset import StoredPeriodSnapshot
from app.infrastructure.persistence.tables import PeriodSnapshotRow


class SnapshotChanged(RuntimeError):
    code = "period_snapshot_conflict"


class PeriodSnapshotStore:
    def __init__(self, sessions):
        self.sessions = sessions

    def read(self, key, now):
        with self.sessions.begin() as session:
            session.execute(
                delete(PeriodSnapshotRow).where(
                    PeriodSnapshotRow.expires_at <= int(now.timestamp() * 1_000_000)
                )
            )
            row = session.get(PeriodSnapshotRow, key)
            if row is None:
                return None, None
            return row.revision, StoredPeriodSnapshot.model_validate(row.payload)

    def publish(self, key, expected_revision, snapshot):
        expires = snapshot.created_at + timedelta(days=1)
        values = dict(
            revision=str(uuid4()),
            expires_at=int(expires.timestamp() * 1_000_000),
            payload=snapshot.model_dump(mode="json"),
        )
        with self.sessions.begin() as session:
            if expected_revision is None:
                statement = (
                    insert(PeriodSnapshotRow)
                    .values(scope_key=key, **values)
                    .on_conflict_do_nothing()
                )
            else:
                statement = (
                    update(PeriodSnapshotRow)
                    .where(
                        PeriodSnapshotRow.scope_key == key,
                        PeriodSnapshotRow.revision == expected_revision,
                    )
                    .values(**values)
                )
            if session.execute(statement).rowcount != 1:
                raise SnapshotChanged()
