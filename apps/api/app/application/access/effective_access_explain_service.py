"""Read-only explanation facade over the formal authorization services."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Callable

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.authorization.effective_access_explain import (
    EffectiveAccessExplanation,
    ExplainedGrantSource,
    ExplainedMembership,
    ExplainedRole,
    ExplainedDataQueryRule,
)
from app.domain.identity.departments import Department, UserDepartmentMembership
from app.domain.identity.ports import ResourceAuthorizationStorePort
from app.domain.knowledge_base.access_grants import KnowledgeBaseAccessGrant, ResourceType
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_authorized_knowledge_base_snapshot_source import (
    SqliteAuthorizedKnowledgeBaseSnapshotSource,
)
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)


class EffectiveAccessExplainForbidden(PermissionError):
    pass


class EffectiveAccessExplainUnsupported(ValueError):
    pass


class EffectiveAccessExplainService:
    """Explain, but never recreate, the V1/V2 authorization calculations."""

    _REQUIRED_CAPABILITY = "knowledge.query.execute"

    def __init__(
        self,
        *,
        runtime_mode: str,
        identities: IdentityStore,
        memberships: DepartmentMembershipStore,
        resource_authorization: ResourceAuthorizationStorePort,
        governance: SqliteKnowledgeBaseGovernanceStore,
        availability: SqliteAuthorizedKnowledgeBaseSnapshotSource,
        clock: Callable[[], datetime] | None = None,
        database_source_ids: tuple[str, ...] = (),
        available_database_source_ids: tuple[str, ...] | None = None,
        data_query_rules=None,
    ) -> None:
        if runtime_mode not in {"legacy", "shadow", "enforce"}:
            raise ValueError("invalid_resource_authorization_runtime_mode")
        self._runtime_mode = runtime_mode
        self._identities = identities
        self._memberships = memberships
        self._resource_authorization = resource_authorization
        self._governance = governance
        self._availability = availability
        self._clock = clock or (lambda: datetime.now(UTC))
        self._database_source_ids = frozenset(database_source_ids)
        self._available_database_source_ids = frozenset(
            database_source_ids
            if available_database_source_ids is None
            else available_database_source_ids
        )
        self._data_query_rules = data_query_rules

    def explain(
        self,
        *,
        actor: AuthorizationContext,
        user_id: str,
        resource_type: str,
        resource_id: str,
        action: str,
    ) -> EffectiveAccessExplanation:
        self._require(actor)
        is_database = resource_type == "DATABASE_SOURCE"
        is_rule = resource_type == "DATA_QUERY_RULE"
        if (
            resource_type not in {"KNOWLEDGE_BASE", "DATABASE_SOURCE", "DATA_QUERY_RULE"}
            or action != "QUERY"
            or (is_database and not self._database_source_ids)
            or (is_rule and self._data_query_rules is None)
        ):
            raise EffectiveAccessExplainUnsupported("effective_access_explain_target_unsupported")
        required_capability = (
            "business.analytics.execute" if is_database or is_rule else self._REQUIRED_CAPABILITY
        )
        rule = None
        if is_rule:
            rule = next(
                (
                    entry
                    for entry in self._data_query_rules.list_rules(actor=actor, management=True)
                    if entry.rule_id == resource_id
                ),
                None,
            )
            if rule is None:
                raise EffectiveAccessExplainUnsupported(
                    "effective_access_explain_target_unsupported"
                )
        now = self._aware_now()
        user = self._identities.get_user(user_id)
        formal = self._identities.roles.resolve_user_authorization(user_id, now=now)
        account_status = user.status.value if user is not None else "NOT_FOUND"
        capability_allowed = bool(
            user is not None
            and user.status.value == "ACTIVE"
            and user.is_active
            and required_capability in formal.capability_keys
        )
        comparison = self._resource_authorization.compare_v1_and_v2(
            actor_id=user_id,
            evaluated_at=now,
        )
        v1_allowed = (
            not (is_database or is_rule) and resource_id in comparison.v1_knowledge_base_ids
        )
        v2_resource = next(
            (
                item
                for item in comparison.v2.authorized_resources
                if item.resource_id == resource_id and item.resource_type.value == resource_type
            ),
            None,
        )
        source_resource = next(
            (
                item
                for item in comparison.v2.authorized_resources
                if rule
                and item.resource_id == rule.source_id
                and item.resource_type is ResourceType.DATABASE_SOURCE
            ),
            None,
        )
        v2_allowed = v2_resource is not None and (not is_rule or source_resource is not None)
        effective_source = "V2" if is_rule or self._runtime_mode == "enforce" else "V1"
        effective_resource_allowed = v2_allowed if effective_source == "V2" else v1_allowed
        grants = self._grants(resource_id, ResourceType(resource_type))
        resource_sources = v2_resource.sources if v2_resource is not None else ()
        assignments = (
            self._identities.roles.list_user_role_assignments(user_id)
            if any(
                source.source_kind.value == "SUPER_ADMIN_ROLE"
                for source in (
                    *resource_sources,
                    *(source_resource.sources if source_resource else ()),
                )
            )
            else ()
        )
        sources = self._sources(resource_sources, grants, assignments)
        source_grants = self._grants(rule.source_id, ResourceType.DATABASE_SOURCE) if rule else ()
        source_sources = (
            self._sources(source_resource.sources, source_grants, assignments)
            if source_resource
            else ()
        )
        memberships = self._memberships_for(user_id, sources + source_sources, now)
        available, availability_reason = (
            (
                resource_id in self._available_database_source_ids,
                None
                if resource_id in self._available_database_source_ids
                else (
                    "DATABASE_SOURCE_DISABLED"
                    if resource_id in self._database_source_ids
                    else "DATABASE_SOURCE_NOT_REGISTERED"
                ),
            )
            if is_database
            else (False, None)
            if is_rule
            else self._availability_for(resource_id)
        )
        if is_rule:
            available = rule.ready and rule.enabled
            availability_reason = (
                "DATA_QUERY_RULE_DISABLED"
                if not rule.enabled
                else "DATA_QUERY_RULE_DEFINITION_CONFLICT"
                if rule.source_ready and not rule.ready
                else "DATA_QUERY_RULE_NOT_READY"
                if not rule.ready
                else None
            )
        reasons: list[str] = []
        if not capability_allowed:
            reasons.append("FUNCTION_NOT_ALLOWED")
        if is_rule:
            if source_resource is None:
                reasons.append("SOURCE_NOT_AUTHORIZED")
                reasons.extend(
                    self._inactive_grant_reasons(source_grants, user_id, memberships, now, "SOURCE")
                )
            if v2_resource is None:
                reasons.append("RULE_NOT_AUTHORIZED")
                reasons.extend(
                    self._inactive_grant_reasons(grants, user_id, memberships, now, "RULE")
                )
            if not available:
                if effective_resource_allowed and capability_allowed:
                    reasons.append("AUTHORIZED_BUT_UNAVAILABLE")
                reasons.append(availability_reason)
        elif not capability_allowed:
            pass
        elif not effective_resource_allowed:
            reasons.append("RESOURCE_NOT_AUTHORIZED")
        elif not available:
            reasons.append("AUTHORIZED_BUT_UNAVAILABLE")
            if availability_reason:
                reasons.append(availability_reason)
        decision = (
            "ALLOW" if capability_allowed and effective_resource_allowed and available else "DENY"
        )

        return EffectiveAccessExplanation(
            actor_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            action=action,
            decision=decision,
            runtime_mode=self._runtime_mode,
            authorization_revision=comparison.v2.authorization_revision,
            account_status=account_status,
            functional_capability=required_capability,
            functional_capability_allowed=capability_allowed,
            roles=tuple(ExplainedRole(role.role_id, role.key, role.name) for role in formal.roles),
            memberships=memberships,
            v1_allowed=v1_allowed,
            v2_allowed=v2_allowed,
            effective_decision_source=effective_source,
            resource_available=available,
            availability_reason=availability_reason,
            resource_sources=sources,
            reason_codes=tuple(dict.fromkeys(reasons)),
            evaluated_at=now,
            data_query_rule=ExplainedDataQueryRule(
                rule_id=rule.rule_id,
                source_id=rule.source_id,
                source_authorized=source_resource is not None,
                rule_authorized=v2_resource is not None,
                enabled=rule.enabled,
                ready=rule.ready,
                source_ready=rule.source_ready,
                source_sources=source_sources,
            )
            if rule
            else None,
        )

    @staticmethod
    def _inactive_grant_reasons(grants, user_id, memberships, now, prefix):
        """Describe inactive relationships only; the canonical resolver decides access."""
        department_ids = {item.department_id for item in memberships}
        reasons = []
        for grant in grants:
            if not (
                grant.subject_type.value == "ORGANIZATION"
                or grant.subject_type.value == "USER"
                and grant.subject_id == user_id
                or grant.subject_type.value == "DEPARTMENT"
                and grant.subject_id in department_ids
            ):
                continue
            if grant.status.value != "ACTIVE":
                reasons.append(f"{prefix}_GRANT_{grant.status.value}")
            if grant.valid_from is not None and grant.valid_from > now:
                reasons.append(f"{prefix}_GRANT_NOT_STARTED")
            if grant.valid_until is not None and grant.valid_until <= now:
                reasons.append(f"{prefix}_GRANT_EXPIRED")
        return reasons

    def _grants(
        self, resource_id: str, resource_type: ResourceType
    ) -> tuple[KnowledgeBaseAccessGrant, ...]:
        try:
            return (
                self._governance.list_grants(resource_id)
                if resource_type is ResourceType.KNOWLEDGE_BASE
                else self._governance.list_grants(resource_id, resource_type=resource_type)
            )
        except Exception:
            # The formal comparator remains authoritative for authorization;
            # unavailable descriptive metadata must not change its decision.
            return ()

    def _sources(
        self,
        sources,
        grants: tuple[KnowledgeBaseAccessGrant, ...],
        assignments=(),
    ) -> tuple[ExplainedGrantSource, ...]:
        by_id = {grant.grant_id: grant for grant in grants}
        roles_by_id = {assignment.assignment_id: assignment for assignment in assignments}
        return tuple(
            ExplainedGrantSource(
                source_kind=source.source_kind.value,
                grant_id=source.grant_id,
                subject_type=source.subject_type,
                subject_id=source.subject_id,
                membership_id=source.membership_id,
                membership_type=source.membership_type,
                status=by_id.get(source.grant_id).status.value
                if source.grant_id in by_id
                else "ACTIVE"
                if source.grant_id in roles_by_id
                else None,
                valid_from=by_id.get(source.grant_id).valid_from
                if source.grant_id in by_id
                else roles_by_id[source.grant_id].valid_from
                if source.grant_id in roles_by_id
                else None,
                valid_until=by_id.get(source.grant_id).valid_until
                if source.grant_id in by_id
                else roles_by_id[source.grant_id].valid_until
                if source.grant_id in roles_by_id
                else None,
                grant_reason=by_id.get(source.grant_id).grant_reason
                if source.grant_id in by_id
                else roles_by_id[source.grant_id].reason
                if source.grant_id in roles_by_id
                else None,
            )
            for source in sources
        )

    def _memberships_for(
        self, user_id: str, sources: tuple[ExplainedGrantSource, ...], now: datetime
    ) -> tuple[ExplainedMembership, ...]:
        departments = {item.department_id: item for item in self._memberships.list_departments()}
        source_ids = {item.membership_id for item in sources if item.membership_id}
        return tuple(
            self._membership_projection(
                item, departments.get(item.department_id), item.membership_id in source_ids, now
            )
            for item in self._memberships.list_memberships(user_id)
        )

    @staticmethod
    def _membership_projection(
        item: UserDepartmentMembership,
        department: Department | None,
        participates: bool,
        now: datetime,
    ) -> ExplainedMembership:
        reasons: list[str] = []
        if item.status.value != "ACTIVE":
            reasons.append("MEMBERSHIP_INACTIVE")
        if not item.access_enabled:
            reasons.append("MEMBERSHIP_ACCESS_DISABLED")
        if item.valid_from is not None and item.valid_from > now:
            reasons.append("MEMBERSHIP_NOT_STARTED")
        if item.valid_until is not None and item.valid_until <= now:
            reasons.append("MEMBERSHIP_EXPIRED")
        if department is None:
            reasons.append("DEPARTMENT_NOT_FOUND")
        elif department.status.value != "ACTIVE":
            reasons.append("DEPARTMENT_DISABLED")
        return ExplainedMembership(
            membership_id=item.membership_id,
            department_id=item.department_id,
            department_code=department.department_code if department else None,
            department_name=department.display_name if department else None,
            department_status=department.status.value if department else None,
            membership_type=item.membership_type.value,
            membership_status=item.status.value,
            access_enabled=item.access_enabled,
            valid_from=item.valid_from,
            valid_until=item.valid_until,
            participates_in_v2=participates,
            reason_codes=tuple(reasons),
        )

    def _availability_for(self, resource_id: str) -> tuple[bool, str | None]:
        try:
            self._availability.read_authorized_release_records((resource_id,))
            return True, None
        except KnowledgeBaseSnapshotError as exc:
            return False, str(exc)
        except Exception:
            return False, "KNOWLEDGE_BASE_AVAILABILITY_UNAVAILABLE"

    @staticmethod
    def _require(actor: AuthorizationContext) -> None:
        if actor.credential_kind != "auth_session" or not actor.has_capability(
            "authorization.grant.read"
        ):
            raise EffectiveAccessExplainForbidden("session Capability required")

    def _aware_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            raise ValueError("effective access explain clock must be timezone-aware")
        return value.astimezone(UTC)
