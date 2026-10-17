"""SQLAlchemy identity repository shared by SQLite today and MySQL later."""

from __future__ import annotations

import hashlib
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Iterator, Sequence

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.orm import Session

from app.domain.identity.models import (
    IdentityPrincipal,
    PurgeBlocker,
    PurgeEligibility,
    PurgeResult,
    StoredSession,
    StoredUser,
    UserActivity,
    UserDirectory,
    UserPreferences,
    UserRole,
    UserStatus,
    normalize_username,
)
from app.domain.identity.departments import DepartmentReference
from app.infrastructure.persistence.db import Base, SessionFactory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.role_store import RoleStore, RoleStoreConflict
from app.infrastructure.persistence.tables import (
    AuthSessionRow,
    DepartmentRow,
    RoleRow,
    UserActivityRow,
    UserDepartmentMembershipRow,
    UserPreferenceRow,
    UserRow,
)


class IdentityStoreConflict(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        eligibility: PurgeEligibility | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.eligibility = eligibility


_CURRENT_OWNERSHIP_REFERENCES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("knowledge_bases", ("owner_actor_id",)),
    ("chat_sessions", ("owner_actor_id",)),
    ("chat_attachment_catalog", ("actor_id",)),
)

_HISTORICAL_REFERENCES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("chat_messages", ("actor_id",)),
    ("departments", ("created_by", "updated_by")),
    ("entity_registry_audit", ("actor_id",)),
    ("entity_registry_runtime_pointer", ("updated_by",)),
    ("pending_route_states", ("actor_id",)),
    ("report_export_artifacts", ("created_by", "artifact_requested_by")),
    ("report_snapshots", ("created_by",)),
    ("restricted_replay_access_audit", ("actor_id",)),
    ("restricted_replay_snapshots", ("actor_id",)),
    ("analysis_shadow_reviews", ("reviewer_actor_id",)),
    ("user_department_memberships", ("created_by", "updated_by")),
    ("knowledge_base_access_grants", ("created_by", "updated_by")),
    ("knowledge_base_profile_drafts", ("created_by",)),
    ("knowledge_base_profile_versions", ("approved_by",)),
    ("knowledge_base_activation_events", ("actor_id",)),
)

_LIFECYCLE_AUDIT_ACTIONS = (
    "USER_DEACTIVATED",
    "USER_REACTIVATED",
    "USER_ARCHIVED",
    "USER_RESTORED",
    "USER_ROLE_ASSIGNED",
    "USER_ROLE_REVOKED",
    "USER_ROLE_ASSIGNMENT_UPDATED",
    "USER_ROLE_CHANGED",
)


class IdentityStore:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions
        self._departments = DepartmentMembershipStore(sessions)
        self.roles = RoleStore(sessions)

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
            status=UserStatus.ACTIVE.value,
            is_active=True,
            status_changed_at=timestamp,
            status_changed_by=created_by,
            must_change_password=must_change_password,
            failed_login_count=0,
            created_at=timestamp,
            updated_at=timestamp,
            created_by=created_by,
        )
        with self._serialized_write() as session:
            session.add(row)
            session.flush()
            formal_role = session.scalar(select(RoleRow).where(RoleRow.role_key == role.value))
            if formal_role is None:
                raise IdentityStoreConflict(
                    "ROLE_NOT_FOUND",
                    "initial builtin role is not registered",
                )
            assignment = self.roles.assign_role_in_session(
                session,
                user_id=row.user_id,
                role_id=formal_role.role_id,
                valid_from=None,
                valid_until=None,
                assigned_by=created_by or row.user_id,
                reason="Initial builtin role assignment",
                now=timestamp,
            )
            self.roles.project_builtin_role_in_session(
                session,
                user_id=row.user_id,
                now=timestamp,
            )
            revision = self.roles.increment_revision_in_session(
                session,
                actor_user_id=created_by or row.user_id,
                reason="Initial builtin role assignment",
                now=timestamp,
            )
            self._add_activity(
                session,
                user_id=row.user_id,
                username=row.username,
                action="USER_ROLE_ASSIGNED",
                module="role_authorization",
                outcome="ok",
                detail="initial builtin role assigned",
                ip_address=None,
                actor_user_id=created_by or row.user_id,
                previous_status=None,
                new_status=UserStatus.ACTIVE,
                reason="Initial builtin role assignment",
                metadata={
                    "assignment_id": assignment.assignment_id,
                    "role_id": formal_role.role_id,
                    "role_key": formal_role.role_key,
                    "authorization_revision": revision,
                },
                now=timestamp,
            )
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

    def list_user_directory(
        self,
        *,
        statuses: Sequence[UserStatus],
        query: str = "",
        page: int = 1,
        page_size: int = 50,
        now: datetime | None = None,
    ) -> UserDirectory:
        normalized_query = str(query or "").strip().casefold()
        search_filter = None
        if normalized_query:
            pattern = f"%{normalized_query}%"
            department_match = exists(
                select(UserDepartmentMembershipRow.membership_id)
                .join(
                    DepartmentRow,
                    DepartmentRow.department_id == UserDepartmentMembershipRow.department_id,
                )
                .where(
                    UserDepartmentMembershipRow.user_id == UserRow.user_id,
                    or_(
                        func.lower(DepartmentRow.department_code).like(pattern),
                        func.lower(DepartmentRow.display_name).like(pattern),
                    ),
                )
            )
            search_filter = or_(
                func.lower(UserRow.username).like(pattern),
                func.lower(UserRow.display_name).like(pattern),
                func.lower(func.coalesce(UserRow.email, "")).like(pattern),
                func.lower(func.coalesce(UserRow.department, "")).like(pattern),
                department_match,
            )
        base_filters = [search_filter] if search_filter is not None else []
        status_values = tuple(status.value for status in statuses)
        with self._sessions() as session:
            total = int(
                session.scalar(
                    select(func.count())
                    .select_from(UserRow)
                    .where(*base_filters, UserRow.status.in_(status_values))
                )
                or 0
            )
            rows = session.scalars(
                select(UserRow)
                .where(*base_filters, UserRow.status.in_(status_values))
                .order_by(UserRow.username)
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
            grouped = session.execute(
                select(UserRow.status, func.count()).where(*base_filters).group_by(UserRow.status)
            ).all()
            timestamp = _utc(now)
            locked_count = int(
                session.scalar(
                    select(func.count())
                    .select_from(UserRow)
                    .where(
                        *base_filters,
                        UserRow.status != UserStatus.ARCHIVED.value,
                        UserRow.locked_until.is_not(None),
                        UserRow.locked_until > timestamp,
                    )
                )
                or 0
            )
            active_admin_count = self._count_active_admins(session)
        counts = {status: 0 for status in UserStatus}
        for value, count in grouped:
            counts[UserStatus(value)] = int(count)
        return UserDirectory(
            users=tuple(self._stored_user(row) for row in rows),
            total=total,
            page=page,
            page_size=page_size,
            status_counts=counts,
            active_admin_count=active_admin_count,
            locked_count=locked_count,
        )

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
            "status",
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
                if key == "status" and isinstance(value, UserStatus):
                    value = value.value
                setattr(row, key, value)
            timestamp = _utc(now)
            if "status" in changes:
                row.is_active = row.status == UserStatus.ACTIVE.value
                row.status_changed_at = timestamp
            elif "is_active" in changes:
                row.status = (
                    UserStatus.ACTIVE.value if bool(row.is_active) else UserStatus.DISABLED.value
                )
                row.status_changed_at = timestamp
            row.updated_at = timestamp
        return self._stored_user(row)

    def update_user_as_platform_manager(
        self,
        *,
        actor_user_id: str,
        user_id: str,
        now: datetime | None = None,
        **changes: Any,
    ) -> StoredUser:
        """Edit profile fields and route legacy role writes through formal assignments."""

        allowed = {"display_name", "email", "phone", "position", "role"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"unsupported administrator user fields: {sorted(unknown)}")
        timestamp = _utc(now)
        with self._serialized_write() as session:
            active_manager_ids = self._locked_active_platform_manager_ids(session)
            if actor_user_id not in active_manager_ids:
                raise IdentityStoreConflict(
                    "ACTOR_NOT_ACTIVE_ADMIN",
                    "an active platform manager is required",
                )
            row = self._locked_user(session, user_id)
            if row is None:
                raise IdentityStoreConflict("USER_NOT_FOUND", "user not found")
            previous_role = row.role
            requested_role = changes.pop("role", None)
            for key, value in changes.items():
                if key in {"email", "phone", "position"}:
                    value = _optional(value)
                if key == "display_name":
                    value = str(value).strip()
                setattr(row, key, value)
            row.updated_at = timestamp
            if requested_role is not None:
                role_key = (
                    requested_role.value
                    if isinstance(requested_role, UserRole)
                    else str(requested_role)
                )
                formal_role = session.scalar(select(RoleRow).where(RoleRow.role_key == role_key))
                if formal_role is None:
                    raise IdentityStoreConflict("ROLE_NOT_FOUND", "role not found")
                try:
                    assignment, removed, changed = self.roles.replace_builtin_role_in_session(
                        session,
                        user_id=row.user_id,
                        role_id=formal_role.role_id,
                        assigned_by=actor_user_id,
                        reason="Legacy user role compatibility update",
                        now=timestamp,
                    )
                    if changed:
                        session.flush()
                        if not self.roles.active_platform_manager_anchor_ids_in_session(
                            session,
                            timestamp,
                        ):
                            raise RoleStoreConflict(
                                "LAST_PLATFORM_MANAGER",
                                "at least one active platform manager is required",
                            )
                        revision = self.roles.increment_revision_in_session(
                            session,
                            actor_user_id=actor_user_id,
                            reason="Legacy user role compatibility update",
                            now=timestamp,
                        )
                        self._add_activity(
                            session,
                            user_id=row.user_id,
                            username=row.username,
                            action="USER_ROLE_CHANGED",
                            module="role_authorization",
                            outcome="ok",
                            detail="compatibility builtin role changed",
                            ip_address=None,
                            actor_user_id=actor_user_id,
                            previous_status=UserStatus(row.status),
                            new_status=UserStatus(row.status),
                            reason="Legacy user role compatibility update",
                            metadata={
                                "previous_role": previous_role,
                                "new_role": row.role,
                                "removed_assignment_ids": [item.assignment_id for item in removed],
                                "assignment_id": assignment.assignment_id,
                                "authorization_revision": revision,
                            },
                            now=timestamp,
                        )
                except RoleStoreConflict as exc:
                    if exc.code == "LAST_PLATFORM_MANAGER":
                        raise IdentityStoreConflict(
                            "LAST_ACTIVE_ADMIN",
                            "at least one active platform manager is required",
                        ) from exc
                    raise IdentityStoreConflict(exc.code, str(exc)) from exc
            if row.role != previous_role and requested_role is None:
                self._add_activity(
                    session,
                    user_id=row.user_id,
                    username=row.username,
                    action="USER_ROLE_CHANGED",
                    module="人员管理",
                    outcome="ok",
                    detail="兼容角色已变更",
                    ip_address=None,
                    actor_user_id=actor_user_id,
                    previous_status=UserStatus(row.status),
                    new_status=UserStatus(row.status),
                    reason="管理员修改兼容角色",
                    metadata={"previous_role": previous_role, "new_role": row.role},
                    now=timestamp,
                )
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

    def create_session(
        self,
        *,
        user_id: str,
        token_hash: str,
        expires_at: datetime,
        now: datetime | None = None,
        verified_password_hash: str | None = None,
        replacement_password_hash: str | None = None,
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
            if verified_password_hash is not None:
                values = dict(
                    failed_login_count=0,
                    locked_until=None,
                    last_login_at=timestamp,
                    updated_at=timestamp,
                )
                if replacement_password_hash is not None:
                    values["password_hash"] = replacement_password_hash
                result = session.execute(
                    update(UserRow)
                    .where(
                        UserRow.user_id == user_id,
                        UserRow.password_hash == verified_password_hash,
                        UserRow.status == UserStatus.ACTIVE.value,
                        UserRow.is_active.is_(True),
                        or_(UserRow.locked_until.is_(None), UserRow.locked_until <= timestamp),
                    )
                    .values(**values)
                )
                if result.rowcount != 1:
                    raise IdentityStoreConflict(
                        "login_credentials_changed", "login credentials changed"
                    )
            elif replacement_password_hash is not None:
                raise ValueError("password replacement requires verified credentials")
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
                    UserRow.status == UserStatus.ACTIVE.value,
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
                status=UserStatus(user.status),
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
        actor_user_id: str | None = None,
        previous_status: UserStatus | None = None,
        new_status: UserStatus | None = None,
        reason: str | None = None,
        metadata: dict[str, Any] | None = None,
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
            actor_user_id=actor_user_id,
            previous_status=previous_status.value if previous_status is not None else None,
            new_status=new_status.value if new_status is not None else None,
            reason=_optional(reason),
            metadata_json=dict(metadata or {}),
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

    def transition_user_status(
        self,
        *,
        actor_user_id: str,
        user_id: str,
        allowed_from: Sequence[UserStatus],
        target_status: UserStatus,
        action: str,
        reason: str,
        forbid_self: bool,
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> StoredUser:
        timestamp = _utc(now)
        with self._serialized_write() as session:
            active_admin_ids = self._locked_active_platform_manager_ids(session)
            if actor_user_id not in active_admin_ids:
                raise IdentityStoreConflict(
                    "ACTOR_NOT_ACTIVE_ADMIN",
                    "an active administrator is required",
                )
            row = self._locked_user(session, user_id)
            if row is None:
                raise IdentityStoreConflict("USER_NOT_FOUND", "user not found")
            current_status = UserStatus(row.status)
            if current_status is target_status:
                return self._stored_user(row)
            if current_status not in set(allowed_from):
                raise IdentityStoreConflict(
                    "INVALID_STATUS_TRANSITION",
                    f"cannot transition {current_status.value} to {target_status.value}",
                )
            if forbid_self and actor_user_id == user_id:
                raise IdentityStoreConflict(
                    "CURRENT_USER_PROTECTED",
                    "cannot change the current administrator lifecycle",
                )
            row.status = target_status.value
            row.is_active = target_status is UserStatus.ACTIVE
            row.status_changed_at = timestamp
            row.status_changed_by = actor_user_id
            row.updated_at = timestamp
            if target_status is not UserStatus.ACTIVE:
                session.execute(
                    update(AuthSessionRow)
                    .where(
                        AuthSessionRow.user_id == user_id,
                        AuthSessionRow.revoked_at.is_(None),
                    )
                    .values(revoked_at=timestamp)
                )
            session.flush()
            if not self.roles.active_platform_manager_anchor_ids_in_session(session, timestamp):
                raise IdentityStoreConflict(
                    "LAST_ACTIVE_ADMIN",
                    "at least one active platform manager is required",
                )
            revision = self.roles.increment_revision_in_session(
                session,
                actor_user_id=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            self._add_activity(
                session,
                user_id=user_id,
                username=row.username,
                action=action,
                module="人员管理",
                outcome="ok",
                detail=reason,
                ip_address=ip_address,
                actor_user_id=actor_user_id,
                previous_status=current_status,
                new_status=target_status,
                reason=reason,
                metadata={
                    "transition": f"{current_status.value}->{target_status.value}",
                    "authorization_revision": revision,
                },
                now=timestamp,
            )
        updated = self.get_user(user_id)
        if updated is None:  # pragma: no cover - transaction invariant
            raise IdentityStoreConflict("USER_NOT_FOUND", "user not found")
        return updated

    def check_purge_eligibility(self, *, actor_user_id: str, user_id: str) -> PurgeEligibility:
        with self._sessions() as session:
            row = session.get(UserRow, user_id)
            if row is None:
                raise IdentityStoreConflict("USER_NOT_FOUND", "user not found")
            return self._purge_eligibility(session, actor_user_id=actor_user_id, row=row)

    def purge_user(
        self,
        *,
        actor_user_id: str,
        user_id: str,
        reason: str,
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> PurgeResult:
        timestamp = _utc(now)
        with self._serialized_write() as session:
            active_admin_ids = self._locked_active_platform_manager_ids(session)
            if actor_user_id not in active_admin_ids:
                raise IdentityStoreConflict(
                    "ACTOR_NOT_ACTIVE_ADMIN",
                    "an active administrator is required",
                )
            row = self._locked_user(session, user_id)
            if row is None:
                raise IdentityStoreConflict("USER_NOT_FOUND", "user not found")
            eligibility = self._purge_eligibility(
                session,
                actor_user_id=actor_user_id,
                row=row,
                lock_references=True,
            )
            if not eligibility.eligible:
                raise IdentityStoreConflict(
                    "PURGE_BLOCKED",
                    "user is not eligible for permanent purge",
                    eligibility=eligibility,
                )
            self.roles.revoke_user_assignments_for_purge_in_session(
                session,
                user_id=user_id,
                actor_user_id=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            username_hash = hashlib.sha256(row.username.encode("utf-8")).hexdigest()
            anonymized_username = f"sha256:{username_hash[:16]}"
            session.execute(
                update(UserActivityRow)
                .where(UserActivityRow.user_id == user_id)
                .values(username=anonymized_username)
            )
            session.execute(delete(UserRow).where(UserRow.user_id == user_id))
            activity = self._add_activity(
                session,
                user_id=user_id,
                username=anonymized_username,
                action="USER_PURGED",
                module="人员管理",
                outcome="ok",
                detail="账号已永久清除",
                ip_address=ip_address,
                actor_user_id=actor_user_id,
                previous_status=UserStatus.ARCHIVED,
                new_status=None,
                reason=reason,
                metadata={
                    "eligibility": "eligible",
                    "blocker_count": 0,
                    "username_sha256": username_hash,
                },
                now=timestamp,
            )
            session.flush()
            result = PurgeResult(
                target_user_id=user_id,
                audit_activity_id=activity.activity_id,
            )
        return result

    def count_active_admins(self) -> int:
        with self._sessions() as session:
            return self._count_active_admins(session)

    def get_authorization_revision(self) -> int:
        """Return the independent formal authorization-state revision."""

        return self.roles.get_authorization_revision()

    @contextmanager
    def _serialized_write(self) -> Iterator[Session]:
        session = self._sessions()
        try:
            bind = session.get_bind()
            if bind.dialect.name == "sqlite":
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            else:
                # Purge checks include non-FK string references. SERIALIZABLE
                # makes a concurrent phantom insert abort rather than silently
                # creating a reference after the zero-footprint check.
                session.connection(execution_options={"isolation_level": "SERIALIZABLE"})
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def _locked_user(session: Session, user_id: str) -> UserRow | None:
        statement = select(UserRow).where(UserRow.user_id == user_id)
        if session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        return session.scalar(statement)

    def _locked_active_platform_manager_ids(self, session: Session) -> list[str]:
        return list(self.roles.active_platform_manager_ids_in_session(session))

    def _count_active_admins(self, session: Session) -> int:
        return len(self.roles.active_platform_manager_ids_in_session(session))

    def _purge_eligibility(
        self,
        session: Session,
        *,
        actor_user_id: str,
        row: UserRow,
        lock_references: bool = False,
    ) -> PurgeEligibility:
        blockers: list[PurgeBlocker] = []
        current_status = UserStatus(row.status)

        def add(code: str, message: str, count: int | None = None) -> None:
            blockers.append(PurgeBlocker(code=code, message=message, count=count))

        if row.user_id == actor_user_id:
            add("CURRENT_USER", "当前登录账号不能永久清除")
        if row.created_by is None:
            add("PROTECTED_BOOTSTRAP_ACCOUNT", "引导管理员或受保护账号不能永久清除")
        if current_status is not UserStatus.ARCHIVED:
            add("NOT_ARCHIVED", "账号必须先归档")
        active_manager_ids = self.roles.active_platform_manager_ids_in_session(session)
        if row.user_id in active_manager_ids and len(active_manager_ids) <= 1:
            add("LAST_ACTIVE_ADMIN", "最后一个有效平台管理员不能永久清除")
        if row.last_login_at is not None:
            add("HAS_LOGIN_HISTORY", "该账号已经成功登录过", 1)

        direct_checks = (
            (
                "HAS_ROLE_ASSIGNMENTS",
                "该账号仍存在正式角色分配",
                "user_role_assignments",
                ("user_id",),
            ),
            (
                "HAS_AUTH_SESSION_HISTORY",
                "该账号存在认证会话历史",
                "auth_sessions",
                ("user_id",),
            ),
            (
                "HAS_DEPARTMENT_HISTORY",
                "该账号存在部门归属历史",
                "user_department_memberships",
                ("user_id",),
            ),
            (
                "HAS_USER_PREFERENCES",
                "该账号存在已保存的个人偏好",
                "user_preferences",
                ("user_id",),
            ),
        )
        # Formal assignments are revoked and audited by the purge transaction
        # immediately before deleting the user. They are therefore teardown
        # work, not retained usage footprint; every other reference remains a
        # hard blocker, including Department history.
        direct_checks = tuple(item for item in direct_checks if item[0] != "HAS_ROLE_ASSIGNMENTS")
        for code, message, table_name, columns in direct_checks:
            count = self._reference_count(
                session,
                table_name,
                columns,
                row.user_id,
                lock=lock_references,
            )
            if count:
                add(code, message, count)

        # Lifecycle-only events are retained after purge as historical facts,
        # but they are not usage footprint. Other account activity (login,
        # profile, password, preferences, etc.) remains a hard retention block.
        account_audit_count = int(
            session.scalar(
                select(func.count())
                .select_from(UserActivityRow)
                .where(
                    UserActivityRow.user_id == row.user_id,
                    UserActivityRow.action.not_in(_LIFECYCLE_AUDIT_ACTIONS),
                )
            )
            or 0
        )
        if account_audit_count:
            add(
                "HAS_ACCOUNT_AUDIT",
                "该账号存在必须保留的非生命周期活动审计",
                account_audit_count,
            )

        ownership_count = self._reference_group_count(
            session,
            _CURRENT_OWNERSHIP_REFERENCES,
            row.user_id,
            lock=lock_references,
        )
        if ownership_count:
            add("HAS_CURRENT_OWNERSHIP", "该账号仍持有业务对象", ownership_count)

        history_count = self._reference_group_count(
            session,
            _HISTORICAL_REFERENCES,
            row.user_id,
            lock=lock_references,
        )
        if history_count:
            add("HAS_HISTORICAL_REFERENCES", "该账号仍被历史事实引用", history_count)

        created_users = int(
            session.scalar(
                select(func.count()).select_from(UserRow).where(UserRow.created_by == row.user_id)
            )
            or 0
        )
        if created_users:
            add("CREATED_OTHER_USERS", "该账号创建过其他人员账号", created_users)

        return PurgeEligibility(
            eligible=not blockers,
            target_user_id=row.user_id,
            current_status=current_status,
            blockers=tuple(blockers),
        )

    @staticmethod
    def _reference_count(
        session: Session,
        table_name: str,
        columns: Sequence[str],
        user_id: str,
        *,
        lock: bool,
    ) -> int:
        table = Base.metadata.tables.get(table_name)
        if table is None:
            return 0
        predicates = [table.c[name] == user_id for name in columns if name in table.c]
        if not predicates:
            return 0
        if lock and session.get_bind().dialect.name != "sqlite":
            statement = (
                select(table.c[next(iter(table.primary_key.columns)).name])
                .where(or_(*predicates))
                .with_for_update()
            )
            return len(session.execute(statement).all())
        return int(
            session.scalar(select(func.count()).select_from(table).where(or_(*predicates))) or 0
        )

    def _reference_group_count(
        self,
        session: Session,
        references: Sequence[tuple[str, Sequence[str]]],
        user_id: str,
        *,
        lock: bool,
    ) -> int:
        return sum(
            self._reference_count(session, table, columns, user_id, lock=lock)
            for table, columns in references
        )

    @staticmethod
    def _add_activity(
        session: Session,
        *,
        user_id: str,
        username: str,
        action: str,
        module: str,
        outcome: str,
        detail: str,
        ip_address: str | None,
        actor_user_id: str | None,
        previous_status: UserStatus | None,
        new_status: UserStatus | None,
        reason: str | None,
        metadata: dict[str, Any] | None,
        now: datetime,
    ) -> UserActivity:
        row = UserActivityRow(
            user_id=user_id,
            username=username[:64],
            action=action[:48],
            module=module[:32],
            outcome=outcome[:16],
            detail=detail[:256],
            ip_address=ip_address,
            actor_user_id=actor_user_id,
            previous_status=previous_status.value if previous_status is not None else None,
            new_status=new_status.value if new_status is not None else None,
            reason=_optional(reason),
            metadata_json=dict(metadata or {}),
            created_at=now,
        )
        session.add(row)
        session.flush()
        return _user_activity(row)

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
        status=UserStatus(row.status),
        status_changed_at=_optional_utc(row.status_changed_at),
        status_changed_by=row.status_changed_by,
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
        actor_user_id=row.actor_user_id,
        previous_status=(UserStatus(row.previous_status) if row.previous_status else None),
        new_status=(UserStatus(row.new_status) if row.new_status else None),
        reason=row.reason,
        metadata=dict(row.metadata_json or {}),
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
