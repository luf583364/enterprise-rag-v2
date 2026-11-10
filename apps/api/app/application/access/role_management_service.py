"""Single application boundary for formal Role and assignment operations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, Sequence

from app.application.access.effective_capability_service import (
    AuthorizationContext,
    EffectiveCapabilityService,
)
from app.domain.authorization.capabilities import (
    CAPABILITY_BY_KEY,
    CAPABILITY_CATALOG,
    PLATFORM_MANAGEMENT_CAPABILITY,
    CapabilityDefinition,
)
from app.domain.authorization.roles import (
    ResolvedRoleAuthorization,
    Role,
    RoleCapability,
    RoleLifecycleOperation,
    RoleStatus,
    RoleType,
    UserRoleAssignment,
    assignment_is_effective,
)
from app.domain.identity.models import IdentityPrincipal, StoredUser, UserStatus
from app.infrastructure.persistence.role_store import RoleStore, RoleStoreConflict

ROLE_CONTROL_CAPABILITY = PLATFORM_MANAGEMENT_CAPABILITY
ROLE_ASSIGN_CAPABILITY = "identity.role.assign"


class IdentityReader(Protocol):
    def get_user(self, user_id: str) -> StoredUser | None: ...


@dataclass(frozen=True, slots=True)
class RoleSummary:
    role: Role
    capability_count: int
    member_count: int


@dataclass(frozen=True, slots=True)
class RoleMember:
    user: StoredUser
    assignment: UserRoleAssignment
    role: Role
    effective: bool


@dataclass(frozen=True, slots=True)
class UserRoleOverview:
    user: StoredUser
    roles: tuple[Role, ...]
    assignments: tuple[UserRoleAssignment, ...]
    effective: ResolvedRoleAuthorization


@dataclass(frozen=True, slots=True)
class AuthorizationBlocker:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class AuthorizationChangePreview:
    allowed: bool
    affected_users: int
    active_users: int
    inactive_users: int
    added_capabilities: tuple[str, ...]
    removed_capabilities: tuple[str, ...]
    affects_platform_manager: bool
    blockers: tuple[AuthorizationBlocker, ...]


class RoleManagementService:
    """Validates authorization and delegates every RBAC write to ``RoleStore``."""

    def __init__(
        self,
        *,
        store: RoleStore,
        identities: IdentityReader,
        authorization: EffectiveCapabilityService,
    ) -> None:
        self.store = store
        self.identities = identities
        self.authorization = authorization

    def catalog(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
    ) -> tuple[CapabilityDefinition, ...]:
        self._require(actor, ROLE_CONTROL_CAPABILITY)
        return CAPABILITY_CATALOG

    def list_roles(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
    ) -> tuple[RoleSummary, ...]:
        self._require(actor, ROLE_CONTROL_CAPABILITY)
        return tuple(self._summary(role) for role in self.store.list_roles())

    def get_role(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        role_id: str,
    ) -> RoleSummary:
        self._require(actor, ROLE_CONTROL_CAPABILITY)
        return self._summary(self._required_role(role_id))

    def list_role_capabilities(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        role_id: str,
    ) -> tuple[Role, tuple[CapabilityDefinition, ...]]:
        self._require(actor, ROLE_CONTROL_CAPABILITY)
        role = self._required_role(role_id)
        definitions = tuple(
            CAPABILITY_BY_KEY[item.capability_key]
            for item in self.store.list_role_capabilities(role_id)
            if item.capability_key in CAPABILITY_BY_KEY
        )
        return role, definitions

    def list_role_members(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        role_id: str,
        now: datetime | None = None,
    ) -> tuple[RoleMember, ...]:
        self._require(actor, ROLE_CONTROL_CAPABILITY)
        role = self._required_role(role_id)
        timestamp = _utc(now)
        members: list[RoleMember] = []
        for assignment in self.store.list_role_assignments(role_id):
            user = self.identities.get_user(assignment.user_id)
            if user is None:  # restrictive FK makes this defensive only
                continue
            members.append(
                RoleMember(
                    user=user,
                    assignment=assignment,
                    role=role,
                    effective=assignment_is_effective(
                        assignment,
                        role,
                        user.status,
                        timestamp,
                    ),
                )
            )
        return tuple(members)

    def user_roles(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        user_id: str,
        now: datetime | None = None,
    ) -> UserRoleOverview:
        self._require_any(actor, (ROLE_CONTROL_CAPABILITY, ROLE_ASSIGN_CAPABILITY))
        user = self.identities.get_user(user_id)
        if user is None:
            raise RoleStoreConflict("USER_NOT_FOUND", "user not found")
        roles_by_id = {role.role_id: role for role in self.store.list_roles()}
        assignments = self.store.list_user_role_assignments(user_id)
        roles = tuple(
            roles_by_id[item.role_id] for item in assignments if item.role_id in roles_by_id
        )
        return UserRoleOverview(
            user=user,
            roles=roles,
            assignments=assignments,
            effective=self.store.resolve_user_authorization(user_id, now),
        )

    def create_role(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        key: str,
        name: str,
        description: str,
        capability_keys: Sequence[str],
        reason: str,
        now: datetime | None = None,
    ) -> Role:
        context = self._require(actor, ROLE_CONTROL_CAPABILITY)
        self._validate_capability_keys(capability_keys)
        role = self.store.create_role(
            key=key,
            name=name,
            description=description,
            role_type=RoleType.CUSTOM,
            protected=False,
            actor_user_id=context.actor_id,
            reason=reason,
            now=now,
        )
        if capability_keys:
            role, _ = self.store.replace_role_capabilities(
                role_id=role.role_id,
                capability_keys=capability_keys,
                expected_version=role.version,
                actor_user_id=context.actor_id,
                reason=reason,
                now=now,
            )
        return role

    def update_role(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        role_id: str,
        name: str | None,
        description: str | None,
        expected_version: int,
        reason: str,
        now: datetime | None = None,
    ) -> Role:
        context = self._require(actor, ROLE_CONTROL_CAPABILITY)
        current = self._required_role(role_id)
        return self.store.update_role(
            role_id=role_id,
            name=current.name if name is None else name,
            description=current.description if description is None else description,
            expected_version=expected_version,
            actor_user_id=context.actor_id,
            reason=reason,
            now=now,
        )

    def set_role_status(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        role_id: str,
        status: RoleStatus,
        expected_version: int,
        reason: str,
        now: datetime | None = None,
    ) -> Role:
        context = self._require(actor, ROLE_CONTROL_CAPABILITY)
        return self.store.set_role_status(
            role_id=role_id,
            status=status,
            expected_version=expected_version,
            actor_user_id=context.actor_id,
            reason=reason,
            now=now,
        )

    def change_role_lifecycle(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        role_id: str,
        operation: RoleLifecycleOperation,
        expected_version: int,
        reason: str,
        confirm_key: str | None = None,
    ) -> Role:
        context = self._require(actor, ROLE_CONTROL_CAPABILITY)
        return self.store.change_role_lifecycle(
            role_id=role_id,
            operation=operation,
            expected_version=expected_version,
            actor_user_id=context.actor_id,
            reason=reason,
            confirm_key=confirm_key,
        )

    def set_role_capabilities(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        role_id: str,
        capability_keys: Sequence[str],
        expected_version: int,
        reason: str,
        now: datetime | None = None,
    ) -> tuple[Role, tuple[RoleCapability, ...]]:
        context = self._require(actor, ROLE_CONTROL_CAPABILITY)
        self._validate_capability_keys(capability_keys)
        return self.store.replace_role_capabilities(
            role_id=role_id,
            capability_keys=capability_keys,
            expected_version=expected_version,
            actor_user_id=context.actor_id,
            reason=reason,
            now=now,
        )

    def assign_role(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        user_id: str,
        role_id: str,
        valid_from: datetime | None,
        valid_until: datetime | None,
        expected_role_version: int,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        context = self._require(actor, ROLE_ASSIGN_CAPABILITY)
        return self.store.assign_role(
            user_id=user_id,
            role_id=role_id,
            valid_from=valid_from,
            valid_until=valid_until,
            expected_role_version=expected_role_version,
            actor_user_id=context.actor_id,
            reason=reason,
            now=now,
        )

    def update_assignment(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        assignment_id: str,
        valid_from: datetime | None,
        valid_until: datetime | None,
        expected_role_version: int,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        context = self._require(actor, ROLE_ASSIGN_CAPABILITY)
        return self.store.update_role_assignment(
            assignment_id=assignment_id,
            valid_from=valid_from,
            valid_until=valid_until,
            expected_role_version=expected_role_version,
            actor_user_id=context.actor_id,
            reason=reason,
            now=now,
        )

    def revoke_assignment(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        assignment_id: str,
        expected_role_version: int,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        context = self._require(actor, ROLE_ASSIGN_CAPABILITY)
        return self.store.revoke_role_assignment(
            assignment_id=assignment_id,
            expected_role_version=expected_role_version,
            actor_user_id=context.actor_id,
            reason=reason,
            now=now,
        )

    def replace_builtin_role(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        user_id: str,
        role_key: str,
        reason: str,
        now: datetime | None = None,
    ) -> UserRoleAssignment:
        context = self._require(actor, ROLE_ASSIGN_CAPABILITY)
        role = self.store.get_role_by_key(role_key)
        if role is None:
            raise RoleStoreConflict("ROLE_NOT_FOUND", "role not found")
        return self.store.replace_builtin_role(
            user_id=user_id,
            role_id=role.role_id,
            expected_role_version=role.version,
            actor_user_id=context.actor_id,
            reason=reason,
            now=now,
        )

    def preview_role_change(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        role_id: str,
        action: str,
        capability_keys: Sequence[str] | None = None,
        now: datetime | None = None,
    ) -> AuthorizationChangePreview:
        self._require(actor, ROLE_CONTROL_CAPABILITY)
        role = self._required_role(role_id)
        current = frozenset(
            item.capability_key for item in self.store.list_role_capabilities(role_id)
        )
        if action == "SET_CAPABILITIES":
            proposed = frozenset(capability_keys or ())
            self._validate_capability_keys(proposed)
        elif action == "DEACTIVATE":
            proposed = frozenset()
        else:
            raise ValueError("unsupported role preview action")
        assignments = self.store.list_role_assignments(role_id)
        return self._preview(
            role=role,
            assignments=assignments,
            proposed_role_capabilities=proposed,
            current_role_capabilities=current,
            now=now,
        )

    def preview_assignment_change(
        self,
        *,
        actor: IdentityPrincipal | AuthorizationContext,
        user_id: str,
        role_id: str,
        action: str,
        valid_from: datetime | None = None,
        valid_until: datetime | None = None,
        now: datetime | None = None,
    ) -> AuthorizationChangePreview:
        self._require(actor, ROLE_ASSIGN_CAPABILITY)
        role = self._required_role(role_id)
        assignment = next(
            (
                item
                for item in self.store.list_user_role_assignments(user_id)
                if item.role_id == role_id
            ),
            None,
        )
        if assignment is None:
            raise RoleStoreConflict("ASSIGNMENT_NOT_FOUND", "role assignment not found")
        timestamp = _utc(now)
        user = self.identities.get_user(user_id)
        if user is None:
            raise RoleStoreConflict("USER_NOT_FOUND", "user not found")
        currently_effective = assignment_is_effective(
            assignment,
            role,
            user.status,
            timestamp,
        )
        if action == "REVOKE":
            remains_effective = False
        elif action == "UPDATE_VALIDITY":
            candidate = UserRoleAssignment(
                assignment_id=assignment.assignment_id,
                user_id=assignment.user_id,
                role_id=assignment.role_id,
                valid_from=valid_from,
                valid_until=valid_until,
                assigned_by=assignment.assigned_by,
                reason=assignment.reason,
                created_at=assignment.created_at,
                updated_at=assignment.updated_at,
            )
            remains_effective = assignment_is_effective(
                candidate,
                role,
                user.status,
                timestamp,
            )
        else:
            raise ValueError("unsupported assignment preview action")
        current_caps = frozenset(
            item.capability_key for item in self.store.list_role_capabilities(role_id)
        )
        proposed = current_caps if remains_effective else frozenset()
        initial_blockers: tuple[AuthorizationBlocker, ...] = ()
        if (
            action == "REVOKE"
            and role.role_type is RoleType.BUILTIN
            and not self.store.has_non_expiring_builtin_base(
                user_id,
                excluding_assignment_id=assignment.assignment_id,
                now=timestamp,
            )
        ):
            initial_blockers = (
                AuthorizationBlocker(
                    code="BUILTIN_BASE_ROLE_REQUIRED",
                    message="each user requires one non-expiring effective builtin base role",
                ),
            )
        return self._preview(
            role=role,
            assignments=(assignment,),
            proposed_role_capabilities=proposed,
            current_role_capabilities=current_caps if currently_effective else frozenset(),
            initial_blockers=initial_blockers,
            now=timestamp,
        )

    def _preview(
        self,
        *,
        role: Role,
        assignments: Sequence[UserRoleAssignment],
        proposed_role_capabilities: frozenset[str],
        current_role_capabilities: frozenset[str],
        now: datetime | None,
        initial_blockers: Sequence[AuthorizationBlocker] = (),
    ) -> AuthorizationChangePreview:
        timestamp = _utc(now)
        user_ids = tuple(dict.fromkeys(item.user_id for item in assignments))
        users = [self.identities.get_user(user_id) for user_id in user_ids]
        present_users = [user for user in users if user is not None]
        active_users = sum(user.status is UserStatus.ACTIVE for user in present_users)
        added = tuple(sorted(proposed_role_capabilities - current_role_capabilities))
        removed = tuple(sorted(current_role_capabilities - proposed_role_capabilities))
        affects_platform = PLATFORM_MANAGEMENT_CAPABILITY in removed
        blockers = list(initial_blockers)
        if affects_platform:
            losing_ids: set[str] = set()
            for assignment in assignments:
                user = self.identities.get_user(assignment.user_id)
                if user is None or not assignment_is_effective(
                    assignment,
                    role,
                    user.status,
                    timestamp,
                ):
                    continue
                other_capabilities: set[str] = set()
                overview = self.store.resolve_user_authorization(user.user_id, timestamp)
                for other_role in overview.roles:
                    if other_role.role_id == role.role_id:
                        continue
                    other_capabilities.update(
                        item.capability_key
                        for item in self.store.list_role_capabilities(other_role.role_id)
                    )
                if PLATFORM_MANAGEMENT_CAPABILITY not in other_capabilities:
                    losing_ids.add(user.user_id)
            remaining = set(self.store.active_platform_manager_ids(timestamp)) - losing_ids
            if not remaining:
                blockers.append(
                    AuthorizationBlocker(
                        code="LAST_PLATFORM_MANAGER",
                        message="at least one active platform manager is required",
                    )
                )
        return AuthorizationChangePreview(
            allowed=not blockers,
            affected_users=len(present_users),
            active_users=active_users,
            inactive_users=len(present_users) - active_users,
            added_capabilities=added,
            removed_capabilities=removed,
            affects_platform_manager=affects_platform,
            blockers=tuple(blockers),
        )

    def _summary(self, role: Role) -> RoleSummary:
        return RoleSummary(
            role=role,
            capability_count=len(self.store.list_role_capabilities(role.role_id)),
            member_count=len(self.store.list_role_assignments(role.role_id)),
        )

    def _required_role(self, role_id: str) -> Role:
        role = self.store.get_role(role_id)
        if role is None:
            raise RoleStoreConflict("ROLE_NOT_FOUND", "role not found")
        return role

    @staticmethod
    def _validate_capability_keys(keys: Sequence[str]) -> None:
        unknown = sorted(set(keys) - set(CAPABILITY_BY_KEY))
        if unknown:
            raise RoleStoreConflict(
                "CAPABILITY_NOT_REGISTERED",
                f"unregistered Capability: {unknown[0]}",
            )

    def _require(
        self,
        actor: IdentityPrincipal | AuthorizationContext,
        capability: str,
    ) -> AuthorizationContext:
        return self.authorization.require(actor, capability)

    def _require_any(
        self,
        actor: IdentityPrincipal | AuthorizationContext,
        capabilities: tuple[str, ...],
    ) -> AuthorizationContext:
        return self.authorization.require_any(actor, capabilities)


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    return current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
