"""Account, password and revocable browser-session application service."""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError

from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
    CapabilityNotRegistered,
    EffectiveCapabilityService,
)
from app.application.access.role_management_service import RoleManagementService
from app.domain.authorization.capabilities import PLATFORM_MANAGEMENT_CAPABILITY
from app.domain.identity.models import (
    IdentityPrincipal,
    LifecycleAvailability,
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
from app.domain.identity.passwords import hash_password, password_needs_rehash, verify_password
from app.infrastructure.persistence.identity_store import IdentityStore, IdentityStoreConflict

_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,63}$")
_DUMMY_PASSWORD_HASH = hash_password("not-a-real-user-password")
_SELF_EDITABLE_FIELDS = frozenset(
    {"display_name", "email", "phone", "position", "timezone", "language"}
)


class IdentityError(RuntimeError):
    pass


class InvalidCredentials(IdentityError):
    pass


class DuplicateUsername(IdentityError):
    pass


class UserNotFound(IdentityError):
    pass


class AdministratorRequired(IdentityError):
    pass


class LastAdminRequired(IdentityError):
    pass


class SelfDeactivationForbidden(IdentityError):
    pass


class SelfLifecycleForbidden(SelfDeactivationForbidden):
    pass


class LifecycleTransitionForbidden(IdentityError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PurgeBlocked(IdentityError):
    def __init__(self, eligibility: PurgeEligibility) -> None:
        super().__init__("user is not eligible for permanent purge")
        self.eligibility = eligibility


class PurgeConfirmationMismatch(IdentityError):
    pass


class SelfEditForbidden(IdentityError):
    pass


class SessionNotFound(IdentityError):
    pass


class InvalidPreference(IdentityError):
    pass


@dataclass(frozen=True, slots=True)
class LoginResult:
    token: str
    principal: IdentityPrincipal


class IdentityService:
    def __init__(
        self,
        store: IdentityStore,
        *,
        session_ttl_seconds: int = 12 * 60 * 60,
        max_login_attempts: int = 5,
        lockout_seconds: int = 15 * 60,
    ) -> None:
        self.store = store
        self.authorization = EffectiveCapabilityService(store)
        self.roles = RoleManagementService(
            store=store.roles,
            identities=store,
            authorization=self.authorization,
        )
        self.session_ttl_seconds = max(300, int(session_ttl_seconds))
        self.max_login_attempts = max(3, int(max_login_attempts))
        self.lockout_seconds = max(60, int(lockout_seconds))

    def bootstrap_admin(self, *, username: str, display_name: str, password: str) -> StoredUser:
        if self.store.get_user_by_username(username) is not None:
            raise DuplicateUsername("username already exists")
        return self._create_user(
            username=username,
            display_name=display_name,
            password=password,
            role=UserRole.ADMIN,
            email=None,
            department=None,
            must_change_password=False,
            created_by=None,
        )

    def login(self, username: str, password: str, *, now: datetime | None = None) -> LoginResult:
        return self._login(username, password, now=now, retry_changed_credentials=True)

    def _login(
        self, username: str, password: str, *, now: datetime | None, retry_changed_credentials: bool
    ) -> LoginResult:
        timestamp = _utc(now)
        user = self.store.get_user_by_username(username)
        candidate_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
        password_matches = verify_password(password, candidate_hash)
        locked = bool(user and user.locked_until and _utc(user.locked_until) > timestamp)
        if user is None or not password_matches or user.status is not UserStatus.ACTIVE or locked:
            if user is not None and user.status is UserStatus.ACTIVE and not locked:
                failed_count = user.failed_login_count + 1
                locked_until = (
                    timestamp + timedelta(seconds=self.lockout_seconds)
                    if failed_count >= self.max_login_attempts
                    else None
                )
                self.store.record_failed_login(
                    user.user_id,
                    locked_until=locked_until,
                    now=timestamp,
                )
            raise InvalidCredentials("invalid username or password")
        token = secrets.token_urlsafe(48)
        replacement = hash_password(password) if password_needs_rehash(candidate_hash) else None
        try:
            self.store.create_session(
                user_id=user.user_id,
                token_hash=_token_hash(token),
                expires_at=timestamp + timedelta(seconds=self.session_ttl_seconds),
                now=timestamp,
                verified_password_hash=candidate_hash,
                replacement_password_hash=replacement,
            )
        except IdentityStoreConflict as exc:
            if exc.code != "login_credentials_changed":
                raise
            if retry_changed_credentials:
                return self._login(username, password, now=now, retry_changed_credentials=False)
            raise InvalidCredentials("invalid username or password") from None
        principal = self.authenticate(token, now=timestamp)
        if principal is None:  # pragma: no cover - defensive invariant
            raise IdentityError("session creation failed")
        return LoginResult(token=token, principal=principal)

    def authenticate(
        self, token: str | None, *, now: datetime | None = None
    ) -> IdentityPrincipal | None:
        if not token:
            return None
        return self.store.get_principal_by_token_hash(_token_hash(token), now=_utc(now))

    def logout(self, token: str | None, *, now: datetime | None = None) -> None:
        principal = self.authenticate(token, now=now)
        if principal is not None:
            self.store.revoke_session(principal.session_id, now=_utc(now))

    def list_users(self, *, actor: IdentityPrincipal) -> list[StoredUser]:
        self._require_capability(actor, "identity.user.read")
        return self.store.list_users()

    def list_user_directory(
        self,
        *,
        actor: IdentityPrincipal,
        statuses: tuple[UserStatus, ...],
        query: str = "",
        page: int = 1,
        page_size: int = 50,
    ) -> UserDirectory:
        self._require_capability(actor, "identity.user.read")
        return self.store.list_user_directory(
            statuses=statuses,
            query=query,
            page=page,
            page_size=page_size,
        )

    def create_user(
        self,
        *,
        actor: IdentityPrincipal,
        username: str,
        display_name: str,
        password: str,
        role: UserRole,
        email: str | None = None,
    ) -> StoredUser:
        authorized = self._require_capability(actor, "identity.user.create")
        if self.store.get_user_by_username(username) is not None:
            raise DuplicateUsername("username already exists")
        return self._create_user(
            username=username,
            display_name=display_name,
            password=password,
            role=role,
            email=email,
            department=None,
            must_change_password=True,
            created_by=authorized.actor_id,
        )

    def update_user(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        now: datetime | None = None,
        **changes: object,
    ) -> StoredUser:
        authorized = self._require_capability(actor, "identity.user.edit")
        if "department" in changes:
            raise ValueError("department must be managed through canonical membership")
        if "is_active" in changes or "status" in changes:
            raise LifecycleTransitionForbidden(
                "LIFECYCLE_ENDPOINT_REQUIRED",
                "account status must be changed through a lifecycle endpoint",
            )
        if "role" in changes:
            self._require_capability(authorized, "identity.role.assign")
        try:
            return self.store.update_user_as_platform_manager(
                actor_user_id=authorized.actor_id,
                user_id=user_id,
                now=_utc(now),
                **changes,
            )
        except IdentityStoreConflict as exc:
            self._raise_store_conflict(exc)
        raise AssertionError("unreachable")

    def deactivate_user(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        reason: str = "管理员停用账号",
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> StoredUser:
        return self._transition_user_status(
            actor=actor,
            user_id=user_id,
            allowed_from=(UserStatus.ACTIVE,),
            target_status=UserStatus.DISABLED,
            action="USER_DEACTIVATED",
            reason=reason,
            ip_address=ip_address,
            now=now,
            forbid_self=True,
            required_capability="identity.user.deactivate",
        )

    def reactivate_user(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        reason: str = "管理员重新启用账号",
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> StoredUser:
        return self._transition_user_status(
            actor=actor,
            user_id=user_id,
            allowed_from=(UserStatus.DISABLED,),
            target_status=UserStatus.ACTIVE,
            action="USER_REACTIVATED",
            reason=reason,
            ip_address=ip_address,
            now=now,
            forbid_self=False,
            required_capability="identity.user.reactivate",
        )

    def archive_user(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        reason: str = "管理员归档账号",
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> StoredUser:
        return self._transition_user_status(
            actor=actor,
            user_id=user_id,
            allowed_from=(UserStatus.ACTIVE, UserStatus.DISABLED),
            target_status=UserStatus.ARCHIVED,
            action="USER_ARCHIVED",
            reason=reason,
            ip_address=ip_address,
            now=now,
            forbid_self=True,
            required_capability="identity.user.archive",
        )

    def restore_user(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        reason: str = "管理员恢复归档账号",
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> StoredUser:
        return self._transition_user_status(
            actor=actor,
            user_id=user_id,
            allowed_from=(UserStatus.ARCHIVED,),
            target_status=UserStatus.DISABLED,
            action="USER_RESTORED",
            reason=reason,
            ip_address=ip_address,
            now=now,
            forbid_self=False,
            required_capability="identity.user.restore",
        )

    def check_purge_eligibility(
        self, *, actor: IdentityPrincipal, user_id: str
    ) -> PurgeEligibility:
        authorized = self._require_capability(actor, "identity.user.purge")
        try:
            return self.store.check_purge_eligibility(
                actor_user_id=authorized.actor_id,
                user_id=user_id,
            )
        except IdentityStoreConflict as exc:
            self._raise_store_conflict(exc)
        raise AssertionError("unreachable")

    def check_archive_availability(
        self, *, actor: IdentityPrincipal, user_id: str
    ) -> LifecycleAvailability:
        """Read-only preview for operator tooling; the write rechecks atomically."""

        authorized = self._require_capability(actor, "identity.user.archive")
        target = self._user(user_id)
        if target.user_id == authorized.actor_id:
            return LifecycleAvailability(False, "CURRENT_USER_PROTECTED", "当前账号不能归档自己")
        if target.status is UserStatus.ARCHIVED:
            return LifecycleAvailability(False, "ALREADY_ARCHIVED", "账号已经归档")
        if (
            target.role.value in self.authorization.platform_manager_role_values
            and target.status is UserStatus.ACTIVE
            and self.store.count_active_admins() <= 1
        ):
            return LifecycleAvailability(
                False, "LAST_ACTIVE_ADMIN", "最后一个有效平台管理员不能归档"
            )
        return LifecycleAvailability(True)

    def purge_user(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        username_confirmation: str,
        reason: str,
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> PurgeResult:
        authorized = self._require_capability(actor, "identity.user.purge")
        target = self._user(user_id)
        if normalize_username(username_confirmation) != target.username:
            raise PurgeConfirmationMismatch("username confirmation does not match")
        try:
            return self.store.purge_user(
                actor_user_id=authorized.actor_id,
                user_id=user_id,
                reason=_required_reason(reason),
                ip_address=ip_address,
                now=now,
            )
        except IdentityStoreConflict as exc:
            self._raise_store_conflict(exc)
        raise AssertionError("unreachable")

    def update_own_profile(
        self, *, actor: IdentityPrincipal, now: datetime | None = None, **changes: object
    ) -> StoredUser:
        """Self-service profile edit, deliberately narrower than `update_user`.

        `role`, `is_active` and `must_change_password` stay admin-only: a user
        editing their own profile must never be able to escalate their own
        privileges or reactivate a disabled account (iron law: privilege changes
        are an administrator action, never a self-service one)."""

        unsupported = sorted(set(changes) - _SELF_EDITABLE_FIELDS)
        if unsupported:
            raise SelfEditForbidden(f"fields are not self-editable: {unsupported}")
        self._user(actor.user_id)
        updated = self.store.update_user(actor.user_id, now=_utc(now), **changes)
        if updated is None:  # pragma: no cover - checked immediately above
            raise UserNotFound("user not found")
        return updated

    def get_user(self, user_id: str) -> StoredUser:
        return self._user(user_id)

    def record_activity(
        self,
        *,
        user_id: str,
        username: str,
        action: str,
        module: str,
        outcome: str = "ok",
        detail: str = "",
        ip_address: str | None = None,
        actor_user_id: str | None = None,
        previous_status: UserStatus | None = None,
        new_status: UserStatus | None = None,
        reason: str | None = None,
        metadata: dict[str, object] | None = None,
        now: datetime | None = None,
    ) -> None:
        """Never let the trail break the action it is describing: an audit write
        failure must not turn a successful sign-in into a 500."""

        try:
            self.store.record_activity(
                user_id=user_id,
                username=username,
                action=action,
                module=module,
                outcome=outcome,
                detail=detail,
                ip_address=ip_address,
                actor_user_id=actor_user_id,
                previous_status=previous_status,
                new_status=new_status,
                reason=reason,
                metadata=metadata,
                now=_utc(now),
            )
        except Exception:  # pragma: no cover - defensive, storage-dependent
            return

    def list_own_activity(self, *, actor: IdentityPrincipal, limit: int = 50) -> list[UserActivity]:
        return self.store.list_activity(actor.user_id, limit=max(1, min(int(limit), 200)))

    def get_own_preferences(self, *, actor: IdentityPrincipal) -> UserPreferences:
        return self.store.get_preferences(actor.user_id)

    def update_own_preferences(
        self, *, actor: IdentityPrincipal, now: datetime | None = None, **changes: object
    ) -> UserPreferences:
        page_size = changes.get("page_size")
        if page_size is not None and not 1 <= int(page_size) <= 200:
            raise InvalidPreference("page_size must be between 1 and 200")
        self._user(actor.user_id)
        return self.store.upsert_preferences(actor.user_id, now=_utc(now), **changes)

    def list_own_sessions(
        self, *, actor: IdentityPrincipal, now: datetime | None = None
    ) -> list[StoredSession]:
        return self.store.list_user_sessions(actor.user_id, now=_utc(now))

    def revoke_own_session(
        self, *, actor: IdentityPrincipal, session_id: str, now: datetime | None = None
    ) -> None:
        """Sign one of the caller's own sessions out.

        The ownership check is the whole point: a session id is a bearer-ish
        identifier, so without it any authenticated user could sign out any
        other user by guessing or replaying an id."""

        target = self.store.get_session(session_id)
        if target is None or target.user_id != actor.user_id:
            raise SessionNotFound("session not found")
        self.store.revoke_session(session_id, now=_utc(now))

    def revoke_other_sessions(
        self, *, actor: IdentityPrincipal, now: datetime | None = None
    ) -> int:
        timestamp = _utc(now)
        others = [
            item
            for item in self.store.list_user_sessions(actor.user_id, now=timestamp)
            if item.session_id != actor.session_id
        ]
        for item in others:
            self.store.revoke_session(item.session_id, now=timestamp)
        return len(others)

    def reset_password(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        new_password: str,
        now: datetime | None = None,
    ) -> StoredUser:
        self._require_capability(actor, "identity.user.reset_password")
        self._user(user_id)
        updated = self.store.update_password(
            user_id,
            password_hash=hash_password(new_password),
            must_change_password=True,
            now=_utc(now),
        )
        if updated is None:  # pragma: no cover - checked immediately above
            raise UserNotFound("user not found")
        self.store.revoke_user_sessions(user_id, now=_utc(now))
        return updated

    def change_password(
        self,
        *,
        actor: IdentityPrincipal,
        current_password: str,
        new_password: str,
        now: datetime | None = None,
    ) -> None:
        current = self._user(actor.user_id)
        if not verify_password(current_password, current.password_hash):
            raise InvalidCredentials("invalid username or password")
        self.store.update_password(
            actor.user_id,
            password_hash=hash_password(new_password),
            must_change_password=False,
            now=_utc(now),
        )
        self.store.revoke_user_sessions(actor.user_id, now=_utc(now))

    def _create_user(
        self,
        *,
        username: str,
        display_name: str,
        password: str,
        role: UserRole,
        email: str | None,
        department: str | None,
        must_change_password: bool,
        created_by: str | None,
    ) -> StoredUser:
        normalized = normalize_username(username)
        if not _USERNAME_RE.fullmatch(normalized):
            raise ValueError("username must be 3-64 letters, numbers, dots, dashes or underscores")
        name = str(display_name or "").strip()
        if not name or len(name) > 128:
            raise ValueError("display name must contain 1-128 characters")
        try:
            return self.store.create_user(
                username=normalized,
                display_name=name,
                password_hash=hash_password(password),
                role=role,
                email=email,
                department=department,
                must_change_password=must_change_password,
                created_by=created_by,
            )
        except IntegrityError as exc:
            raise DuplicateUsername("username already exists") from exc

    def _user(self, user_id: str) -> StoredUser:
        user = self.store.get_user(user_id)
        if user is None:
            raise UserNotFound("user not found")
        return user

    def _transition_user_status(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        allowed_from: tuple[UserStatus, ...],
        target_status: UserStatus,
        action: str,
        reason: str,
        ip_address: str | None,
        now: datetime | None,
        forbid_self: bool,
        required_capability: str,
    ) -> StoredUser:
        authorized = self._require_capability(actor, required_capability)
        try:
            return self.store.transition_user_status(
                actor_user_id=authorized.actor_id,
                user_id=user_id,
                allowed_from=allowed_from,
                target_status=target_status,
                action=action,
                reason=_required_reason(reason),
                ip_address=ip_address,
                now=now,
                forbid_self=forbid_self,
            )
        except IdentityStoreConflict as exc:
            self._raise_store_conflict(exc)
        raise AssertionError("unreachable")

    @staticmethod
    def _raise_store_conflict(exc: IdentityStoreConflict) -> None:
        if exc.code == "USER_NOT_FOUND":
            raise UserNotFound(str(exc)) from exc
        if exc.code == "CURRENT_USER_PROTECTED":
            raise SelfLifecycleForbidden(str(exc)) from exc
        if exc.code == "LAST_ACTIVE_ADMIN":
            raise LastAdminRequired(str(exc)) from exc
        if exc.code == "ACTOR_NOT_ACTIVE_ADMIN":
            raise AdministratorRequired(str(exc)) from exc
        if exc.code == "PURGE_BLOCKED" and exc.eligibility is not None:
            raise PurgeBlocked(exc.eligibility) from exc
        raise LifecycleTransitionForbidden(exc.code, str(exc)) from exc

    def _require_capability(
        self,
        actor: IdentityPrincipal | AuthorizationContext,
        capability_key: str,
    ) -> AuthorizationContext:
        try:
            return self.authorization.require(actor, capability_key)
        except (CapabilityDenied, CapabilityNotRegistered) as exc:
            raise AdministratorRequired("required Capability is missing") from exc

    def _require_admin(
        self, actor: IdentityPrincipal | AuthorizationContext
    ) -> AuthorizationContext:
        """Deprecated Batch 1 compatibility seam for direct service callers."""

        return self._require_capability(actor, PLATFORM_MANAGEMENT_CAPABILITY)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _required_reason(value: str) -> str:
    normalized = str(value or "").strip()
    if len(normalized) < 3 or len(normalized) > 256:
        raise ValueError("reason must contain 3-256 characters")
    return normalized


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    return current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
