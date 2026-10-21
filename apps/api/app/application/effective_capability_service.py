"""Deterministic, request-reusable effective Capability calculation."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.authorization.capabilities import (
    DEPLOYMENT_API_KEY_CAPABILITIES,
    capabilities_for_roles,
    is_registered_capability,
    platform_manager_role_values,
)
from app.domain.authorization.roles import Role
from app.domain.identity.models import IdentityPrincipal, UserStatus
from app.infrastructure.persistence.identity_store import IdentityStore


class CapabilityNotRegistered(KeyError):
    pass


class CapabilityDenied(PermissionError):
    def __init__(self, required_capabilities: tuple[str, ...]) -> None:
        self.required_capabilities = required_capabilities
        super().__init__("required Capability is missing")


@dataclass(frozen=True, slots=True)
class AuthorizationContext:
    actor_id: str
    actor_username: str
    user_status: UserStatus
    role_keys: tuple[str, ...]
    capability_keys: frozenset[str]
    authorization_revision: int
    credential_kind: str = "auth_session"
    role_details: tuple[Role, ...] = ()

    @property
    def user_id(self) -> str:
        """Compatibility projection for application services during Batch 1."""

        return self.actor_id

    def has_capability(self, key: str) -> bool:
        return key in self.capability_keys


class EffectiveCapabilityService:
    def __init__(self, store: IdentityStore) -> None:
        self.store = store

    @property
    def platform_manager_role_values(self) -> frozenset[str]:
        return platform_manager_role_values()

    def resolve(self, principal: IdentityPrincipal) -> AuthorizationContext:
        formal_roles = getattr(self.store, "roles", None)
        if principal.credential_kind == "legacy_api_key":
            if formal_roles is not None:
                resolved = formal_roles.resolve_role_authorization(principal.role.value)
                role_keys = resolved.role_keys
                capabilities = resolved.capability_keys
                revision = resolved.authorization_revision
                role_details = resolved.roles
            else:  # compatibility for narrow legacy test doubles
                role_keys = (principal.role.value,)
                capabilities = capabilities_for_roles(role_keys)
                revision = self.store.get_authorization_revision()
                role_details = ()
            return AuthorizationContext(
                actor_id=principal.user_id,
                actor_username=principal.username,
                user_status=UserStatus.ACTIVE,
                role_keys=role_keys,
                capability_keys=capabilities & DEPLOYMENT_API_KEY_CAPABILITIES,
                authorization_revision=revision,
                credential_kind=principal.credential_kind,
                role_details=role_details,
            )

        user = self.store.get_user(principal.user_id)
        if user is None:
            return AuthorizationContext(
                actor_id=principal.user_id,
                actor_username=principal.username,
                user_status=UserStatus.ARCHIVED,
                role_keys=(),
                capability_keys=frozenset(),
                authorization_revision=self.store.get_authorization_revision(),
                credential_kind=principal.credential_kind,
            )
        if formal_roles is not None:
            resolved = formal_roles.resolve_user_authorization(user.user_id)
            role_keys = resolved.role_keys
            capabilities = resolved.capability_keys
            revision = resolved.authorization_revision
            role_details = resolved.roles
        else:  # compatibility for legacy dependency overrides and focused fakes
            role_keys = (user.role.value,)
            capabilities = (
                capabilities_for_roles(role_keys)
                if user.status is UserStatus.ACTIVE
                else frozenset()
            )
            revision = self.store.get_authorization_revision()
            role_details = ()
        return AuthorizationContext(
            actor_id=user.user_id,
            actor_username=user.username,
            user_status=user.status,
            role_keys=role_keys,
            capability_keys=capabilities,
            authorization_revision=revision,
            credential_kind=principal.credential_kind,
            role_details=role_details,
        )

    def resolve_actor(self, actor_id: str) -> AuthorizationContext:
        """Resolve a persisted actor without inventing an authentication principal."""

        user = self.store.get_user(actor_id)
        if user is None:
            return AuthorizationContext(
                actor_id=actor_id,
                actor_username=actor_id,
                user_status=UserStatus.ARCHIVED,
                role_keys=(),
                capability_keys=frozenset(),
                authorization_revision=self.store.get_authorization_revision(),
                credential_kind="persisted_actor",
            )
        formal_roles = getattr(self.store, "roles", None)
        if formal_roles is not None:
            resolved = formal_roles.resolve_user_authorization(user.user_id)
            role_keys = resolved.role_keys
            capabilities = resolved.capability_keys
            revision = resolved.authorization_revision
            role_details = resolved.roles
        else:  # compatibility for focused IdentityStore doubles
            role_keys = (user.role.value,)
            capabilities = (
                capabilities_for_roles(role_keys)
                if user.status is UserStatus.ACTIVE
                else frozenset()
            )
            revision = self.store.get_authorization_revision()
            role_details = ()
        return AuthorizationContext(
            actor_id=user.user_id,
            actor_username=user.username,
            user_status=user.status,
            role_keys=role_keys,
            capability_keys=capabilities,
            authorization_revision=revision,
            credential_kind="persisted_actor",
            role_details=role_details,
        )

    def require(
        self,
        actor: IdentityPrincipal | AuthorizationContext,
        key: str,
    ) -> AuthorizationContext:
        self._validate_registered((key,))
        context = actor if isinstance(actor, AuthorizationContext) else self.resolve(actor)
        if context.user_status is not UserStatus.ACTIVE or key not in context.capability_keys:
            raise CapabilityDenied((key,))
        return context

    def require_any(
        self,
        actor: IdentityPrincipal | AuthorizationContext,
        keys: tuple[str, ...],
    ) -> AuthorizationContext:
        self._validate_registered(keys)
        context = actor if isinstance(actor, AuthorizationContext) else self.resolve(actor)
        if context.user_status is not UserStatus.ACTIVE or not any(
            key in context.capability_keys for key in keys
        ):
            raise CapabilityDenied(keys)
        return context

    def require_all(
        self,
        actor: IdentityPrincipal | AuthorizationContext,
        keys: tuple[str, ...],
    ) -> AuthorizationContext:
        self._validate_registered(keys)
        context = actor if isinstance(actor, AuthorizationContext) else self.resolve(actor)
        if context.user_status is not UserStatus.ACTIVE or not all(
            key in context.capability_keys for key in keys
        ):
            raise CapabilityDenied(keys)
        return context

    @staticmethod
    def _validate_registered(keys: tuple[str, ...]) -> None:
        if not keys or any(not is_registered_capability(key) for key in keys):
            raise CapabilityNotRegistered("unregistered Capability")
