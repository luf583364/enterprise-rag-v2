"""Transactional persistence for canonical Department and Membership authority."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Iterator

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.identity.departments import (
    Department,
    DepartmentCodeConflictError,
    DepartmentHierarchyCycleError,
    DepartmentMembershipIntegrityError,
    DepartmentNotFoundError,
    DepartmentReference,
    DepartmentRevisionConflictError,
    DepartmentStatus,
    DepartmentUnavailableError,
    MembershipStatus,
    MembershipType,
    UserDepartmentMembership,
    UserNotFoundError,
    normalize_department_code,
    normalize_department_display_name,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.role_store import RoleStore
from app.infrastructure.persistence.tables import (
    DepartmentMembershipAuditRow,
    DepartmentRow,
    UserDepartmentMembershipRow,
    UserRow,
)


class DepartmentMembershipStore:
    """Atomic organization write boundary.

    `is_primary` stays the V1 projection.  No method touches a Resource Grant,
    ScopeGrant, owner/shared data, or query authorization reader.
    """

    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions
        self._roles = RoleStore(sessions)

    def create_department(
        self,
        *,
        department_code: str,
        display_name: str,
        created_by: str,
        department_id: str | None = None,
        status: DepartmentStatus = DepartmentStatus.ACTIVE,
        parent_id: str | None = None,
        sort_order: int = 0,
        now: datetime | None = None,
    ) -> Department:
        timestamp, actor = _utc(now), _required(created_by, "department_actor_required")
        identifier = _required(department_id or str(uuid.uuid4()), "department_id_required")
        try:
            with self._serialized_write() as session:
                self._validate_parent(session, identifier, parent_id)
                row = DepartmentRow(
                    department_id=identifier,
                    department_code=normalize_department_code(department_code),
                    display_name=normalize_department_display_name(display_name),
                    parent_id=parent_id,
                    status=DepartmentStatus(status).value,
                    sort_order=_sort_order(sort_order),
                    revision=0,
                    created_at=timestamp,
                    updated_at=timestamp,
                    created_by=actor,
                    updated_by=actor,
                )
                session.add(row)
                session.flush()
                self._audit(
                    session,
                    actor=actor,
                    action="DEPARTMENT_CREATED",
                    entity_type="DEPARTMENT",
                    entity_id=row.department_id,
                    reason="Department created",
                    previous={},
                    current=_department_value(row),
                    department_id=row.department_id,
                    new_parent_id=row.parent_id,
                    now=timestamp,
                )
                return _department(row)
        except IntegrityError as exc:
            raise DepartmentCodeConflictError() from exc

    def list_departments(self, *, status: DepartmentStatus | None = None) -> tuple[Department, ...]:
        statement = select(DepartmentRow).order_by(
            DepartmentRow.sort_order, DepartmentRow.department_code
        )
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
        parent_id: str | None = None,
        set_parent: bool = False,
        sort_order: int | None = None,
        now: datetime | None = None,
    ) -> Department | None:
        timestamp, actor = _utc(now), _required(updated_by, "department_actor_required")
        try:
            with self._serialized_write() as session:
                row = _locked(session, DepartmentRow, DepartmentRow.department_id == department_id)
                if row is None:
                    return None
                if row.revision != expected_revision:
                    raise DepartmentRevisionConflictError()
                before = _department_value(row)
                if (
                    department_code is not None
                    and normalize_department_code(department_code) != row.department_code
                ):
                    raise DepartmentMembershipIntegrityError("department_code_immutable")
                if display_name is not None:
                    row.display_name = normalize_department_display_name(display_name)
                if sort_order is not None:
                    row.sort_order = _sort_order(sort_order)
                if set_parent:
                    self._validate_parent(session, row.department_id, parent_id)
                    row.parent_id = parent_id
                if status is not None:
                    row.status = DepartmentStatus(status).value
                after = _department_value(row)
                if after == before:
                    return _department(row)
                row.revision += 1
                row.updated_at, row.updated_by = timestamp, actor
                session.flush()
                if before["status"] != after["status"] or before["parent_id"] != after["parent_id"]:
                    action = (
                        "DEPARTMENT_MOVED"
                        if before["parent_id"] != after["parent_id"]
                        else (
                            "DEPARTMENT_ACTIVATED"
                            if after["status"] == "ACTIVE"
                            else "DEPARTMENT_DEACTIVATED"
                        )
                    )
                    self._audit(
                        session,
                        actor=actor,
                        action=action,
                        entity_type="DEPARTMENT",
                        entity_id=row.department_id,
                        reason="Department lifecycle or hierarchy changed",
                        previous=before,
                        current=after,
                        department_id=row.department_id,
                        old_parent_id=before["parent_id"],
                        new_parent_id=after["parent_id"],
                        now=timestamp,
                    )
                return _department(row)
        except IntegrityError as exc:
            raise DepartmentCodeConflictError() from exc

    def set_primary_department(
        self,
        *,
        user_id: str,
        department_id: str,
        updated_by: str,
        assign_reason: str = "Primary department assigned",
        now: datetime | None = None,
    ) -> UserDepartmentMembership:
        timestamp, actor, reason = (
            _utc(now),
            _required(updated_by, "department_actor_required"),
            _reason(assign_reason),
        )
        with self._serialized_write() as session:
            row, changed, before = self._set_primary(
                session, user_id, department_id, actor, reason, timestamp
            )
            if changed:
                self._audit_membership(
                    session, actor, "PRIMARY_DEPARTMENT_CHANGED", row, reason, before, timestamp
                )
            return _membership(row)

    def clear_primary_department(
        self, *, user_id: str, updated_by: str, now: datetime | None = None
    ) -> UserDepartmentMembership | None:
        timestamp, actor = _utc(now), _required(updated_by, "department_actor_required")
        with self._serialized_write() as session:
            rows = list(
                session.scalars(
                    select(UserDepartmentMembershipRow).where(
                        UserDepartmentMembershipRow.user_id == user_id,
                        UserDepartmentMembershipRow.is_primary.is_(True),
                    )
                ).all()
            )
            if len(rows) > 1:
                raise DepartmentMembershipIntegrityError("multiple_primary_department_memberships")
            if not rows:
                return None
            row, before = rows[0], _membership_value(rows[0])
            row.is_primary, row.membership_type = False, MembershipType.SECONDARY.value
            row.revision += 1
            row.updated_at, row.updated_by = timestamp, actor
            session.flush()
            self._audit_membership(
                session,
                actor,
                "PRIMARY_DEPARTMENT_CHANGED",
                row,
                "Primary department cleared",
                before,
                timestamp,
            )
            return _membership(row)

    def assign_membership(
        self,
        *,
        user_id: str,
        department_id: str,
        membership_type: MembershipType,
        access_enabled: bool,
        valid_from: datetime | None,
        valid_until: datetime | None,
        assigned_by: str,
        assign_reason: str,
        now: datetime | None = None,
    ) -> UserDepartmentMembership:
        timestamp, actor, reason = (
            _utc(now),
            _required(assigned_by, "department_actor_required"),
            _reason(assign_reason),
        )
        start, end = _window(valid_from, valid_until)
        kind = MembershipType(membership_type)
        if kind is MembershipType.PRIMARY:
            _require_current_primary_window(start, end, timestamp)
        with self._serialized_write() as session:
            self._user(session, user_id)
            self._department(session, department_id, active=True)
            existing = session.scalar(
                select(UserDepartmentMembershipRow).where(
                    UserDepartmentMembershipRow.user_id == user_id,
                    UserDepartmentMembershipRow.department_id == department_id,
                )
            )
            if kind is MembershipType.PRIMARY:
                row, changed, before = self._set_primary(
                    session, user_id, department_id, actor, reason, timestamp
                )
                before = before or _membership_value(row)
                changed = (
                    changed
                    or row.access_enabled != bool(access_enabled)
                    or row.valid_from != start
                    or row.valid_until != end
                )
                row.access_enabled, row.valid_from, row.valid_until = (
                    bool(access_enabled),
                    start,
                    end,
                )
                row.assigned_by, row.assign_reason = actor, reason
                if changed:
                    if row.revision == before.get("revision", row.revision):
                        row.revision += 1
                    row.updated_at, row.updated_by = timestamp, actor
                    session.flush()
                    self._audit_membership(
                        session,
                        actor,
                        "DEPARTMENT_MEMBERSHIP_ASSIGNED",
                        row,
                        reason,
                        before,
                        timestamp,
                    )
                return _membership(row)
            if existing is None:
                row = UserDepartmentMembershipRow(
                    membership_id=str(uuid.uuid4()),
                    user_id=user_id,
                    department_id=department_id,
                    is_primary=False,
                    membership_type=MembershipType.SECONDARY.value,
                    access_enabled=bool(access_enabled),
                    valid_from=start,
                    valid_until=end,
                    status=MembershipStatus.ACTIVE.value,
                    assigned_by=actor,
                    assign_reason=reason,
                    revision=0,
                    created_at=timestamp,
                    updated_at=timestamp,
                    created_by=actor,
                    updated_by=actor,
                )
                before: dict[str, object] = {}
                session.add(row)
            else:
                row, before = existing, _membership_value(existing)
                row.is_primary, row.membership_type = False, MembershipType.SECONDARY.value
                row.access_enabled, row.valid_from, row.valid_until = (
                    bool(access_enabled),
                    start,
                    end,
                )
                row.status, row.assigned_by, row.assign_reason = (
                    MembershipStatus.ACTIVE.value,
                    actor,
                    reason,
                )
                row.revision += 1
                row.updated_at, row.updated_by = timestamp, actor
            session.flush()
            self._audit_membership(
                session, actor, "DEPARTMENT_MEMBERSHIP_ASSIGNED", row, reason, before, timestamp
            )
            return _membership(row)

    def update_membership(
        self,
        membership_id: str,
        *,
        expected_revision: int,
        updated_by: str,
        membership_type: MembershipType | None = None,
        access_enabled: bool | None = None,
        status: MembershipStatus | None = None,
        valid_from: datetime | None = None,
        valid_until: datetime | None = None,
        valid_from_set: bool = False,
        valid_until_set: bool = False,
        assign_reason: str | None = None,
        now: datetime | None = None,
    ) -> UserDepartmentMembership | None:
        timestamp, actor, reason = (
            _utc(now),
            _required(updated_by, "department_actor_required"),
            _reason(assign_reason or "Membership updated"),
        )
        with self._serialized_write() as session:
            row = _locked(
                session,
                UserDepartmentMembershipRow,
                UserDepartmentMembershipRow.membership_id == membership_id,
            )
            if row is None:
                return None
            if row.revision != expected_revision:
                raise DepartmentRevisionConflictError()
            before = _membership_value(row)
            kind = (
                MembershipType(membership_type)
                if membership_type is not None
                else MembershipType(row.membership_type)
            )
            start = (
                _utc(valid_from)
                if valid_from_set and valid_from is not None
                else (None if valid_from_set else row.valid_from)
            )
            end = (
                _utc(valid_until)
                if valid_until_set and valid_until is not None
                else (None if valid_until_set else row.valid_until)
            )
            _window(start, end)
            if kind is MembershipType.PRIMARY:
                _require_current_primary_window(start, end, timestamp)
            if kind is MembershipType.PRIMARY and not row.is_primary:
                row, _, _ = self._set_primary(
                    session, row.user_id, row.department_id, actor, reason, timestamp
                )
            elif kind is MembershipType.SECONDARY:
                row.is_primary, row.membership_type = False, MembershipType.SECONDARY.value
            if access_enabled is not None:
                row.access_enabled = bool(access_enabled)
            if status is not None:
                row.status = MembershipStatus(status).value
            row.valid_from, row.valid_until, row.assign_reason = start, end, reason
            after = _membership_value(row)
            if after == before:
                return _membership(row)
            if row.revision == before["revision"]:
                row.revision += 1
            row.updated_at, row.updated_by = timestamp, actor
            session.flush()
            action = (
                "DEPARTMENT_MEMBERSHIP_REVOKED"
                if row.status == MembershipStatus.INACTIVE.value
                else "DEPARTMENT_MEMBERSHIP_UPDATED"
            )
            self._audit_membership(session, actor, action, row, reason, before, timestamp)
            return _membership(row)

    def revoke_membership(
        self,
        membership_id: str,
        *,
        expected_revision: int,
        updated_by: str,
        reason: str,
        now: datetime | None = None,
    ) -> UserDepartmentMembership | None:
        return self.update_membership(
            membership_id,
            expected_revision=expected_revision,
            updated_by=updated_by,
            status=MembershipStatus.INACTIVE,
            assign_reason=reason,
            now=now,
        )

    # Frozen V1 compatibility: validity/access_enabled do not enter this query.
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
            return _reference(rows[0]) if rows else None

    def get_primary_department(self, user_id: str) -> DepartmentReference | None:
        item = self.get_assigned_primary_department(user_id)
        return item if item is not None and item.status is DepartmentStatus.ACTIVE else None

    def list_memberships(self, user_id: str) -> tuple[UserDepartmentMembership, ...]:
        with self._sessions() as session:
            return tuple(
                _membership(row)
                for row in session.scalars(
                    select(UserDepartmentMembershipRow)
                    .where(UserDepartmentMembershipRow.user_id == user_id)
                    .order_by(
                        UserDepartmentMembershipRow.created_at,
                        UserDepartmentMembershipRow.membership_id,
                    )
                ).all()
            )

    def list_effective_memberships(
        self, user_id: str, *, now: datetime | None = None
    ) -> tuple[UserDepartmentMembership, ...]:
        timestamp = _utc(now)
        with self._sessions() as session:
            rows = session.scalars(
                select(UserDepartmentMembershipRow)
                .join(
                    DepartmentRow,
                    DepartmentRow.department_id == UserDepartmentMembershipRow.department_id,
                )
                .join(UserRow, UserRow.user_id == UserDepartmentMembershipRow.user_id)
                .where(
                    UserDepartmentMembershipRow.user_id == user_id,
                    UserDepartmentMembershipRow.status == "ACTIVE",
                    DepartmentRow.status == "ACTIVE",
                    UserRow.status == "ACTIVE",
                    UserRow.is_active.is_(True),
                    or_(
                        UserDepartmentMembershipRow.valid_from.is_(None),
                        UserDepartmentMembershipRow.valid_from <= timestamp,
                    ),
                    or_(
                        UserDepartmentMembershipRow.valid_until.is_(None),
                        UserDepartmentMembershipRow.valid_until > timestamp,
                    ),
                )
            ).all()
            return tuple(_membership(row) for row in rows)

    def _set_primary(
        self,
        session: Session,
        user_id: str,
        department_id: str,
        actor: str,
        reason: str,
        timestamp: datetime,
    ) -> tuple[UserDepartmentMembershipRow, bool, dict[str, object]]:
        self._user(session, user_id)
        self._department(session, department_id, active=True)
        target = session.scalar(
            select(UserDepartmentMembershipRow).where(
                UserDepartmentMembershipRow.user_id == user_id,
                UserDepartmentMembershipRow.department_id == department_id,
            )
        )
        before = _membership_value(target)
        changed = False
        for old in session.scalars(
            select(UserDepartmentMembershipRow).where(
                UserDepartmentMembershipRow.user_id == user_id,
                UserDepartmentMembershipRow.is_primary.is_(True),
                UserDepartmentMembershipRow.department_id != department_id,
            )
        ).all():
            old.is_primary, old.membership_type = False, MembershipType.SECONDARY.value
            old.revision += 1
            old.updated_at, old.updated_by = timestamp, actor
            changed = True
        if target is None:
            target = UserDepartmentMembershipRow(
                membership_id=str(uuid.uuid4()),
                user_id=user_id,
                department_id=department_id,
                is_primary=True,
                membership_type=MembershipType.PRIMARY.value,
                access_enabled=False,
                valid_from=None,
                valid_until=None,
                status=MembershipStatus.ACTIVE.value,
                assigned_by=actor,
                assign_reason=reason,
                revision=0,
                created_at=timestamp,
                updated_at=timestamp,
                created_by=actor,
                updated_by=actor,
            )
            session.add(target)
            changed = True
        elif not (
            target.is_primary
            and target.membership_type == MembershipType.PRIMARY.value
            and target.status == "ACTIVE"
        ):
            target.is_primary, target.membership_type, target.status = (
                True,
                MembershipType.PRIMARY.value,
                "ACTIVE",
            )
            target.revision += 1
            target.updated_at, target.updated_by, target.assigned_by, target.assign_reason = (
                timestamp,
                actor,
                actor,
                reason,
            )
            changed = True
        session.flush()
        return target, changed, before

    def _audit_membership(
        self,
        session: Session,
        actor: str,
        action: str,
        row: UserDepartmentMembershipRow,
        reason: str,
        previous: dict[str, object],
        timestamp: datetime,
    ) -> None:
        self._audit(
            session,
            actor=actor,
            action=action,
            entity_type="MEMBERSHIP",
            entity_id=row.membership_id,
            department_id=row.department_id,
            target_user_id=row.user_id,
            membership_id=row.membership_id,
            reason=reason,
            previous=previous,
            current=_membership_value(row),
            now=timestamp,
        )

    def _audit(
        self,
        session: Session,
        *,
        actor: str,
        action: str,
        entity_type: str,
        entity_id: str,
        reason: str,
        previous: dict[str, object],
        current: dict[str, object],
        now: datetime,
        department_id: str | None = None,
        target_user_id: str | None = None,
        membership_id: str | None = None,
        old_parent_id: str | None = None,
        new_parent_id: str | None = None,
    ) -> None:
        revision = self._roles.increment_revision_in_session(
            session, actor_user_id=actor, reason=reason, now=now
        )
        session.add(
            DepartmentMembershipAuditRow(
                audit_id=str(uuid.uuid4()),
                entity_type=entity_type,
                entity_id=entity_id,
                action=action,
                actor_user_id=actor,
                department_id=department_id,
                target_user_id=target_user_id,
                membership_id=membership_id,
                old_parent_id=old_parent_id,
                new_parent_id=new_parent_id,
                previous_value_json=previous,
                new_value_json=current,
                reason=reason,
                authorization_revision=revision,
                created_at=now,
            )
        )
        session.flush()

    @staticmethod
    def _user(session: Session, user_id: str) -> UserRow:
        row = session.get(UserRow, user_id)
        if row is None:
            raise UserNotFoundError()
        return row

    @staticmethod
    def _department(session: Session, department_id: str, *, active: bool) -> DepartmentRow:
        row = session.get(DepartmentRow, department_id)
        if row is None:
            raise DepartmentNotFoundError()
        if active and row.status != "ACTIVE":
            raise DepartmentUnavailableError()
        return row

    def _validate_parent(self, session: Session, department_id: str, parent_id: str | None) -> None:
        if parent_id is None:
            return
        if parent_id == department_id:
            raise DepartmentHierarchyCycleError()
        cursor = session.get(DepartmentRow, parent_id)
        if cursor is None:
            raise DepartmentNotFoundError()
        seen = {department_id}
        while cursor is not None:
            if cursor.department_id in seen:
                raise DepartmentHierarchyCycleError()
            seen.add(cursor.department_id)
            cursor = session.get(DepartmentRow, cursor.parent_id) if cursor.parent_id else None

    @contextmanager
    def _serialized_write(self) -> Iterator[Session]:
        session = self._sessions()
        try:
            if session.get_bind().dialect.name == "sqlite":
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            else:
                session.connection(execution_options={"isolation_level": "SERIALIZABLE"})
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


def _locked(session: Session, row_type, condition):
    statement = select(row_type).where(condition)
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    return session.scalar(statement)


def _department(row: DepartmentRow) -> Department:
    return Department(
        row.department_id,
        row.department_code,
        row.display_name,
        DepartmentStatus(row.status),
        row.parent_id,
        int(row.sort_order),
        int(row.revision),
        _utc(row.created_at),
        _utc(row.updated_at),
        row.created_by,
        row.updated_by,
    )


def _reference(row: DepartmentRow) -> DepartmentReference:
    return DepartmentReference(
        row.department_id,
        row.department_code,
        row.display_name,
        DepartmentStatus(row.status),
        row.parent_id,
        int(row.sort_order),
    )


def _membership(row: UserDepartmentMembershipRow) -> UserDepartmentMembership:
    return UserDepartmentMembership(
        row.membership_id,
        row.user_id,
        row.department_id,
        bool(row.is_primary),
        MembershipType(row.membership_type),
        bool(row.access_enabled),
        MembershipStatus(row.status),
        _utc(row.valid_from) if row.valid_from else None,
        _utc(row.valid_until) if row.valid_until else None,
        row.assigned_by,
        row.assign_reason,
        int(row.revision),
        _utc(row.created_at),
        _utc(row.updated_at),
        row.created_by,
        row.updated_by,
    )


def _department_value(row: DepartmentRow) -> dict[str, object]:
    return {
        "department_code": row.department_code,
        "display_name": row.display_name,
        "parent_id": row.parent_id,
        "status": row.status,
        "sort_order": int(row.sort_order),
        "revision": int(row.revision),
    }


def _membership_value(row: UserDepartmentMembershipRow | None) -> dict[str, object]:
    if row is None:
        return {}
    return {
        "membership_type": row.membership_type,
        "access_enabled": bool(row.access_enabled),
        "status": row.status,
        "valid_from": _utc(row.valid_from).isoformat() if row.valid_from else None,
        "valid_until": _utc(row.valid_until).isoformat() if row.valid_until else None,
        "is_primary": bool(row.is_primary),
        "revision": int(row.revision),
    }


def _required(value: str, code: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ValueError(code)
    return result


def _reason(value: str) -> str:
    return _required(value, "membership_reason_required")[:256]


def _sort_order(value: int) -> int:
    result = int(value)
    if result < 0:
        raise ValueError("department_sort_order_invalid")
    return result


def _window(
    start: datetime | None, end: datetime | None
) -> tuple[datetime | None, datetime | None]:
    normalized_start = _utc(start) if start else None
    normalized_end = _utc(end) if end else None
    if normalized_start and normalized_end and normalized_end <= normalized_start:
        raise DepartmentMembershipIntegrityError("invalid_membership_validity_window")
    return normalized_start, normalized_end


def _require_current_primary_window(
    valid_from: datetime | None,
    valid_until: datetime | None,
    now: datetime,
) -> None:
    """V1 QUERY reads is_primary but not membership validity windows."""
    if (valid_from is not None and valid_from > now) or (
        valid_until is not None and valid_until <= now
    ):
        raise DepartmentMembershipIntegrityError("primary_membership_must_be_currently_effective")


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    return current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
