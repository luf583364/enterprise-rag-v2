"""SQLAlchemy persistence for canonical departments and P0 memberships."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.domain.identity.departments import (
    Department,
    DepartmentCodeConflictError,
    DepartmentMembershipIntegrityError,
    DepartmentNotFoundError,
    DepartmentReference,
    DepartmentRevisionConflictError,
    DepartmentStatus,
    DepartmentUnavailableError,
    MembershipStatus,
    UserDepartmentMembership,
    UserNotFoundError,
    normalize_department_code,
    normalize_department_display_name,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    DepartmentRow,
    UserDepartmentMembershipRow,
    UserRow,
)


class DepartmentMembershipStore:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def create_department(
        self,
        *,
        department_code: str,
        display_name: str,
        created_by: str,
        department_id: str | None = None,
        status: DepartmentStatus = DepartmentStatus.ACTIVE,
        now: datetime | None = None,
    ) -> Department:
        timestamp = _utc(now)
        actor_id = _required(created_by, code="department_actor_required")
        row = DepartmentRow(
            department_id=_required(
                department_id or str(uuid.uuid4()), code="department_id_required"
            ),
            department_code=normalize_department_code(department_code),
            display_name=normalize_department_display_name(display_name),
            status=DepartmentStatus(status).value,
            revision=0,
            created_at=timestamp,
            updated_at=timestamp,
            created_by=actor_id,
            updated_by=actor_id,
        )
        try:
            with self._sessions.begin() as session:
                session.add(row)
                session.flush()
        except IntegrityError as exc:
            raise DepartmentCodeConflictError() from exc
        return _department(row)

    def list_departments(self, *, status: DepartmentStatus | None = None) -> tuple[Department, ...]:
        statement = select(DepartmentRow).order_by(DepartmentRow.department_code)
        if status is not None:
            statement = statement.where(DepartmentRow.status == DepartmentStatus(status).value)
        with self._sessions() as session:
            return tuple(_department(row) for row in session.scalars(statement).all())

    def update_department(
        self,
        department_id: str,
        *,
        expected_revision: int,
        updated_by: str,
        department_code: str | None = None,
        display_name: str | None = None,
        status: DepartmentStatus | None = None,
        now: datetime | None = None,
    ) -> Department | None:
        actor_id = _required(updated_by, code="department_actor_required")
        changes: dict[str, object] = {}
        if department_code is not None:
            changes["department_code"] = normalize_department_code(department_code)
        if display_name is not None:
            changes["display_name"] = normalize_department_display_name(display_name)
        if status is not None:
            changes["status"] = DepartmentStatus(status).value
        try:
            with self._sessions.begin() as session:
                current = session.get(DepartmentRow, department_id)
                if current is None:
                    return None
                if current.revision != expected_revision:
                    raise DepartmentRevisionConflictError()
                if not changes:
                    return _department(current)
                result = session.execute(
                    update(DepartmentRow)
                    .where(
                        DepartmentRow.department_id == department_id,
                        DepartmentRow.revision == expected_revision,
                    )
                    .values(
                        **changes,
                        revision=expected_revision + 1,
                        updated_at=_utc(now),
                        updated_by=actor_id,
                    )
                )
                if result.rowcount != 1:
                    raise DepartmentRevisionConflictError()
                session.expire_all()
                updated = session.get(DepartmentRow, department_id)
                assert updated is not None
                return _department(updated)
        except IntegrityError as exc:
            raise DepartmentCodeConflictError() from exc

    def set_primary_department(
        self,
        *,
        user_id: str,
        department_id: str,
        updated_by: str,
        now: datetime | None = None,
    ) -> UserDepartmentMembership:
        timestamp = _utc(now)
        actor_id = _required(updated_by, code="department_actor_required")
        try:
            with self._sessions.begin() as session:
                if session.get(UserRow, user_id) is None:
                    raise UserNotFoundError()
                department = session.get(DepartmentRow, department_id)
                if department is None:
                    raise DepartmentNotFoundError()
                if department.status != DepartmentStatus.ACTIVE.value:
                    raise DepartmentUnavailableError()

                target = session.scalar(
                    select(UserDepartmentMembershipRow).where(
                        UserDepartmentMembershipRow.user_id == user_id,
                        UserDepartmentMembershipRow.department_id == department_id,
                    )
                )
                session.execute(
                    update(UserDepartmentMembershipRow)
                    .where(
                        UserDepartmentMembershipRow.user_id == user_id,
                        UserDepartmentMembershipRow.is_primary.is_(True),
                        UserDepartmentMembershipRow.department_id != department_id,
                    )
                    .values(
                        is_primary=False,
                        revision=UserDepartmentMembershipRow.revision + 1,
                        updated_at=timestamp,
                        updated_by=actor_id,
                    )
                )
                if target is None:
                    target = UserDepartmentMembershipRow(
                        membership_id=str(uuid.uuid4()),
                        user_id=user_id,
                        department_id=department_id,
                        is_primary=True,
                        status=MembershipStatus.ACTIVE.value,
                        revision=0,
                        created_at=timestamp,
                        updated_at=timestamp,
                        created_by=actor_id,
                        updated_by=actor_id,
                    )
                    session.add(target)
                elif not (target.is_primary and target.status == MembershipStatus.ACTIVE.value):
                    target.is_primary = True
                    target.status = MembershipStatus.ACTIVE.value
                    target.revision += 1
                    target.updated_at = timestamp
                    target.updated_by = actor_id
                session.flush()
                return _membership(target)
        except IntegrityError as exc:
            raise DepartmentMembershipIntegrityError("membership_uniqueness_conflict") from exc

    def clear_primary_department(
        self,
        *,
        user_id: str,
        updated_by: str,
        now: datetime | None = None,
    ) -> UserDepartmentMembership | None:
        actor_id = _required(updated_by, code="department_actor_required")
        with self._sessions.begin() as session:
            rows = session.scalars(
                select(UserDepartmentMembershipRow).where(
                    UserDepartmentMembershipRow.user_id == user_id,
                    UserDepartmentMembershipRow.is_primary.is_(True),
                )
            ).all()
            if len(rows) > 1:
                raise DepartmentMembershipIntegrityError("multiple_primary_department_memberships")
            if not rows:
                return None
            row = rows[0]
            row.is_primary = False
            row.revision += 1
            row.updated_at = _utc(now)
            row.updated_by = actor_id
            session.flush()
            return _membership(row)

    def get_assigned_primary_department(self, user_id: str) -> DepartmentReference | None:
        with self._sessions() as session:
            rows = session.scalars(
                select(DepartmentRow)
                .join(
                    UserDepartmentMembershipRow,
                    UserDepartmentMembershipRow.department_id == DepartmentRow.department_id,
                )
                .where(
                    UserDepartmentMembershipRow.user_id == user_id,
                    UserDepartmentMembershipRow.is_primary.is_(True),
                    UserDepartmentMembershipRow.status == MembershipStatus.ACTIVE.value,
                )
            ).all()
            if len(rows) > 1:
                raise DepartmentMembershipIntegrityError("multiple_active_primary_departments")
            return _department_reference(rows[0]) if rows else None

    def get_primary_department(self, user_id: str) -> DepartmentReference | None:
        assigned = self.get_assigned_primary_department(user_id)
        if assigned is None or assigned.status is not DepartmentStatus.ACTIVE:
            return None
        return assigned

    def list_memberships(self, user_id: str) -> tuple[UserDepartmentMembership, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(UserDepartmentMembershipRow)
                .where(UserDepartmentMembershipRow.user_id == user_id)
                .order_by(
                    UserDepartmentMembershipRow.created_at,
                    UserDepartmentMembershipRow.membership_id,
                )
            ).all()
            return tuple(_membership(row) for row in rows)


def _department(row: DepartmentRow) -> Department:
    return Department(
        department_id=row.department_id,
        department_code=row.department_code,
        display_name=row.display_name,
        status=DepartmentStatus(row.status),
        revision=row.revision,
        created_at=_utc(row.created_at),
        updated_at=_utc(row.updated_at),
        created_by=row.created_by,
        updated_by=row.updated_by,
    )


def _department_reference(row: DepartmentRow) -> DepartmentReference:
    return DepartmentReference(
        department_id=row.department_id,
        department_code=row.department_code,
        display_name=row.display_name,
        status=DepartmentStatus(row.status),
    )


def _membership(row: UserDepartmentMembershipRow) -> UserDepartmentMembership:
    return UserDepartmentMembership(
        membership_id=row.membership_id,
        user_id=row.user_id,
        department_id=row.department_id,
        is_primary=row.is_primary,
        status=MembershipStatus(row.status),
        revision=row.revision,
        created_at=_utc(row.created_at),
        updated_at=_utc(row.updated_at),
        created_by=row.created_by,
        updated_by=row.updated_by,
    )


def _required(value: str, *, code: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(code)
    return normalized


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    return current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
