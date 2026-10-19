"""Transactional persistence boundary for formal RBAC roles and assignments."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Iterator, Mapping, Sequence

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.authorization.capabilities import (
    PLATFORM_MANAGEMENT_CAPABILITY,
    is_registered_capability,
)
from app.domain.authorization.roles import (
    ResolvedRoleAuthorization,
    Role,
    RoleCapability,
    RoleLifecycleOperation,
    RoleStatus,
    RoleType,
    UserRoleAssignment,
)
from app.domain.identity.models import UserRole, UserStatus
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    AuthorizationStateRow,
    RoleCapabilityRow,
    RoleRow,
    UserActivityRow,
    UserRoleAssignmentRow,
    UserRow,
)

_AUTHORIZATION_STATE_ID = 1
_BUILTIN_ROLE_PRIORITY = {
    UserRole.ADMIN.value: 3,
    UserRole.ANALYST.value: 2,
    UserRole.VIEWER.value: 1,
}


class RoleStoreConflict(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        current_version: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.current_version = current_version


class RoleStore:
    """The only persistence boundary allowed to mutate formal RBAC facts."""

    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def get_authorization_revision(self) -> int:
        with self._sessions() as session:
            state = session.get(AuthorizationStateRow, _AUTHORIZATION_STATE_ID)
            if state is None:
                raise RoleStoreConflict(
                    "AUTHORIZATION_STATE_MISSING",
                    "authorization state singleton is missing",
                )
            return int(state.revision)

    def resolve_user_authorization(
        self,
        user_id: str,
        now: datetime | None = None,
    ) -> ResolvedRoleAuthorization:
        timestamp = _utc(now)
        with self._sessions() as session:
            revision = self._authorization_revision_in_session(session)
            user = session.get(UserRow, user_id)
            if user is None or user.status != UserStatus.ACTIVE.value or not bool(user.is_active):
                return ResolvedRoleAuthorization((), frozenset(), revision)
            rows = session.scalars(
                select(RoleRow)
                .join(UserRoleAssignmentRow, UserRoleAssignmentRow.role_id == RoleRow.role_id)
                .where(
                    UserRoleAssignmentRow.user_id == user_id,
                    RoleRow.status == RoleStatus.ACTIVE.value,
                    RoleRow.archived_at.is_(None),
                    RoleRow.deleted_at.is_(None),
                    *_assignment_effective_filters(timestamp),
                )
                .order_by(RoleRow.role_key)
            ).all()
            roles = _unique_roles(rows)
            capabilities = self._effective_capabilities_in_session(
                session,
                tuple(role.role_id for role in roles),
            )
            return ResolvedRoleAuthorization(roles, capabilities, revision)

    def resolve_role_authorization(self, role_key: str) -> ResolvedRoleAuthorization:
        normalized = _normalized_key(role_key)
        with self._sessions() as session:
            revision = self._authorization_revision_in_session(session)
            row = session.scalar(
                select(RoleRow).where(
                    RoleRow.role_key == normalized,
                    RoleRow.status == RoleStatus.ACTIVE.value,
                    RoleRow.archived_at.is_(None),
                    RoleRow.deleted_at.is_(None),
                )
            )
            if row is None:
                return ResolvedRoleAuthorization((), frozenset(), revision)
            role = _role(row)
            capabilities = self._effective_capabilities_in_session(
                session,
                (role.role_id,),
            )
            return ResolvedRoleAuthorization((role,), capabilities, revision)

    def list_roles(self) -> tuple[Role, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(RoleRow).where(RoleRow.deleted_at.is_(None)).order_by(RoleRow.role_key)
            ).all()
            return tuple(_role(row) for row in rows)

    def get_role(self, role_id: str) -> Role | None:
        with self._sessions() as session:
            row = session.get(RoleRow, role_id)
            return _role(row) if row is not None and row.deleted_at is None else None

    def get_role_by_key(self, role_key: str) -> Role | None:
        with self._sessions() as session:
            row = session.scalar(
                select(RoleRow).where(
                    RoleRow.role_key == _normalized_key(role_key), RoleRow.deleted_at.is_(None)
                )
            )
            return _role(row) if row is not None else None

    def list_role_capabilities(self, role_id: str) -> tuple[RoleCapability, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(RoleCapabilityRow)
                .where(RoleCapabilityRow.role_id == role_id)
                .order_by(RoleCapabilityRow.capability_key)
            ).all()
            return tuple(_role_capability(row) for row in rows)

    def list_user_role_assignments(self, user_id: str) -> tuple[UserRoleAssignment, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(UserRoleAssignmentRow)
                .where(UserRoleAssignmentRow.user_id == user_id)
                .order_by(UserRoleAssignmentRow.created_at, UserRoleAssignmentRow.assignment_id)
            ).all()
            return tuple(_assignment(row) for row in rows)

    def list_role_assignments(self, role_id: str) -> tuple[UserRoleAssignment, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(UserRoleAssignmentRow)
                .where(UserRoleAssignmentRow.role_id == role_id)
                .order_by(UserRoleAssignmentRow.created_at, UserRoleAssignmentRow.assignment_id)
            ).all()
            return tuple(_assignment(row) for row in rows)

    def has_non_expiring_builtin_base(
        self,
        user_id: str,
        *,
        excluding_assignment_id: str | None = None,
        now: datetime | None = None,
    ) -> bool:
        with self._sessions() as session:
            return self._has_non_expiring_builtin_base_in_session(
                session,
                user_id,
                excluding_assignment_id=excluding_assignment_id,
                now=_utc(now),
            )

    def list_user_role_assignments_for_users(
        self,
        user_ids: Sequence[str],
    ) -> Mapping[str, tuple[UserRoleAssignment, ...]]:
        ordered_ids = tuple(dict.fromkeys(str(user_id) for user_id in user_ids))
        grouped: dict[str, list[UserRoleAssignment]] = {user_id: [] for user_id in ordered_ids}
        if not ordered_ids:
            return MappingProxyType({})
        with self._sessions() as session:
            rows = session.scalars(
                select(UserRoleAssignmentRow)
                .where(UserRoleAssignmentRow.user_id.in_(ordered_ids))
                .order_by(
                    UserRoleAssignmentRow.user_id,
                    UserRoleAssignmentRow.created_at,
                    UserRoleAssignmentRow.assignment_id,
                )
            ).all()
        for row in rows:
            grouped[row.user_id].append(_assignment(row))
        return MappingProxyType({key: tuple(values) for key, values in grouped.items()})

    def create_role(
        self,
        *,
        key: str,
        name: str,
        description: str,
        role_type: RoleType,
        protected: bool,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> Role:
        timestamp = _utc(now)
        normalized_key = _normalized_key(key)
        with self._serialized_write() as session:
            actor = self._required_user(session, actor_user_id, actor=True)
            if session.scalar(select(RoleRow.role_id).where(RoleRow.role_key == normalized_key)):
                raise RoleStoreConflict("ROLE_KEY_CONFLICT", "role key already exists")
            row = RoleRow(
                role_id=str(uuid.uuid4()),
                role_key=normalized_key,
                name=str(name).strip(),
                description=str(description or "").strip(),
                role_type=role_type.value,
                status=RoleStatus.ACTIVE.value,
                protected=bool(protected),
                version=1,
                created_by=actor_user_id,
                created_at=timestamp,
                updated_by=actor_user_id,
                updated_at=timestamp,
            )
            session.add(row)
            try:
                session.flush()
            except IntegrityError as exc:
                raise RoleStoreConflict("ROLE_KEY_CONFLICT", "role key already exists") from exc
            self._add_activity_in_session(
                session,
                target=actor,
                actor_user_id=actor_user_id,
                action="ROLE_CREATED",
                reason=_required_reason(reason),
                metadata={"role_id": row.role_id, "role_key": row.role_key},
                now=timestamp,
            )
            result = _role(row)
        return result

    def update_role(
        self,
        *,
        role_id: str,
        name: str,
        description: str,
        expected_version: int,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> Role:
        timestamp = _utc(now)
        with self._serialized_write() as session:
            actor = self._required_user(session, actor_user_id, actor=True)
            row = self._required_role(session, role_id, expected_version=expected_version)
            previous = {"name": row.name, "description": row.description}
            next_name = str(name).strip()
            next_description = str(description or "").strip()
            if row.name == next_name and row.description == next_description:
                return _role(row)
            row.name = next_name
            row.description = next_description
            row.version += 1
            row.updated_by = actor_user_id
            row.updated_at = timestamp
            self._add_activity_in_session(
                session,
                target=actor,
                actor_user_id=actor_user_id,
                action="ROLE_UPDATED",
                reason=_required_reason(reason),
                metadata={
                    "role_id": row.role_id,
                    "role_key": row.role_key,
                    "previous": previous,
                    "new": {"name": row.name, "description": row.description},
                    "role_version": row.version,
                },
                now=timestamp,
            )
            result = _role(row)
        return result

    def set_role_status(
        self,
        *,
        role_id: str,
        status: RoleStatus,
        expected_version: int,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> Role:
        timestamp = _utc(now)
        with self._serialized_write() as session:
            actor = self._required_user(session, actor_user_id, actor=True)
            row = self._required_role(session, role_id, expected_version=expected_version)
            previous_status = RoleStatus(row.status)
            if previous_status is status:
                return _role(row)
            if row.protected and status is RoleStatus.DISABLED:
                raise RoleStoreConflict("ROLE_PROTECTED", "protected role cannot be disabled")
            row.status = status.value
            row.version += 1
            row.updated_by = actor_user_id
            row.updated_at = timestamp
            session.flush()
            self._require_platform_manager_anchor_in_session(session, timestamp)
            revision = self.increment_revision_in_session(
                session,
                actor_user_id=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            self._add_activity_in_session(
                session,
                target=actor,
                actor_user_id=actor_user_id,
                action=("ROLE_ACTIVATED" if status is RoleStatus.ACTIVE else "ROLE_DEACTIVATED"),
                reason=_required_reason(reason),
                metadata={
                    "role_id": row.role_id,
                    "role_key": row.role_key,
                    "previous_status": previous_status.value,
                    "new_status": status.value,
                    "role_version": row.version,
                    "authorization_revision": revision,
                },
                now=timestamp,
            )
            result = _role(row)
        return result

    def change_role_lifecycle(
        self,
        *,
        role_id: str,
        operation: RoleLifecycleOperation,
        expected_version: int,
        actor_user_id: str,
        reason: str,
        confirm_key: str | None = None,
        now: datetime | None = None,
    ) -> Role:
        timestamp = _utc(now)
        if operation not in {"archive", "restore", "delete"}:
            raise ValueError("unknown role lifecycle operation")
        with self._serialized_write() as session:
            actor = self._required_user(session, actor_user_id, actor=True)
            row = self._required_role(
                session, role_id, expected_version=expected_version, allow_archived=True
            )
            if row.role_type != RoleType.CUSTOM.value or row.protected:
                raise RoleStoreConflict("ROLE_PROTECTED", "内置或受保护角色不能归档、恢复或删除。")
            if row.status != RoleStatus.DISABLED.value:
                raise RoleStoreConflict("ROLE_MUST_BE_DISABLED", "请先停用角色，再归档。")
            if operation == "archive":
                if row.archived_at is not None:
                    raise RoleStoreConflict("ROLE_ALREADY_ARCHIVED", "角色已归档。")
                row.archived_at = timestamp
            else:
                if row.archived_at is None:
                    raise RoleStoreConflict("ROLE_NOT_ARCHIVED", "请先将角色归档。")
                if operation == "restore":
                    row.archived_at = None
                else:
                    if confirm_key != row.role_key:
                        raise RoleStoreConflict(
                            "ROLE_DELETE_CONFIRMATION_REQUIRED", "请输入完整角色 key 确认删除。"
                        )
                    if session.scalar(
                        select(UserRoleAssignmentRow.assignment_id)
                        .where(UserRoleAssignmentRow.role_id == role_id)
                        .limit(1)
                    ):
                        raise RoleStoreConflict(
                            "ROLE_HAS_MEMBERS", "请先撤销全部成员的角色分配，再删除。"
                        )
                    row.deleted_at = timestamp
            row.version += 1
            row.updated_by = actor_user_id
            row.updated_at = timestamp
            revision = self.increment_revision_in_session(
                session, actor_user_id=actor_user_id, reason=reason, now=timestamp
            )
            self._add_activity_in_session(
                session,
                target=actor,
                actor_user_id=actor_user_id,
                action={
                    "archive": "ROLE_ARCHIVED",
                    "restore": "ROLE_RESTORED",
                    "delete": "ROLE_DELETED",
                }[operation],
                reason=_required_reason(reason),
                metadata={
                    "role_id": row.role_id,
                    "role_key": row.role_key,
                    "role_name": row.name,
                    "role_version": row.version,
                    "authorization_revision": revision,
                    "archived_at": row.archived_at.isoformat() if row.archived_at else None,
                    "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
                },
                now=timestamp,
            )
            return _role(row)

    def replace_role_capabilities(
        self,
        *,
        role_id: str,
        capability_keys: Sequence[str],
        expected_version: int,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> tuple[Role, tuple[RoleCapability, ...]]:
        timestamp = _utc(now)
        requested = tuple(sorted(set(capability_keys)))
        unknown = tuple(key for key in requested if not is_registered_capability(key))
        if unknown:
            raise RoleStoreConflict(
                "CAPABILITY_NOT_REGISTERED",
                f"unregistered Capability: {unknown[0]}",
            )
        with self._serialized_write() as session:
            actor = self._required_user(session, actor_user_id, actor=True)
            row = self._required_role(session, role_id, expected_version=expected_version)
            if row.role_type == RoleType.BUILTIN.value:
                raise RoleStoreConflict(
                    "BUILTIN_ROLE_CAPABILITIES_READ_ONLY",
                    "builtin role Capability bindings are read-only",
                )
            current_rows = session.scalars(
                select(RoleCapabilityRow).where(RoleCapabilityRow.role_id == role_id)
            ).all()
            current = tuple(sorted(item.capability_key for item in current_rows))
            if current == requested:
                return _role(row), tuple(
                    sorted(
                        (_role_capability(item) for item in current_rows),
                        key=lambda item: item.capability_key,
                    )
                )
            session.execute(delete(RoleCapabilityRow).where(RoleCapabilityRow.role_id == role_id))
            for key in requested:
                session.add(
                    RoleCapabilityRow(
                        role_id=role_id,
                        capability_key=key,
                        assigned_by=actor_user_id,
                        assigned_at=timestamp,
                        reason=_required_reason(reason),
                    )
                )
            row.version += 1
            row.updated_by = actor_user_id
            row.updated_at = timestamp
            session.flush()
            self._require_platform_manager_anchor_in_session(session, timestamp)
            revision = self.increment_revision_in_session(
                session,
                actor_user_id=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            self._add_activity_in_session(
                session,
                target=actor,
                actor_user_id=actor_user_id,
                action="ROLE_CAPABILITIES_CHANGED",
                reason=_required_reason(reason),
                metadata={
                    "role_id": row.role_id,
                    "role_key": row.role_key,
                    "previous_capabilities": list(current),
                    "new_capabilities": list(requested),
                    "role_version": row.version,
                    "authorization_revision": revision,
                },
                now=timestamp,
            )
            result_role = _role(row)
            result_capabilities = tuple(
                RoleCapability(
                    role_id=role_id,
                    capability_key=key,
                    assigned_by=actor_user_id,
                    assigned_at=timestamp,
                )
                for key in requested
            )
        return result_role, result_capabilities

    def assign_role(
        self,
        *,
        user_id: str,
        role_id: str,
        valid_from: datetime | None,
        valid_until: datetime | None,
        expected_role_version: int,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        timestamp = _utc(now)
        start, end = _assignment_window(valid_from, valid_until)
        with self._serialized_write() as session:
            self._required_user(session, actor_user_id, actor=True)
            target = self._required_user(session, user_id)
            role = self._required_role(
                session,
                role_id,
                expected_version=expected_role_version,
            )
            if role.status != RoleStatus.ACTIVE.value:
                raise RoleStoreConflict("ROLE_NOT_ACTIVE", "role is not active")
            assignment = self.assign_role_in_session(
                session,
                user_id=user_id,
                role_id=role_id,
                valid_from=start,
                valid_until=end,
                assigned_by=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            self.project_builtin_role_in_session(session, user_id=user_id, now=timestamp)
            session.flush()
            self._require_platform_manager_anchor_in_session(session, timestamp)
            self._require_builtin_base_for_user_in_session(session, user_id, timestamp)
            revision = self.increment_revision_in_session(
                session,
                actor_user_id=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            self._add_activity_in_session(
                session,
                target=target,
                actor_user_id=actor_user_id,
                action="USER_ROLE_ASSIGNED",
                reason=_required_reason(reason),
                metadata={
                    "assignment_id": assignment.assignment_id,
                    "role_id": role.role_id,
                    "role_key": role.role_key,
                    "valid_from": start.isoformat() if start is not None else None,
                    "valid_until": end.isoformat() if end is not None else None,
                    "authorization_revision": revision,
                },
                now=timestamp,
            )
        return assignment

    def revoke_role_assignment(
        self,
        *,
        assignment_id: str,
        expected_role_version: int,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        timestamp = _utc(now)
        with self._serialized_write() as session:
            self._required_user(session, actor_user_id, actor=True)
            row = self._locked_assignment(session, assignment_id)
            if row is None:
                raise RoleStoreConflict("ASSIGNMENT_NOT_FOUND", "role assignment not found")
            target = self._required_user(session, row.user_id)
            role = self._required_role(
                session,
                row.role_id,
                expected_version=expected_role_version,
                allow_archived=True,
            )
            removed = self.revoke_assignment_in_session(session, assignment_id)
            self.project_builtin_role_in_session(session, user_id=row.user_id, now=timestamp)
            session.flush()
            self._require_platform_manager_anchor_in_session(session, timestamp)
            self._require_builtin_base_for_user_in_session(session, row.user_id, timestamp)
            revision = self.increment_revision_in_session(
                session,
                actor_user_id=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            self._add_activity_in_session(
                session,
                target=target,
                actor_user_id=actor_user_id,
                action="USER_ROLE_REVOKED",
                reason=_required_reason(reason),
                metadata={
                    "assignment_id": removed.assignment_id,
                    "role_id": role.role_id,
                    "role_key": role.role_key,
                    "authorization_revision": revision,
                },
                now=timestamp,
            )
        return removed

    def update_role_assignment(
        self,
        *,
        assignment_id: str,
        valid_from: datetime | None,
        valid_until: datetime | None,
        expected_role_version: int,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        timestamp = _utc(now)
        start, end = _assignment_window(valid_from, valid_until)
        with self._serialized_write() as session:
            self._required_user(session, actor_user_id, actor=True)
            row = self._locked_assignment(session, assignment_id)
            if row is None:
                raise RoleStoreConflict("ASSIGNMENT_NOT_FOUND", "role assignment not found")
            target = self._required_user(session, row.user_id)
            role = self._required_role(
                session,
                row.role_id,
                expected_version=expected_role_version,
            )
            if row.valid_from == start and row.valid_until == end:
                return _assignment(row)
            previous = {
                "valid_from": row.valid_from.isoformat() if row.valid_from is not None else None,
                "valid_until": row.valid_until.isoformat() if row.valid_until is not None else None,
            }
            row.valid_from = start
            row.valid_until = end
            row.updated_at = timestamp
            self.project_builtin_role_in_session(session, user_id=row.user_id, now=timestamp)
            session.flush()
            self._require_platform_manager_anchor_in_session(session, timestamp)
            self._require_builtin_base_for_user_in_session(session, row.user_id, timestamp)
            revision = self.increment_revision_in_session(
                session,
                actor_user_id=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            self._add_activity_in_session(
                session,
                target=target,
                actor_user_id=actor_user_id,
                action="USER_ROLE_ASSIGNMENT_UPDATED",
                reason=_required_reason(reason),
                metadata={
                    "assignment_id": row.assignment_id,
                    "role_id": role.role_id,
                    "role_key": role.role_key,
                    "previous": previous,
                    "new": {
                        "valid_from": start.isoformat() if start is not None else None,
                        "valid_until": end.isoformat() if end is not None else None,
                    },
                    "validity_updated": True,
                    "authorization_revision": revision,
                },
                now=timestamp,
            )
            result = _assignment(row)
        return result

    def replace_builtin_role(
        self,
        *,
        user_id: str,
        role_id: str,
        expected_role_version: int,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        timestamp = _utc(now)
        with self._serialized_write() as session:
            self._required_user(session, actor_user_id, actor=True)
            target = self._required_user(session, user_id)
            role = self._required_role(
                session,
                role_id,
                expected_version=expected_role_version,
            )
            if role.role_type != RoleType.BUILTIN.value:
                raise RoleStoreConflict("BUILTIN_ROLE_REQUIRED", "a builtin role is required")
            if role.status != RoleStatus.ACTIVE.value:
                raise RoleStoreConflict("ROLE_NOT_ACTIVE", "role is not active")
            assignment, removed, changed = self.replace_builtin_role_in_session(
                session,
                user_id=user_id,
                role_id=role_id,
                assigned_by=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            if not changed:
                return assignment
            session.flush()
            self._require_platform_manager_anchor_in_session(session, timestamp)
            revision = self.increment_revision_in_session(
                session,
                actor_user_id=actor_user_id,
                reason=reason,
                now=timestamp,
            )
            for previous in removed:
                self._add_activity_in_session(
                    session,
                    target=target,
                    actor_user_id=actor_user_id,
                    action="USER_ROLE_REVOKED",
                    reason=_required_reason(reason),
                    metadata={
                        "assignment_id": previous.assignment_id,
                        "role_id": previous.role_id,
                        "authorization_revision": revision,
                        "compatibility_builtin_replacement": True,
                    },
                    now=timestamp,
                )
            self._add_activity_in_session(
                session,
                target=target,
                actor_user_id=actor_user_id,
                action="USER_ROLE_ASSIGNED",
                reason=_required_reason(reason),
                metadata={
                    "assignment_id": assignment.assignment_id,
                    "role_id": role.role_id,
                    "role_key": role.role_key,
                    "authorization_revision": revision,
                    "compatibility_builtin_replacement": True,
                },
                now=timestamp,
            )
        return assignment

    def active_platform_manager_ids_in_session(
        self,
        session: Session,
        now: datetime | None = None,
    ) -> tuple[str, ...]:
        return self._platform_manager_ids_in_session(
            session,
            now=_utc(now),
            require_non_expiring=False,
        )

    def active_platform_manager_ids(
        self,
        now: datetime | None = None,
    ) -> tuple[str, ...]:
        with self._sessions() as session:
            return self.active_platform_manager_ids_in_session(session, now)

    def active_platform_manager_anchor_ids_in_session(
        self,
        session: Session,
        now: datetime | None = None,
    ) -> tuple[str, ...]:
        return self._platform_manager_ids_in_session(
            session,
            now=_utc(now),
            require_non_expiring=True,
        )

    def increment_revision_in_session(
        self,
        session: Session,
        *,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> int:
        statement = select(AuthorizationStateRow).where(
            AuthorizationStateRow.state_id == _AUTHORIZATION_STATE_ID
        )
        if session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        state = session.scalar(statement)
        if state is None:
            raise RoleStoreConflict(
                "AUTHORIZATION_STATE_MISSING",
                "authorization state singleton is missing",
            )
        state.revision = int(state.revision) + 1
        state.updated_at = _utc(now)
        state.updated_by = actor_user_id
        state.reason = _required_reason(reason)
        session.flush()
        return int(state.revision)

    def project_builtin_role_in_session(
        self,
        session: Session,
        *,
        user_id: str,
        now: datetime | None = None,
    ) -> UserRole:
        """Project a safe legacy role; ``users.role`` is never authorization truth.

        Only a non-expiring effective builtin assignment is projected. Formal
        Capability calculation always reads assignments directly. If no builtin
        base exists, ``viewer`` is the least-privileged compatibility value.
        """

        timestamp = _utc(now)
        role_keys = session.scalars(
            select(RoleRow.role_key)
            .join(UserRoleAssignmentRow, UserRoleAssignmentRow.role_id == RoleRow.role_id)
            .where(
                UserRoleAssignmentRow.user_id == user_id,
                RoleRow.role_type == RoleType.BUILTIN.value,
                RoleRow.role_key.in_(tuple(role.value for role in UserRole)),
                RoleRow.status == RoleStatus.ACTIVE.value,
                UserRoleAssignmentRow.valid_until.is_(None),
                or_(
                    UserRoleAssignmentRow.valid_from.is_(None),
                    UserRoleAssignmentRow.valid_from <= timestamp,
                ),
            )
        ).all()
        projected = max(
            (key for key in role_keys if key in _BUILTIN_ROLE_PRIORITY),
            key=lambda key: _BUILTIN_ROLE_PRIORITY[key],
            default=UserRole.VIEWER.value,
        )
        user = self._locked_user(session, user_id)
        if user is None:
            raise RoleStoreConflict("USER_NOT_FOUND", "user not found")
        user.role = projected
        user.updated_at = timestamp
        return UserRole(projected)

    def assign_role_in_session(
        self,
        session: Session,
        *,
        user_id: str,
        role_id: str,
        valid_from: datetime | None,
        valid_until: datetime | None,
        assigned_by: str,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        self._required_role(session, role_id)
        start, end = _assignment_window(valid_from, valid_until)
        existing = session.scalar(
            select(UserRoleAssignmentRow).where(
                UserRoleAssignmentRow.user_id == user_id,
                UserRoleAssignmentRow.role_id == role_id,
            )
        )
        if existing is not None:
            raise RoleStoreConflict("ASSIGNMENT_CONFLICT", "role is already assigned to user")
        timestamp = _utc(now)
        row = UserRoleAssignmentRow(
            assignment_id=str(uuid.uuid4()),
            user_id=user_id,
            role_id=role_id,
            valid_from=start,
            valid_until=end,
            assigned_by=assigned_by,
            assign_reason=_required_reason(reason),
            created_at=timestamp,
            updated_at=timestamp,
        )
        session.add(row)
        try:
            session.flush()
        except IntegrityError as exc:
            raise RoleStoreConflict(
                "ASSIGNMENT_CONFLICT", "role is already assigned to user"
            ) from exc
        return _assignment(row)

    def revoke_assignment_in_session(
        self,
        session: Session,
        assignment_id: str,
    ) -> UserRoleAssignment:
        row = self._locked_assignment(session, assignment_id)
        if row is None:
            raise RoleStoreConflict("ASSIGNMENT_NOT_FOUND", "role assignment not found")
        removed = _assignment(row)
        session.delete(row)
        session.flush()
        return removed

    def revoke_user_assignments_for_purge_in_session(
        self,
        session: Session,
        *,
        user_id: str,
        actor_user_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> tuple[UserRoleAssignment, ...]:
        """Remove formal assignments as the final step of an account purge.

        This is deliberately *not* a general role-revocation escape hatch. A
        normal role mutation must leave a non-expiring builtin base role in
        place. The caller may use this method only after the target has passed
        purge eligibility and in the same transaction that deletes the user;
        therefore there is no observable user state without a builtin base.
        """

        timestamp = _utc(now)
        target = self._required_user(session, user_id)
        if target.status != UserStatus.ARCHIVED.value:
            raise RoleStoreConflict(
                "PURGE_TARGET_NOT_ARCHIVED",
                "formal assignments can be torn down only for an archived purge target",
            )
        statement = (
            select(UserRoleAssignmentRow)
            .where(UserRoleAssignmentRow.user_id == user_id)
            .order_by(UserRoleAssignmentRow.assignment_id)
        )
        if session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        rows = list(session.scalars(statement).all())
        removed = tuple(_assignment(row) for row in rows)
        if not removed:
            return removed

        role_keys = {
            row.role_id: self._required_role(session, row.role_id).role_key for row in rows
        }
        for row in rows:
            session.delete(row)
        session.flush()

        revision = self.increment_revision_in_session(
            session,
            actor_user_id=actor_user_id,
            reason=reason,
            now=timestamp,
        )
        for assignment in removed:
            self._add_activity_in_session(
                session,
                target=target,
                actor_user_id=actor_user_id,
                action="USER_ROLE_REVOKED",
                reason=reason,
                metadata={
                    "assignment_id": assignment.assignment_id,
                    "role_id": assignment.role_id,
                    "role_key": role_keys[assignment.role_id],
                    "authorization_revision": revision,
                    "purge_teardown": True,
                },
                now=timestamp,
            )
        return removed

    def replace_builtin_role_in_session(
        self,
        session: Session,
        *,
        user_id: str,
        role_id: str,
        assigned_by: str,
        reason: str,
        now: datetime | None = None,
    ) -> tuple[UserRoleAssignment, tuple[UserRoleAssignment, ...], bool]:
        timestamp = _utc(now)
        target_role = self._required_role(session, role_id)
        if target_role.role_type != RoleType.BUILTIN.value:
            raise RoleStoreConflict("BUILTIN_ROLE_REQUIRED", "a builtin role is required")
        rows = session.scalars(
            select(UserRoleAssignmentRow)
            .join(RoleRow, RoleRow.role_id == UserRoleAssignmentRow.role_id)
            .where(
                UserRoleAssignmentRow.user_id == user_id,
                RoleRow.role_type == RoleType.BUILTIN.value,
            )
        ).all()
        if (
            len(rows) == 1
            and rows[0].role_id == role_id
            and rows[0].valid_from is None
            and rows[0].valid_until is None
        ):
            self.project_builtin_role_in_session(session, user_id=user_id, now=timestamp)
            return _assignment(rows[0]), (), False
        removed = tuple(_assignment(row) for row in rows)
        for row in rows:
            session.delete(row)
        session.flush()
        assignment = self.assign_role_in_session(
            session,
            user_id=user_id,
            role_id=role_id,
            valid_from=None,
            valid_until=None,
            assigned_by=assigned_by,
            reason=reason,
            now=timestamp,
        )
        self.project_builtin_role_in_session(session, user_id=user_id, now=timestamp)
        return assignment, removed, True

    def _platform_manager_ids_in_session(
        self,
        session: Session,
        *,
        now: datetime,
        require_non_expiring: bool,
    ) -> tuple[str, ...]:
        conditions = [
            UserRow.status == UserStatus.ACTIVE.value,
            UserRow.is_active.is_(True),
            RoleRow.status == RoleStatus.ACTIVE.value,
            RoleCapabilityRow.capability_key == PLATFORM_MANAGEMENT_CAPABILITY,
            or_(
                UserRoleAssignmentRow.valid_from.is_(None),
                UserRoleAssignmentRow.valid_from <= now,
            ),
        ]
        if require_non_expiring:
            conditions.append(UserRoleAssignmentRow.valid_until.is_(None))
        else:
            conditions.append(
                or_(
                    UserRoleAssignmentRow.valid_until.is_(None),
                    UserRoleAssignmentRow.valid_until > now,
                )
            )
        statement = (
            select(UserRow.user_id)
            .join(UserRoleAssignmentRow, UserRoleAssignmentRow.user_id == UserRow.user_id)
            .join(RoleRow, RoleRow.role_id == UserRoleAssignmentRow.role_id)
            .join(RoleCapabilityRow, RoleCapabilityRow.role_id == RoleRow.role_id)
            .where(*conditions)
            .distinct()
            .order_by(UserRow.user_id)
        )
        if session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        return tuple(session.scalars(statement).all())

    def _require_platform_manager_anchor_in_session(
        self,
        session: Session,
        now: datetime,
    ) -> None:
        if not self.active_platform_manager_anchor_ids_in_session(session, now):
            raise RoleStoreConflict(
                "LAST_PLATFORM_MANAGER",
                "at least one non-expiring active platform manager is required",
            )

    def _require_builtin_base_for_user_in_session(
        self,
        session: Session,
        user_id: str,
        now: datetime,
    ) -> None:
        """Keep custom roles additive while legacy policy adapters exist.

        The compatibility role projection is intentionally derived only from a
        non-expiring builtin assignment.  Allowing the last such assignment to
        disappear would silently turn a formally privileged custom user into a
        legacy ``viewer`` policy subject.  This transitional invariant is
        enforced transactionally and needs no schema change.
        """

        if not self._has_non_expiring_builtin_base_in_session(session, user_id, now=now):
            raise RoleStoreConflict(
                "BUILTIN_BASE_ROLE_REQUIRED",
                "each user requires one non-expiring effective builtin base role",
            )

    @staticmethod
    def _has_non_expiring_builtin_base_in_session(
        session: Session,
        user_id: str,
        *,
        excluding_assignment_id: str | None = None,
        now: datetime,
    ) -> bool:
        statement = (
            select(UserRoleAssignmentRow.assignment_id)
            .join(RoleRow, RoleRow.role_id == UserRoleAssignmentRow.role_id)
            .where(
                UserRoleAssignmentRow.user_id == user_id,
                RoleRow.role_type == RoleType.BUILTIN.value,
                RoleRow.role_key.in_(tuple(role.value for role in UserRole)),
                RoleRow.status == RoleStatus.ACTIVE.value,
                UserRoleAssignmentRow.valid_until.is_(None),
                or_(
                    UserRoleAssignmentRow.valid_from.is_(None),
                    UserRoleAssignmentRow.valid_from <= now,
                ),
            )
        )
        if excluding_assignment_id is not None:
            statement = statement.where(
                UserRoleAssignmentRow.assignment_id != excluding_assignment_id
            )
        return session.scalar(statement.limit(1)) is not None

    def _effective_capabilities_in_session(
        self,
        session: Session,
        role_ids: tuple[str, ...],
    ) -> frozenset[str]:
        if not role_ids:
            return frozenset()
        keys = session.scalars(
            select(RoleCapabilityRow.capability_key).where(RoleCapabilityRow.role_id.in_(role_ids))
        ).all()
        return frozenset(key for key in keys if is_registered_capability(key))

    def _authorization_revision_in_session(self, session: Session) -> int:
        state = session.get(AuthorizationStateRow, _AUTHORIZATION_STATE_ID)
        if state is None:
            raise RoleStoreConflict(
                "AUTHORIZATION_STATE_MISSING",
                "authorization state singleton is missing",
            )
        return int(state.revision)

    def _required_role(
        self,
        session: Session,
        role_id: str,
        *,
        expected_version: int | None = None,
        allow_archived: bool = False,
    ) -> RoleRow:
        statement = select(RoleRow).where(RoleRow.role_id == role_id)
        if session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        row = session.scalar(statement)
        if row is None or row.deleted_at is not None:
            raise RoleStoreConflict("ROLE_NOT_FOUND", "role not found")
        if expected_version is not None and int(row.version) != int(expected_version):
            raise RoleStoreConflict(
                "ROLE_VERSION_CONFLICT",
                "role version does not match",
                current_version=int(row.version),
            )
        if row.archived_at is not None and not allow_archived:
            raise RoleStoreConflict("ROLE_ARCHIVED", "角色已归档，请先恢复；恢复后仍需手动启用。")
        return row

    def _required_user(self, session: Session, user_id: str, *, actor: bool = False) -> UserRow:
        row = self._locked_user(session, user_id)
        if row is None:
            raise RoleStoreConflict(
                "ACTOR_NOT_FOUND" if actor else "USER_NOT_FOUND",
                "actor user not found" if actor else "user not found",
            )
        return row

    @staticmethod
    def _locked_user(session: Session, user_id: str) -> UserRow | None:
        statement = select(UserRow).where(UserRow.user_id == user_id)
        if session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        return session.scalar(statement)

    @staticmethod
    def _locked_assignment(session: Session, assignment_id: str) -> UserRoleAssignmentRow | None:
        statement = select(UserRoleAssignmentRow).where(
            UserRoleAssignmentRow.assignment_id == assignment_id
        )
        if session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        return session.scalar(statement)

    @staticmethod
    def _add_activity_in_session(
        session: Session,
        *,
        target: UserRow,
        actor_user_id: str,
        action: str,
        reason: str,
        metadata: dict[str, object],
        now: datetime,
    ) -> None:
        session.add(
            UserActivityRow(
                user_id=target.user_id,
                username=target.username[:64],
                action=action[:48],
                module="role_authorization",
                outcome="ok",
                detail=action.lower().replace("_", " ")[:256],
                ip_address=None,
                actor_user_id=actor_user_id,
                previous_status=None,
                new_status=None,
                reason=_required_reason(reason),
                metadata_json=dict(metadata),
                created_at=now,
            )
        )
        session.flush()

    @contextmanager
    def _serialized_write(self) -> Iterator[Session]:
        session = self._sessions()
        try:
            bind = session.get_bind()
            if bind.dialect.name == "sqlite":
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


def _assignment_effective_filters(now: datetime):
    return (
        or_(
            UserRoleAssignmentRow.valid_from.is_(None),
            UserRoleAssignmentRow.valid_from <= now,
        ),
        or_(
            UserRoleAssignmentRow.valid_until.is_(None),
            UserRoleAssignmentRow.valid_until > now,
        ),
    )


def _unique_roles(rows: Sequence[RoleRow]) -> tuple[Role, ...]:
    values: dict[str, Role] = {}
    for row in rows:
        values.setdefault(row.role_id, _role(row))
    return tuple(sorted(values.values(), key=lambda item: item.key))


def _role(row: RoleRow) -> Role:
    return Role(
        role_id=row.role_id,
        key=row.role_key,
        name=row.name,
        description=row.description,
        role_type=RoleType(row.role_type),
        status=RoleStatus(row.status),
        protected=bool(row.protected),
        version=int(row.version),
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
        archived_at=row.archived_at,
        deleted_at=row.deleted_at,
    )


def _role_capability(row: RoleCapabilityRow) -> RoleCapability:
    return RoleCapability(
        role_id=row.role_id,
        capability_key=row.capability_key,
        assigned_by=row.assigned_by,
        assigned_at=row.assigned_at,
    )


def _assignment(row: UserRoleAssignmentRow) -> UserRoleAssignment:
    return UserRoleAssignment(
        assignment_id=row.assignment_id,
        user_id=row.user_id,
        role_id=row.role_id,
        valid_from=_utc(row.valid_from) if row.valid_from is not None else None,
        valid_until=_utc(row.valid_until) if row.valid_until is not None else None,
        assigned_by=row.assigned_by,
        reason=row.assign_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _assignment_window(
    valid_from: datetime | None,
    valid_until: datetime | None,
) -> tuple[datetime | None, datetime | None]:
    start = _utc(valid_from) if valid_from is not None else None
    end = _utc(valid_until) if valid_until is not None else None
    if start is not None and end is not None and end <= start:
        raise RoleStoreConflict(
            "INVALID_ASSIGNMENT_WINDOW",
            "valid_until must be later than valid_from",
        )
    return start, end


def _normalized_key(value: str) -> str:
    return str(value or "").strip().lower()


def _required_reason(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError("reason is required")
    return normalized[:256]


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    return current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
