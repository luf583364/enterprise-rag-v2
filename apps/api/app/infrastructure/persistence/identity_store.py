"""SQLAlchemy identity repository shared by SQLite today and MySQL later."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update

from app.domain.identity.models import (
    IdentityPrincipal,
    StoredSession,
    StoredUser,
    UserActivity,
    UserPreferences,
    UserRole,
    normalize_username,
)
from app.domain.identity.departments import DepartmentReference
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.tables import (
    AuthSessionRow,
    UserActivityRow,
    UserPreferenceRow,
    UserRow,
)


class IdentityStore:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions
        self._departments = DepartmentMembershipStore(sessions)

    def create_user(
        self,
        *,
        username: str,
        display_name: str,
        password_hash: str,
        role: UserRole,
        email: str | None,
        department: str | None,
        must_change_password: bool,
        created_by: str | None,
        now: datetime | None = None,
    ) -> StoredUser:
        timestamp = _utc(now)
        row = UserRow(
            user_id=str(uuid.uuid4()),
            username=normalize_username(username),
            display_name=display_name.strip(),
            email=_optional(email),
            department=_optional(department),
            role=role.value,
            password_hash=password_hash,
            is_active=True,
            must_change_password=must_change_password,
            failed_login_count=0,
            created_at=timestamp,
            updated_at=timestamp,
            created_by=created_by,
        )
        with self._sessions.begin() as session:
            session.add(row)
        return self._stored_user(row)

    def get_user(self, user_id: str) -> StoredUser | None:
        with self._sessions() as session:
            row = session.get(UserRow, user_id)
        return self._maybe_user(row)

    def get_primary_department(self, user_id: str) -> DepartmentReference | None:
        """Return the current effective canonical department for authorization."""

        return self._departments.get_primary_department(user_id)

    def get_user_by_username(self, username: str) -> StoredUser | None:
        normalized = normalize_username(username)
        with self._sessions() as session:
            row = session.scalar(select(UserRow).where(UserRow.username == normalized))
        return self._maybe_user(row)

    def list_users(self) -> list[StoredUser]:
        with self._sessions() as session:
            rows = session.scalars(select(UserRow).order_by(UserRow.username)).all()
        return [self._stored_user(row) for row in rows]

    def update_user(
        self, user_id: str, *, now: datetime | None = None, **changes: Any
    ) -> StoredUser | None:
        allowed = {
            "display_name",
            "email",
            "department",
            "phone",
            "position",
            "timezone",
            "language",
            "role",
            "is_active",
            "must_change_password",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"unsupported user fields: {sorted(unknown)}")
        with self._sessions.begin() as session:
            row = session.get(UserRow, user_id)
            if row is None:
                return None
            for key, value in changes.items():
                if key == "role" and isinstance(value, UserRole):
                    value = value.value
                if key in {"email", "department", "phone", "position"}:
                    value = _optional(value)
                if key == "display_name":
                    value = str(value).strip()
                setattr(row, key, value)
            row.updated_at = _utc(now)
        return self._stored_user(row)

    def update_password(
        self,
        user_id: str,
        *,
        password_hash: str,
        must_change_password: bool,
        now: datetime | None = None,
    ) -> StoredUser | None:
        with self._sessions.begin() as session:
            row = session.get(UserRow, user_id)
            if row is None:
                return None
            row.password_hash = password_hash
            row.must_change_password = must_change_password
            row.failed_login_count = 0
            row.locked_until = None
            row.updated_at = _utc(now)
        return self._stored_user(row)

    def record_failed_login(
        self,
        user_id: str,
        *,
        locked_until: datetime | None,
        now: datetime | None = None,
    ) -> None:
        with self._sessions.begin() as session:
            row = session.get(UserRow, user_id)
            if row is None:
                return
            row.failed_login_count += 1
            row.locked_until = locked_until
            row.updated_at = _utc(now)

    def record_login_success(self, user_id: str, *, now: datetime | None = None) -> None:
        timestamp = _utc(now)
        with self._sessions.begin() as session:
            row = session.get(UserRow, user_id)
            if row is None:
                return
            row.failed_login_count = 0
            row.locked_until = None
            row.last_login_at = timestamp
            row.updated_at = timestamp

    def create_session(
        self,
        *,
        user_id: str,
        token_hash: str,
        expires_at: datetime,
        now: datetime | None = None,
    ) -> StoredSession:
        timestamp = _utc(now)
        row = AuthSessionRow(
            session_id=str(uuid.uuid4()),
            token_hash=token_hash,
            user_id=user_id,
            created_at=timestamp,
            expires_at=_utc(expires_at),
            last_seen_at=timestamp,
        )
        with self._sessions.begin() as session:
            session.add(row)
        return _stored_session(row)

    def get_principal_by_token_hash(
        self, token_hash: str, *, now: datetime | None = None
    ) -> IdentityPrincipal | None:
        timestamp = _utc(now)
        with self._sessions() as session:
            result = session.execute(
                select(AuthSessionRow, UserRow)
                .join(UserRow, UserRow.user_id == AuthSessionRow.user_id)
                .where(
                    AuthSessionRow.token_hash == token_hash,
                    AuthSessionRow.revoked_at.is_(None),
                    AuthSessionRow.expires_at > timestamp,
                    UserRow.is_active.is_(True),
                )
            ).first()
            if result is None:
                return None
            auth_session, user = result
            primary_department = self._departments.get_primary_department(user.user_id)
            return IdentityPrincipal(
                user_id=user.user_id,
                username=user.username,
                display_name=user.display_name,
                email=user.email,
                department=(
                    primary_department.display_name
                    if primary_department is not None
                    else user.department
                ),
                role=UserRole(user.role),
                must_change_password=user.must_change_password,
                session_id=auth_session.session_id,
                expires_at=_utc(auth_session.expires_at),
                primary_department_id=(
                    primary_department.department_id if primary_department is not None else None
                ),
                primary_department=primary_department,
            )

    def list_user_sessions(
        self, user_id: str, *, now: datetime | None = None
    ) -> list[StoredSession]:
        """Live sessions only — revoked and expired rows are history, not devices
        the user can still be signed in from."""

        timestamp = _utc(now)
        with self._sessions() as session:
            rows = session.scalars(
                select(AuthSessionRow)
                .where(
                    AuthSessionRow.user_id == user_id,
                    AuthSessionRow.revoked_at.is_(None),
                    AuthSessionRow.expires_at > timestamp,
                )
                .order_by(AuthSessionRow.created_at.desc())
            ).all()
            return [_stored_session(row) for row in rows]

    def record_activity(
        self,
        *,
        user_id: str,
        username: str,
        action: str,
        module: str,
        outcome: str,
        detail: str = "",
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> UserActivity:
        row = UserActivityRow(
            user_id=user_id,
            username=username[:64],
            action=action[:48],
            module=module[:32],
            outcome=outcome[:16],
            detail=detail[:256],
            ip_address=(ip_address or None),
            created_at=_utc(now),
        )
        with self._sessions.begin() as session:
            session.add(row)
            session.flush()
            activity = _user_activity(row)
        return activity

    def list_activity(self, user_id: str, *, limit: int = 50) -> list[UserActivity]:
        with self._sessions() as session:
            rows = session.scalars(
                select(UserActivityRow)
                .where(UserActivityRow.user_id == user_id)
                .order_by(UserActivityRow.created_at.desc(), UserActivityRow.activity_id.desc())
                .limit(limit)
            ).all()
            return [_user_activity(row) for row in rows]

    def get_preferences(self, user_id: str) -> UserPreferences:
        """An absent row means "never saved", which is the same thing as the
        defaults — so callers never have to branch on None."""

        with self._sessions() as session:
            row = session.get(UserPreferenceRow, user_id)
            if row is None:
                return UserPreferences(user_id=user_id)
            return UserPreferences(
                user_id=row.user_id,
                default_kb_id=row.default_kb_id,
                page_size=row.page_size,
                streaming_output=bool(row.streaming_output),
                updated_at=_optional_utc(row.updated_at),
            )

    def upsert_preferences(
        self, user_id: str, *, now: datetime | None = None, **changes: Any
    ) -> UserPreferences:
        allowed = {"default_kb_id", "page_size", "streaming_output"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"unsupported preference fields: {sorted(unknown)}")
        timestamp = _utc(now)
        with self._sessions.begin() as session:
            row = session.get(UserPreferenceRow, user_id)
            if row is None:
                row = UserPreferenceRow(user_id=user_id, updated_at=timestamp)
                session.add(row)
            for key, value in changes.items():
                if key == "default_kb_id":
                    value = _optional(value)
                setattr(row, key, value)
            row.updated_at = timestamp
        return self.get_preferences(user_id)

    def get_session(self, session_id: str) -> StoredSession | None:
        with self._sessions() as session:
            row = session.get(AuthSessionRow, session_id)
            return _stored_session(row) if row is not None else None

    def revoke_session(self, session_id: str, *, now: datetime | None = None) -> None:
        with self._sessions.begin() as session:
            session.execute(
                update(AuthSessionRow)
                .where(AuthSessionRow.session_id == session_id, AuthSessionRow.revoked_at.is_(None))
                .values(revoked_at=_utc(now))
            )

    def revoke_user_sessions(self, user_id: str, *, now: datetime | None = None) -> None:
        with self._sessions.begin() as session:
            session.execute(
                update(AuthSessionRow)
                .where(AuthSessionRow.user_id == user_id, AuthSessionRow.revoked_at.is_(None))
                .values(revoked_at=_utc(now))
            )

    def count_active_admins(self) -> int:
        with self._sessions() as session:
            return int(
                session.scalar(
                    select(func.count())
                    .select_from(UserRow)
                    .where(UserRow.role == UserRole.ADMIN.value, UserRow.is_active.is_(True))
                )
                or 0
            )

    def _stored_user(self, row: UserRow) -> StoredUser:
        primary_department = self._departments.get_assigned_primary_department(row.user_id)
        return _stored_user(row, primary_department=primary_department)

    def _maybe_user(self, row: UserRow | None) -> StoredUser | None:
        return self._stored_user(row) if row is not None else None


def _stored_user(
    row: UserRow, *, primary_department: DepartmentReference | None = None
) -> StoredUser:
    return StoredUser(
        user_id=row.user_id,
        username=row.username,
        display_name=row.display_name,
        email=row.email,
        department=(
            primary_department.display_name if primary_department is not None else row.department
        ),
        role=UserRole(row.role),
        password_hash=row.password_hash,
        is_active=row.is_active,
        must_change_password=row.must_change_password,
        failed_login_count=row.failed_login_count,
        locked_until=_optional_utc(row.locked_until),
        last_login_at=_optional_utc(row.last_login_at),
        created_at=_utc(row.created_at),
        updated_at=_utc(row.updated_at),
        created_by=row.created_by,
        phone=row.phone,
        position=row.position,
        timezone=row.timezone or "Asia/Shanghai",
        language=row.language or "zh-CN",
        primary_department_id=(
            primary_department.department_id if primary_department is not None else None
        ),
        primary_department=primary_department,
    )


def _user_activity(row: UserActivityRow) -> UserActivity:
    return UserActivity(
        activity_id=row.activity_id,
        user_id=row.user_id,
        username=row.username,
        action=row.action,
        module=row.module,
        outcome=row.outcome,
        detail=row.detail,
        ip_address=row.ip_address,
        created_at=_utc(row.created_at),
    )


def _stored_session(row: AuthSessionRow) -> StoredSession:
    return StoredSession(
        session_id=row.session_id,
        user_id=row.user_id,
        created_at=_utc(row.created_at),
        expires_at=_utc(row.expires_at),
        revoked_at=_optional_utc(row.revoked_at),
        last_seen_at=_optional_utc(row.last_seen_at),
    )


def _optional(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    return current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)


def _optional_utc(value: datetime | None) -> datetime | None:
    return _utc(value) if value is not None else None
