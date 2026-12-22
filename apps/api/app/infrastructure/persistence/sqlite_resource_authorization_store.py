"""Batched resolver for Resource Authorization V2.

It deliberately owns no ScopeGrant, chat, release or snapshot behavior.  The
legacy V1 projection below exists solely for administrator diagnostics.
"""

from __future__ import annotations

from app.domain.db.lf_order_detail import PROTECTED_DETAIL_RULES

from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import or_, select

from app.domain.identity.resource_authorization import (
    AuthorizedResource,
    ResourceAuthorizationComparison,
    ResourceAuthorizationDifference,
    ResourceAuthorizationDifferenceKind,
    ResourceAuthorizationResult,
    ResourceAuthorizationPreview,
    ResourceGrantSource,
    ResourceGrantSourceKind,
)
from app.domain.knowledge_base.access_grants import GrantCapability, ResourceType
from app.domain.authorization.capabilities import (
    ALL_RESOURCE_QUERY_CAPABILITY,
    SUPER_ADMIN_ROLE_KEY,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    AuthorizationStateRow,
    DepartmentRow,
    KnowledgeBaseAccessGrantRow,
    KnowledgeBaseRow,
    UserDepartmentMembershipRow,
    UserRow,
    RoleRow,
    RoleCapabilityRow,
    UserRoleAssignmentRow,
)


class SqliteResourceAuthorizationStore:
    """Read authoritative identity and Grant facts in a bounded number of queries."""

    def __init__(
        self,
        sessions: SessionFactory,
        *,
        canonical_organization_id: str,
        enterprise_resource_authorization_enabled: bool = False,
        database_source_ids: tuple[str, ...] = (),
        data_query_rule_ids: tuple[str, ...] = (),
    ) -> None:
        organization_id = str(canonical_organization_id or "").strip()
        if not organization_id:
            raise ValueError("canonical_organization_id_required")
        self._sessions = sessions
        self._canonical_organization_id = organization_id
        self._enterprise_enabled = enterprise_resource_authorization_enabled
        self._database_source_ids = frozenset(database_source_ids)
        self._data_query_rule_ids = frozenset(data_query_rule_ids)

    def resolve(
        self,
        *,
        actor_id: str,
        evaluated_at: datetime | None = None,
    ) -> ResourceAuthorizationResult:
        now = _utc(evaluated_at)
        with self._sessions() as session:
            state = session.get(AuthorizationStateRow, 1)
            revision = int(state.revision) if state is not None else 0
            user = session.get(UserRow, actor_id)
            if user is None or user.status != "ACTIVE" or user.is_active is not True:
                return ResourceAuthorizationResult(actor_id, revision, (), now)
            resource_types = [ResourceType.KNOWLEDGE_BASE.value]
            if self._enterprise_enabled:
                resource_types.extend(
                    (ResourceType.DATABASE_SOURCE.value, ResourceType.DATA_QUERY_RULE.value)
                )

            all_memberships = session.scalars(
                select(UserDepartmentMembershipRow).where(
                    UserDepartmentMembershipRow.user_id == actor_id,
                    UserDepartmentMembershipRow.status == "ACTIVE",
                )
            ).all()

            memberships = session.scalars(
                select(UserDepartmentMembershipRow)
                .join(
                    DepartmentRow,
                    DepartmentRow.department_id == UserDepartmentMembershipRow.department_id,
                )
                .where(
                    UserDepartmentMembershipRow.user_id == actor_id,
                    UserDepartmentMembershipRow.status == "ACTIVE",
                    UserDepartmentMembershipRow.access_enabled.is_(True),
                    DepartmentRow.status == "ACTIVE",
                    or_(
                        UserDepartmentMembershipRow.valid_from.is_(None),
                        UserDepartmentMembershipRow.valid_from <= now,
                    ),
                    or_(
                        UserDepartmentMembershipRow.valid_until.is_(None),
                        UserDepartmentMembershipRow.valid_until > now,
                    ),
                )
                .order_by(UserDepartmentMembershipRow.membership_id)
            ).all()
            membership_by_department: dict[str, list[UserDepartmentMembershipRow]] = defaultdict(
                list
            )
            for membership in memberships:
                membership_by_department[membership.department_id].append(membership)

            subjects = [
                (KnowledgeBaseAccessGrantRow.subject_type == "ORGANIZATION")
                & (KnowledgeBaseAccessGrantRow.subject_id == self._canonical_organization_id),
                (KnowledgeBaseAccessGrantRow.subject_type == "USER")
                & (KnowledgeBaseAccessGrantRow.subject_id == actor_id),
            ]
            if membership_by_department:
                subjects.append(
                    (KnowledgeBaseAccessGrantRow.subject_type == "DEPARTMENT")
                    & (
                        KnowledgeBaseAccessGrantRow.subject_id.in_(
                            tuple(sorted(membership_by_department))
                        )
                    )
                )
            active_kbs = set(
                session.scalars(
                    select(KnowledgeBaseRow.kb_id).where(KnowledgeBaseRow.status == "active")
                )
            )
            grants = session.scalars(
                select(KnowledgeBaseAccessGrantRow)
                .where(
                    KnowledgeBaseAccessGrantRow.resource_type.in_(resource_types),
                    KnowledgeBaseAccessGrantRow.capability == GrantCapability.QUERY.value,
                    KnowledgeBaseAccessGrantRow.status == "ACTIVE",
                    _or_all(subjects),
                    or_(
                        KnowledgeBaseAccessGrantRow.valid_from.is_(None),
                        KnowledgeBaseAccessGrantRow.valid_from <= now,
                    ),
                    or_(
                        KnowledgeBaseAccessGrantRow.valid_until.is_(None),
                        KnowledgeBaseAccessGrantRow.valid_until > now,
                    ),
                )
                .order_by(
                    KnowledgeBaseAccessGrantRow.knowledge_base_id,
                    KnowledgeBaseAccessGrantRow.grant_id,
                )
            ).all()

            source_map: dict[tuple[ResourceType, str], list[ResourceGrantSource]] = defaultdict(
                list
            )
            for grant in grants:
                kind = ResourceType(grant.resource_type)
                resource_id = (
                    grant.knowledge_base_id
                    if kind is ResourceType.KNOWLEDGE_BASE
                    else grant.database_source_id
                    if kind is ResourceType.DATABASE_SOURCE
                    else grant.query_rule_id
                )
                if (
                    not resource_id
                    or (kind is ResourceType.KNOWLEDGE_BASE and resource_id not in active_kbs)
                    or (
                        kind is ResourceType.DATABASE_SOURCE
                        and resource_id not in self._database_source_ids
                    )
                    or (
                        kind is ResourceType.DATA_QUERY_RULE
                        and (
                            resource_id not in self._data_query_rule_ids
                            or resource_id in PROTECTED_DETAIL_RULES
                        )
                    )
                ):
                    continue
                key = (kind, resource_id)
                if grant.subject_type == "ORGANIZATION":
                    source_map[key].append(
                        ResourceGrantSource(
                            source_kind=ResourceGrantSourceKind.ORGANIZATION_GRANT,
                            grant_id=grant.grant_id,
                            subject_type=grant.subject_type,
                            subject_id=grant.subject_id,
                        )
                    )
                    continue
                if grant.subject_type == "USER":
                    source_map[key].append(
                        ResourceGrantSource(
                            source_kind=ResourceGrantSourceKind.DIRECT_USER_GRANT,
                            grant_id=grant.grant_id,
                            subject_type=grant.subject_type,
                            subject_id=grant.subject_id,
                        )
                    )
                    continue
                for membership in membership_by_department.get(grant.subject_id, ()):
                    source_map[key].append(
                        ResourceGrantSource(
                            source_kind=ResourceGrantSourceKind.DEPARTMENT_GRANT,
                            grant_id=grant.grant_id,
                            subject_type=grant.subject_type,
                            subject_id=grant.subject_id,
                            membership_id=membership.membership_id,
                            membership_type=membership.membership_type,
                        )
                    )
            related_department_ids = tuple(
                sorted({membership.department_id for membership in all_memberships})
            )
            boundary_subjects = [
                (KnowledgeBaseAccessGrantRow.subject_type == "ORGANIZATION")
                & (KnowledgeBaseAccessGrantRow.subject_id == self._canonical_organization_id),
                (KnowledgeBaseAccessGrantRow.subject_type == "USER")
                & (KnowledgeBaseAccessGrantRow.subject_id == actor_id),
            ]
            if related_department_ids:
                boundary_subjects.append(
                    (KnowledgeBaseAccessGrantRow.subject_type == "DEPARTMENT")
                    & (KnowledgeBaseAccessGrantRow.subject_id.in_(related_department_ids))
                )
            boundary_grants = session.scalars(
                select(KnowledgeBaseAccessGrantRow).where(
                    KnowledgeBaseAccessGrantRow.resource_type.in_(resource_types),
                    KnowledgeBaseAccessGrantRow.capability == GrantCapability.QUERY.value,
                    KnowledgeBaseAccessGrantRow.status == "ACTIVE",
                    _or_all(boundary_subjects),
                )
            ).all()
            role_assignments = []
            if self._enterprise_enabled:
                role_assignments = session.scalars(
                    select(UserRoleAssignmentRow)
                    .join(RoleRow, RoleRow.role_id == UserRoleAssignmentRow.role_id)
                    .join(RoleCapabilityRow, RoleCapabilityRow.role_id == RoleRow.role_id)
                    .where(
                        UserRoleAssignmentRow.user_id == actor_id,
                        RoleRow.role_key == SUPER_ADMIN_ROLE_KEY,
                        RoleRow.role_type == "BUILTIN",
                        RoleRow.protected.is_(True),
                        RoleRow.status == "ACTIVE",
                        RoleCapabilityRow.capability_key == ALL_RESOURCE_QUERY_CAPABILITY,
                    )
                ).all()
                for assignment in role_assignments:
                    if (
                        assignment.valid_from is not None and _utc(assignment.valid_from) > now
                    ) or (
                        assignment.valid_until is not None and _utc(assignment.valid_until) <= now
                    ):
                        continue
                    lineage = ResourceGrantSource(
                        source_kind=ResourceGrantSourceKind.SUPER_ADMIN_ROLE,
                        grant_id=assignment.assignment_id,
                        subject_type="ROLE",
                        subject_id=assignment.role_id,
                    )
                    for kb_id in sorted(active_kbs):
                        source_map[(ResourceType.KNOWLEDGE_BASE, kb_id)].append(lineage)
                    for source_id in self._database_source_ids:
                        source_map[(ResourceType.DATABASE_SOURCE, source_id)].append(lineage)
                    for rule_id in self._data_query_rule_ids:
                        source_map[(ResourceType.DATA_QUERY_RULE, rule_id)].append(lineage)
            revalidate_at = _next_authorization_boundary(
                now,
                *(membership.valid_from for membership in all_memberships),
                *(membership.valid_until for membership in all_memberships),
                *(grant.valid_from for grant in boundary_grants),
                *(grant.valid_until for grant in boundary_grants),
                *(assignment.valid_from for assignment in role_assignments),
                *(assignment.valid_until for assignment in role_assignments),
            )
        resources = tuple(
            AuthorizedResource(
                resource_type=resource_type,
                resource_id=resource_id,
                actions=(GrantCapability.QUERY,),
                sources=tuple(
                    sorted(
                        sources,
                        key=lambda source: (
                            source.source_kind.value,
                            source.subject_id,
                            source.membership_id or "",
                            source.grant_id,
                        ),
                    )
                ),
            )
            for (resource_type, resource_id), sources in sorted(source_map.items())
        )
        return ResourceAuthorizationResult(
            actor_id,
            revision,
            resources,
            now,
            authorization_revalidate_at=revalidate_at,
        )

    def compare_v1_and_v2(
        self,
        *,
        actor_id: str,
        evaluated_at: datetime | None = None,
    ) -> ResourceAuthorizationComparison:
        candidate = self.resolve(actor_id=actor_id, evaluated_at=evaluated_at)
        v1_ids = self._v1_knowledge_base_ids(actor_id)
        v2_sources = {
            resource.resource_id: resource.sources
            for resource in candidate.authorized_resources
            if resource.resource_type is ResourceType.KNOWLEDGE_BASE
        }
        differences: list[ResourceAuthorizationDifference] = []
        for kb_id in sorted(set(v1_ids) | set(v2_sources)):
            if kb_id in v1_ids and kb_id in v2_sources:
                differences.append(
                    ResourceAuthorizationDifference(
                        kb_id,
                        ResourceAuthorizationDifferenceKind.SAME,
                        v2_sources[kb_id],
                        "V1_PRIMARY_DEPARTMENT_OR_ORGANIZATION_AND_V2_GRANT",
                    )
                )
            elif kb_id in v2_sources:
                source_kinds = {source.source_kind for source in v2_sources[kb_id]}
                reason = (
                    "DIRECT_USER_GRANT"
                    if ResourceGrantSourceKind.DIRECT_USER_GRANT in source_kinds
                    else (
                        "CANONICAL_ORGANIZATION_GRANT"
                        if ResourceGrantSourceKind.ORGANIZATION_GRANT in source_kinds
                        else "SECONDARY_OR_V2_EFFECTIVE_DEPARTMENT_GRANT"
                    )
                )
                differences.append(
                    ResourceAuthorizationDifference(
                        kb_id,
                        ResourceAuthorizationDifferenceKind.V2_ONLY,
                        v2_sources[kb_id],
                        reason,
                    )
                )
            else:
                differences.append(
                    ResourceAuthorizationDifference(
                        kb_id,
                        ResourceAuthorizationDifferenceKind.LEGACY_ONLY,
                        (),
                        "V1_PRIMARY_OR_ORGANIZATION_COMPATIBILITY",
                    )
                )
        return ResourceAuthorizationComparison(actor_id, v1_ids, candidate, tuple(differences))

    def preview_grant(
        self,
        *,
        subject_type: str,
        subject_id: str,
        knowledge_base_id: str,
        valid_from: datetime | None,
        valid_until: datetime | None,
        evaluated_at: datetime | None = None,
    ) -> ResourceAuthorizationPreview:
        """Server-side hypothetical only: it never writes a Grant or revision."""

        now = _utc(evaluated_at)
        start = _utc(valid_from) if valid_from is not None else None
        end = _utc(valid_until) if valid_until is not None else None
        if start is not None and end is not None and end <= start:
            raise ValueError("invalid_grant_validity_window")
        if subject_type not in {"DEPARTMENT", "USER"}:
            raise ValueError("resource_grant_preview_subject_invalid")
        if subject_type == "USER" and end is None:
            raise ValueError("user_grant_valid_until_required")
        active_window = (start is None or start <= now) and (end is None or end > now)
        with self._sessions() as session:
            kb = session.get(KnowledgeBaseRow, knowledge_base_id)
            if kb is None or kb.status != "active":
                raise ValueError("knowledge_base_not_found")
            if session.get(UserRow, subject_id) is None and subject_type == "USER":
                raise ValueError("resource_grant_preview_subject_invalid")
            if session.get(DepartmentRow, subject_id) is None and subject_type == "DEPARTMENT":
                raise ValueError("resource_grant_preview_subject_invalid")
            state = session.get(AuthorizationStateRow, 1)
            revision = int(state.revision) if state is not None else 0
            if subject_type == "USER":
                current = self.resolve(actor_id=subject_id, evaluated_at=now)
                user = session.get(UserRow, subject_id)
                return ResourceAuthorizationPreview(
                    subject_type=subject_type,
                    subject_id=subject_id,
                    knowledge_base_id=knowledge_base_id,
                    current_v2_authorized=knowledge_base_id in current.knowledge_base_ids(),
                    proposed_v2_authorized=(
                        active_window
                        and user is not None
                        and user.status == "ACTIVE"
                        and user.is_active is True
                    ),
                    affected_users={"total": 1, "primary": 0, "secondary": 0},
                    authorization_revision=revision,
                    evaluated_at=now,
                )
            rows = session.scalars(
                select(UserDepartmentMembershipRow)
                .join(UserRow, UserRow.user_id == UserDepartmentMembershipRow.user_id)
                .join(
                    DepartmentRow,
                    DepartmentRow.department_id == UserDepartmentMembershipRow.department_id,
                )
                .where(
                    UserDepartmentMembershipRow.department_id == subject_id,
                    UserDepartmentMembershipRow.status == "ACTIVE",
                    UserDepartmentMembershipRow.access_enabled.is_(True),
                    UserRow.status == "ACTIVE",
                    UserRow.is_active.is_(True),
                    DepartmentRow.status == "ACTIVE",
                    or_(
                        UserDepartmentMembershipRow.valid_from.is_(None),
                        UserDepartmentMembershipRow.valid_from <= now,
                    ),
                    or_(
                        UserDepartmentMembershipRow.valid_until.is_(None),
                        UserDepartmentMembershipRow.valid_until > now,
                    ),
                )
                .order_by(UserDepartmentMembershipRow.membership_id)
            ).all()
            primary = sum(row.membership_type == "PRIMARY" for row in rows)
            secondary = sum(row.membership_type == "SECONDARY" for row in rows)
            return ResourceAuthorizationPreview(
                subject_type=subject_type,
                subject_id=subject_id,
                knowledge_base_id=knowledge_base_id,
                current_v2_authorized=None,
                proposed_v2_authorized=active_window and bool(rows),
                affected_users={"total": len(rows), "primary": primary, "secondary": secondary},
                authorization_revision=revision,
                evaluated_at=now,
            )

    def _v1_knowledge_base_ids(self, actor_id: str) -> tuple[str, ...]:
        """Frozen P0 V1 projection for diagnostics; do not use for runtime scope."""

        with self._sessions() as session:
            user = session.get(UserRow, actor_id)
            if user is None or user.status != "ACTIVE" or user.is_active is not True:
                return ()
            primary_rows = session.execute(
                select(UserDepartmentMembershipRow, DepartmentRow)
                .join(
                    DepartmentRow,
                    DepartmentRow.department_id == UserDepartmentMembershipRow.department_id,
                )
                .where(
                    UserDepartmentMembershipRow.user_id == actor_id,
                    UserDepartmentMembershipRow.is_primary.is_(True),
                    UserDepartmentMembershipRow.status == "ACTIVE",
                    DepartmentRow.status == "ACTIVE",
                )
                .order_by(UserDepartmentMembershipRow.membership_id)
            ).all()
            if len(primary_rows) > 1:
                return ()
            predicates = [
                (KnowledgeBaseAccessGrantRow.subject_type == "ORGANIZATION")
                & (KnowledgeBaseAccessGrantRow.subject_id == self._canonical_organization_id)
            ]
            if primary_rows:
                predicates.append(
                    (KnowledgeBaseAccessGrantRow.subject_type == "DEPARTMENT")
                    & (KnowledgeBaseAccessGrantRow.subject_id == primary_rows[0][1].department_id)
                )
            rows = session.scalars(
                select(KnowledgeBaseAccessGrantRow.knowledge_base_id).where(
                    KnowledgeBaseAccessGrantRow.status == "ACTIVE",
                    KnowledgeBaseAccessGrantRow.resource_type == ResourceType.KNOWLEDGE_BASE.value,
                    KnowledgeBaseAccessGrantRow.capability == GrantCapability.QUERY.value,
                    _or_all(predicates),
                )
            ).all()
            return tuple(sorted(set(rows)))


def _or_all(predicates):
    expression = predicates[0]
    for predicate in predicates[1:]:
        expression = expression | predicate
    return expression


def _next_authorization_boundary(now: datetime, *values: datetime | None) -> datetime | None:
    """Earliest future grant/membership transition; revision cannot observe it."""

    candidates = [_utc(value) for value in values if value is not None and _utc(value) > now]
    return min(candidates) if candidates else None


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    return current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
