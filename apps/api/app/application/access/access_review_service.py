"""Batch 6 read-only Access Review and cutover readiness service."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.authorization.access_review import (
    AccessReviewCategory,
    AccessReviewFinding,
    AccessReviewReport,
    AccessReviewSeverity,
    CutoverReadiness,
)
from app.domain.authorization.capabilities import (
    ALL_RESOURCE_QUERY_CAPABILITY,
    CAPABILITY_BY_KEY,
    SUPER_ADMIN_ROLE_KEY,
    CapabilityRiskLevel,
)
from app.infrastructure.persistence.sqlite_access_review_reader import (
    AccessReviewSnapshot,
    SqliteAccessReviewReader,
)

_EXPIRING_WINDOW = timedelta(days=30)


class AccessReviewForbidden(PermissionError):
    pass


class AccessReviewService:
    """Produces stable findings from an immutable, batched snapshot.

    This is an operations diagnostic: it does not call a runtime scope
    provider, generate a ScopeGrant, or mutate authorization state.
    """

    def __init__(
        self,
        reader: SqliteAccessReviewReader,
        *,
        canonical_organization_id: str,
        runtime_mode: str = "legacy",
        enterprise_resource_authorization_enabled: bool = False,
    ) -> None:
        self._reader = reader
        self._canonical_organization_id = canonical_organization_id
        self._runtime_mode = runtime_mode
        self._enterprise_enabled = enterprise_resource_authorization_enabled

    def review(
        self, *, actor: AuthorizationContext, evaluated_at: datetime | None = None
    ) -> AccessReviewReport:
        self._require(actor)
        snapshot = self._reader.load(evaluated_at=evaluated_at)
        findings = self._findings(snapshot)
        return AccessReviewReport(
            evaluated_at=snapshot.evaluated_at,
            evaluated_revision=snapshot.authorization_revision,
            findings=tuple(findings),
        )

    def cutover_readiness(
        self, *, actor: AuthorizationContext, evaluated_at: datetime | None = None
    ) -> CutoverReadiness:
        report = self.review(actor=actor, evaluated_at=evaluated_at)
        blocking_codes = tuple(
            sorted(
                {
                    finding.code
                    for finding in report.findings
                    if finding.severity is AccessReviewSeverity.BLOCKER
                    or finding.code
                    in {
                        "ACTIVE_USER_WITHOUT_V2_RESOURCE",
                        "LEGACY_ONLY_RESOURCE_ACCESS",
                    }
                }
            )
        )
        return CutoverReadiness(
            status="READY" if not blocking_codes else "NOT_READY",
            runtime_mode=self._runtime_mode,
            evaluated_at=report.evaluated_at,
            evaluated_revision=report.evaluated_revision,
            blocker_codes=blocking_codes,
            high_impact_count=sum(
                finding.severity is AccessReviewSeverity.HIGH for finding in report.findings
            ),
            # Review does not invent a second comparator. Comparator-specific
            # unexpected deltas remain available through its existing API.
            unexpected_count=0,
        )

    def _findings(self, snapshot: AccessReviewSnapshot) -> list[AccessReviewFinding]:
        now = snapshot.evaluated_at
        users = {row.user_id: row for row in snapshot.users}
        departments = {row.department_id: row for row in snapshot.departments}
        kbs = {row.kb_id: row for row in snapshot.knowledge_bases}
        memberships_by_user: dict[str, list[object]] = defaultdict(list)
        memberships_by_department: dict[str, list[object]] = defaultdict(list)
        for membership in snapshot.memberships:
            memberships_by_user[membership.user_id].append(membership)
            memberships_by_department[membership.department_id].append(membership)
        grants_by_subject: dict[tuple[str, str], list[object]] = defaultdict(list)
        for grant in snapshot.grants:
            grants_by_subject[(grant.subject_type, grant.subject_id)].append(grant)

        active_users = tuple(
            row for row in snapshot.users if row.status == "ACTIVE" and row.is_active is True
        )
        effective_memberships_by_user: dict[str, tuple[object, ...]] = {}
        for user in active_users:
            effective_memberships_by_user[user.user_id] = tuple(
                membership
                for membership in memberships_by_user.get(user.user_id, ())
                if _effective_membership(membership, departments.get(membership.department_id), now)
            )

        active_query_grants = tuple(
            grant for grant in snapshot.grants if _active_query_grant(grant, now)
        )
        organization_grants = tuple(
            grant
            for grant in active_query_grants
            if grant.subject_type == "ORGANIZATION"
            and grant.subject_id == self._canonical_organization_id
        )
        grants_by_kb: dict[str, list[object]] = defaultdict(list)
        for grant in active_query_grants:
            grants_by_kb[grant.knowledge_base_id].append(grant)

        effective_v2_resources: dict[str, set[str]] = defaultdict(set)
        super_users: set[str] = set()
        if self._enterprise_enabled:
            super_role_ids = {
                role.role_id
                for role in snapshot.roles
                if role.role_key == SUPER_ADMIN_ROLE_KEY
                and role.role_type == "BUILTIN"
                and role.protected is True
                and role.status == "ACTIVE"
                and any(
                    binding.role_id == role.role_id
                    and binding.capability_key == ALL_RESOURCE_QUERY_CAPABILITY
                    for binding in snapshot.role_capabilities
                )
            }
            super_users = {
                assignment.user_id
                for assignment in snapshot.role_assignments
                if assignment.role_id in super_role_ids
                and _window_active(assignment.valid_from, assignment.valid_until, now)
            }
        for user in active_users:
            if user.user_id in super_users:
                effective_v2_resources[user.user_id].update(kbs)
            for grant in organization_grants:
                effective_v2_resources[user.user_id].add(grant.knowledge_base_id)
            for grant in grants_by_subject.get(("USER", user.user_id), ()):
                if _active_query_grant(grant, now):
                    effective_v2_resources[user.user_id].add(grant.knowledge_base_id)
            for membership in effective_memberships_by_user[user.user_id]:
                for grant in grants_by_subject.get(("DEPARTMENT", membership.department_id), ()):
                    if _active_query_grant(grant, now):
                        effective_v2_resources[user.user_id].add(grant.knowledge_base_id)

        findings: list[AccessReviewFinding] = []
        for user in active_users:
            effective_memberships = effective_memberships_by_user[user.user_id]
            if not effective_memberships and user.user_id not in super_users:
                findings.append(
                    _finding(
                        "ACTIVE_USER_WITHOUT_DEPARTMENT",
                        AccessReviewSeverity.WARNING,
                        AccessReviewCategory.DATA_GOVERNANCE,
                        user.user_id,
                        None,
                        "Active user has no currently effective Department membership.",
                        (),
                        "Review canonical Department membership and validity.",
                    )
                )
            v2_resources = effective_v2_resources[user.user_id]
            if not v2_resources:
                findings.append(
                    _finding(
                        "ACTIVE_USER_WITHOUT_V2_RESOURCE",
                        AccessReviewSeverity.WARNING,
                        AccessReviewCategory.DATA_GOVERNANCE,
                        user.user_id,
                        None,
                        "Active user has no effective V2 Knowledge Base QUERY resource.",
                        ("v1:unknown_or_empty",),
                        "Review formal Organization, Department, and User grants.",
                    )
                )

        for user in snapshot.users:
            if user.status != "ARCHIVED":
                continue
            related = (
                bool(memberships_by_user.get(user.user_id))
                or any(
                    assignment.user_id == user.user_id for assignment in snapshot.role_assignments
                )
                or bool(grants_by_subject.get(("USER", user.user_id)))
            )
            if related:
                findings.append(
                    _finding(
                        "ARCHIVED_USER_WITH_ACTIVE_RELATIONSHIPS",
                        AccessReviewSeverity.INFO,
                        AccessReviewCategory.DATA_GOVERNANCE,
                        user.user_id,
                        None,
                        "Archived user retains authorization relationship history; archived accounts are not effective.",
                        (),
                        "Retain history unless approved retention cleanup requires action.",
                    )
                )

        for grant in snapshot.grants:
            if grant.subject_type == "USER" and _active_query_grant(grant, now):
                findings.append(
                    _finding(
                        "DIRECT_USER_GRANT",
                        AccessReviewSeverity.INFO,
                        AccessReviewCategory.DATA_GOVERNANCE,
                        grant.subject_id,
                        _grant_resource_id(grant),
                        "Effective direct user Grant is an exceptional authorization source.",
                        (f"grant:{grant.grant_id}",),
                        "Review continued business need and expiry.",
                    )
                )
            if grant.valid_until is not None and _utc(grant.valid_until) <= now:
                findings.append(_expired_grant_finding(grant))
            elif (
                grant.subject_type == "USER"
                and grant.valid_until is not None
                and _utc(grant.valid_until) <= now + _EXPIRING_WINDOW
            ):
                findings.append(
                    _finding(
                        "DIRECT_USER_GRANT_EXPIRING",
                        AccessReviewSeverity.WARNING,
                        AccessReviewCategory.EXPIRY,
                        grant.subject_id,
                        _grant_resource_id(grant),
                        "Direct user Grant expires within the review window.",
                        (f"grant:{grant.grant_id}",),
                        "Confirm extension, replacement, or expiration handling.",
                    )
                )

        for membership in snapshot.memberships:
            department = departments.get(membership.department_id)
            user = users.get(membership.user_id)
            current = _membership_current(membership, now)
            if (
                user is not None
                and user.status == "ACTIVE"
                and user.is_active is True
                and department is not None
                and department.status == "ACTIVE"
                and current
                and membership.access_enabled is not True
            ):
                findings.append(
                    _finding(
                        "MEMBERSHIP_ACCESS_DISABLED",
                        AccessReviewSeverity.HIGH
                        if membership.membership_type == "PRIMARY"
                        else AccessReviewSeverity.WARNING,
                        AccessReviewCategory.DATA_GOVERNANCE,
                        membership.user_id,
                        membership.department_id,
                        "Current active membership is excluded from V2 Grant eligibility.",
                        (f"membership:{membership.membership_id}",),
                        "Review whether access_enabled=false is intentional.",
                    )
                )
            if (
                current
                and membership.valid_until is not None
                and _utc(membership.valid_until) <= now + _EXPIRING_WINDOW
            ):
                findings.append(
                    _finding(
                        "MEMBERSHIP_EXPIRING",
                        AccessReviewSeverity.WARNING,
                        AccessReviewCategory.EXPIRY,
                        membership.user_id,
                        membership.department_id,
                        "Membership expires within the review window.",
                        (f"membership:{membership.membership_id}",),
                        "Confirm extension, reassignment, or expiry handling.",
                    )
                )

        self._append_rbac_findings(findings, snapshot, active_users, now)
        self._append_resource_findings(
            findings,
            snapshot,
            active_query_grants,
            effective_v2_resources,
            memberships_by_department,
            departments,
            kbs,
            now,
        )
        return _dedupe_findings(
            findings,
        )

    def _append_rbac_findings(self, findings, snapshot, active_users, now) -> None:
        roles = {role.role_id: role for role in snapshot.roles}
        assigned_role_ids: set[str] = set()
        effective_roles_by_user: dict[str, set[str]] = defaultdict(set)
        for assignment in snapshot.role_assignments:
            assigned_role_ids.add(assignment.role_id)
            role = roles.get(assignment.role_id)
            if role is not None and _effective_assignment(assignment, role, now):
                effective_roles_by_user[assignment.user_id].add(role.role_id)
        for user in active_users:
            if not effective_roles_by_user[user.user_id]:
                findings.append(
                    _finding(
                        "USER_WITHOUT_EFFECTIVE_ROLE",
                        AccessReviewSeverity.WARNING,
                        AccessReviewCategory.SECURITY,
                        user.user_id,
                        None,
                        "Active user has no effective formal Role assignment.",
                        (),
                        "Review role lifecycle and the required builtin base role.",
                    )
                )
        for role in snapshot.roles:
            if role.role_type == "CUSTOM" and role.role_id not in assigned_role_ids:
                findings.append(
                    _finding(
                        "CUSTOM_ROLE_UNUSED",
                        AccessReviewSeverity.INFO,
                        AccessReviewCategory.OPERATIONAL,
                        role.role_id,
                        None,
                        "Custom Role has no assignment history.",
                        (),
                        "Review whether the unused Role should remain.",
                    )
                )
            if role.status == "DISABLED" and role.role_id in assigned_role_ids:
                findings.append(
                    _finding(
                        "DISABLED_ROLE_WITH_ASSIGNMENTS",
                        AccessReviewSeverity.INFO,
                        AccessReviewCategory.OPERATIONAL,
                        role.role_id,
                        None,
                        "Disabled Role retains assignment history and is not effective.",
                        (),
                        "Retain history or review cleanup under its own approved process.",
                    )
                )
        for binding in snapshot.role_capabilities:
            if binding.capability_key not in CAPABILITY_BY_KEY:
                findings.append(
                    _finding(
                        "UNKNOWN_CAPABILITY_BINDING",
                        AccessReviewSeverity.HIGH,
                        AccessReviewCategory.SECURITY,
                        binding.role_id,
                        None,
                        "Role Capability binding is absent from the code-authoritative catalog.",
                        (f"capability:{binding.capability_key}",),
                        "Remove or formally register the binding through an approved RBAC change.",
                    )
                )
        platform_users = set()
        for user_id, role_ids in effective_roles_by_user.items():
            for binding in snapshot.role_capabilities:
                if (
                    binding.role_id in role_ids
                    and binding.capability_key == "system.platform.manage"
                ):
                    platform_users.add(user_id)
        for user_id in sorted(platform_users):
            findings.append(
                _finding(
                    "PLATFORM_MANAGER",
                    AccessReviewSeverity.INFO,
                    AccessReviewCategory.SECURITY,
                    user_id,
                    None,
                    "Active user has system.platform.manage; this does not grant Knowledge Base access.",
                    (),
                    "Review platform administration coverage separately from resource Grants.",
                )
            )
        high_risk_by_user: dict[str, set[str]] = defaultdict(set)
        for user_id, role_ids in effective_roles_by_user.items():
            for binding in snapshot.role_capabilities:
                definition = CAPABILITY_BY_KEY.get(binding.capability_key)
                if (
                    binding.role_id in role_ids
                    and definition is not None
                    and definition.risk_level
                    in {CapabilityRiskLevel.HIGH, CapabilityRiskLevel.CRITICAL}
                ):
                    high_risk_by_user[user_id].add(binding.capability_key)
        for user_id, capability_keys in sorted(high_risk_by_user.items()):
            findings.append(
                _finding(
                    "HIGH_RISK_CAPABILITY_HOLDER",
                    AccessReviewSeverity.INFO,
                    AccessReviewCategory.SECURITY,
                    user_id,
                    None,
                    "Active user holds one or more high-risk Capabilities.",
                    tuple(f"capability:{key}" for key in sorted(capability_keys)),
                    "Review privileged access through the formal RBAC management workflow.",
                )
            )
        if len(platform_users) == 1:
            findings.append(
                _finding(
                    "SINGLE_PLATFORM_MANAGER",
                    AccessReviewSeverity.WARNING,
                    AccessReviewCategory.OPERATIONAL,
                    next(iter(platform_users)),
                    None,
                    "Only one active platform manager is currently effective.",
                    (),
                    "Review operational continuity; one permanent anchor is permitted.",
                )
            )

    def _append_resource_findings(
        self,
        findings,
        snapshot,
        active_grants,
        effective_resources,
        memberships_by_department,
        departments,
        kbs,
        now,
    ) -> None:
        active_users_by_resource: dict[str, set[str]] = defaultdict(set)
        for user_id, resource_ids in effective_resources.items():
            for resource_id in resource_ids:
                active_users_by_resource[resource_id].add(user_id)
        for grant in active_grants:
            if grant.subject_type == "DEPARTMENT":
                eligible = [
                    membership
                    for membership in memberships_by_department.get(grant.subject_id, ())
                    if _effective_membership(
                        membership, departments.get(membership.department_id), now
                    )
                ]
                if not eligible:
                    findings.append(
                        _finding(
                            "GRANT_WITH_NO_EFFECTIVE_SUBJECTS",
                            AccessReviewSeverity.WARNING,
                            AccessReviewCategory.DATA_GOVERNANCE,
                            grant.subject_id,
                            grant.knowledge_base_id,
                            "Department Grant has no effective access-enabled subject.",
                            (f"grant:{grant.grant_id}",),
                            "Review Department membership eligibility or the Grant's continued need.",
                        )
                    )
            if not active_users_by_resource.get(grant.knowledge_base_id):
                findings.append(
                    _finding(
                        "RESOURCE_WITH_NO_EFFECTIVE_USERS",
                        AccessReviewSeverity.INFO,
                        AccessReviewCategory.OPERATIONAL,
                        None,
                        grant.knowledge_base_id,
                        "Granted Knowledge Base has no active effective V2 consumer.",
                        (f"grant:{grant.grant_id}",),
                        "Review whether the resource Grant is still required.",
                    )
                )
        for resource_id, user_ids in active_users_by_resource.items():
            kb = kbs.get(resource_id)
            if (
                kb is None
                or kb.status != "active"
                or kb.emergency_disabled
                or not kb.active_release_id
            ):
                findings.append(
                    _finding(
                        "AUTHORIZED_RESOURCE_UNAVAILABLE",
                        AccessReviewSeverity.WARNING,
                        AccessReviewCategory.OPERATIONAL,
                        ",".join(sorted(user_ids)),
                        resource_id,
                        "V2-authorized Knowledge Base is not currently available for runtime use.",
                        (),
                        "Restore a valid active release or review the Grant.",
                    )
                )

    @staticmethod
    def _require(actor: AuthorizationContext) -> None:
        if actor.credential_kind != "auth_session" or not actor.has_capability(
            "authorization.grant.read"
        ):
            raise AccessReviewForbidden("session authorization.grant.read Capability required")


def _finding(
    code, severity, category, subject_id, resource_id, summary, evidence, recommended_action
):
    return AccessReviewFinding(
        code,
        severity,
        category,
        subject_id,
        resource_id,
        summary,
        tuple(evidence),
        recommended_action,
    )


def _active_query_grant(grant, now: datetime) -> bool:
    return bool(
        grant.resource_type == "KNOWLEDGE_BASE"
        and grant.capability == "QUERY"
        and grant.status == "ACTIVE"
        and _window_active(grant.valid_from, grant.valid_until, now)
    )


def _membership_current(membership, now: datetime) -> bool:
    return bool(
        membership.status == "ACTIVE"
        and _window_active(membership.valid_from, membership.valid_until, now)
    )


def _effective_membership(membership, department, now: datetime) -> bool:
    return bool(
        _membership_current(membership, now)
        and membership.access_enabled is True
        and department is not None
        and department.status == "ACTIVE"
    )


def _effective_assignment(assignment, role, now: datetime) -> bool:
    return bool(
        role.status == "ACTIVE"
        and _window_active(assignment.valid_from, assignment.valid_until, now)
    )


def _window_active(valid_from, valid_until, now: datetime) -> bool:
    return (valid_from is None or _utc(valid_from) <= now) and (
        valid_until is None or _utc(valid_until) > now
    )


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _expired_grant_finding(grant) -> AccessReviewFinding:
    return _finding(
        "EXPIRED_GRANT",
        AccessReviewSeverity.INFO,
        AccessReviewCategory.EXPIRY,
        grant.subject_id,
        _grant_resource_id(grant),
        "Expired Grant is retained as normal authorization history.",
        (f"grant:{grant.grant_id}",),
        "No automatic deletion; review only if retention policy requires action.",
    )


def _grant_resource_id(grant) -> str | None:
    return (
        grant.database_source_id
        if grant.resource_type == "DATABASE_SOURCE"
        else grant.query_rule_id
        if grant.resource_type == "DATA_QUERY_RULE"
        else grant.knowledge_base_id
    )


def _severity_rank(value: AccessReviewSeverity) -> int:
    return {
        AccessReviewSeverity.BLOCKER: 0,
        AccessReviewSeverity.HIGH: 1,
        AccessReviewSeverity.WARNING: 2,
        AccessReviewSeverity.INFO: 3,
    }[value]


def _dedupe_findings(findings: list[AccessReviewFinding]) -> list[AccessReviewFinding]:
    """Return one deterministic Finding for each code/subject/resource tuple."""

    merged: dict[tuple[str, str | None, str | None], AccessReviewFinding] = {}
    for finding in sorted(
        findings,
        key=lambda item: (
            _severity_rank(item.severity),
            item.code,
            item.subject_id or "",
            item.resource_id or "",
        ),
    ):
        key = (finding.code, finding.subject_id, finding.resource_id)
        existing = merged.get(key)
        if existing is None:
            merged[key] = finding
            continue
        merged[key] = AccessReviewFinding(
            code=existing.code,
            severity=existing.severity,
            category=existing.category,
            subject_id=existing.subject_id,
            resource_id=existing.resource_id,
            summary=existing.summary,
            evidence=tuple(sorted(set(existing.evidence) | set(finding.evidence))),
            recommended_action=existing.recommended_action,
        )
    return sorted(
        merged.values(),
        key=lambda item: (
            _severity_rank(item.severity),
            item.code,
            item.subject_id or "",
            item.resource_id or "",
        ),
    )
