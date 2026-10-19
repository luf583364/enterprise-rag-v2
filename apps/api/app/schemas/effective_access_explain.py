"""HTTP projections for administrator-only Effective Access Explain."""

from __future__ import annotations

from datetime import datetime
from dataclasses import asdict

from pydantic import BaseModel, ConfigDict, Field

from app.domain.authorization.effective_access_explain import EffectiveAccessExplanation


class EffectiveAccessExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=64)
    resource_type: str = Field(pattern="^(KNOWLEDGE_BASE|DATABASE_SOURCE|DATA_QUERY_RULE)$")
    resource_id: str = Field(min_length=1, max_length=128)
    action: str = Field(pattern="^QUERY$")


class ExplainedRoleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_id: str
    role_key: str
    name: str


class ExplainedMembershipResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    membership_id: str
    department_id: str
    department_code: str | None
    department_name: str | None
    department_status: str | None
    membership_type: str
    membership_status: str
    access_enabled: bool
    valid_from: datetime | None
    valid_until: datetime | None
    participates_in_v2: bool
    reason_codes: tuple[str, ...]


class ExplainedGrantSourceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_kind: str
    grant_id: str
    subject_type: str
    subject_id: str
    membership_id: str | None
    membership_type: str | None
    status: str | None
    valid_from: datetime | None
    valid_until: datetime | None
    grant_reason: str | None


class ExplainedDataQueryRuleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    rule_id: str
    source_id: str
    source_authorized: bool
    rule_authorized: bool
    enabled: bool
    ready: bool
    source_ready: bool
    source_sources: tuple[ExplainedGrantSourceResponse, ...]


class EffectiveAccessExplainResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: str
    resource_type: str
    resource_id: str
    action: str
    decision: str
    runtime_mode: str
    authorization_revision: int
    account_status: str
    functional_capability: str
    functional_capability_allowed: bool
    roles: tuple[ExplainedRoleResponse, ...]
    memberships: tuple[ExplainedMembershipResponse, ...]
    v1_allowed: bool
    v2_allowed: bool
    effective_decision_source: str
    resource_available: bool
    availability_reason: str | None
    resource_sources: tuple[ExplainedGrantSourceResponse, ...]
    reason_codes: tuple[str, ...]
    evaluated_at: datetime
    data_query_rule: ExplainedDataQueryRuleResponse | None = None

    @classmethod
    def from_domain(cls, value: EffectiveAccessExplanation) -> "EffectiveAccessExplainResponse":
        return cls(
            actor_id=value.actor_id,
            resource_type=value.resource_type,
            resource_id=value.resource_id,
            action=value.action,
            decision=value.decision,
            runtime_mode=value.runtime_mode,
            authorization_revision=value.authorization_revision,
            account_status=value.account_status,
            functional_capability=value.functional_capability,
            functional_capability_allowed=value.functional_capability_allowed,
            roles=tuple(
                ExplainedRoleResponse(role_id=item.role_id, role_key=item.role_key, name=item.name)
                for item in value.roles
            ),
            memberships=tuple(
                ExplainedMembershipResponse(
                    membership_id=item.membership_id,
                    department_id=item.department_id,
                    department_code=item.department_code,
                    department_name=item.department_name,
                    department_status=item.department_status,
                    membership_type=item.membership_type,
                    membership_status=item.membership_status,
                    access_enabled=item.access_enabled,
                    valid_from=item.valid_from,
                    valid_until=item.valid_until,
                    participates_in_v2=item.participates_in_v2,
                    reason_codes=item.reason_codes,
                )
                for item in value.memberships
            ),
            v1_allowed=value.v1_allowed,
            v2_allowed=value.v2_allowed,
            effective_decision_source=value.effective_decision_source,
            resource_available=value.resource_available,
            availability_reason=value.availability_reason,
            resource_sources=tuple(
                ExplainedGrantSourceResponse(
                    source_kind=item.source_kind,
                    grant_id=item.grant_id,
                    subject_type=item.subject_type,
                    subject_id=item.subject_id,
                    membership_id=item.membership_id,
                    membership_type=item.membership_type,
                    status=item.status,
                    valid_from=item.valid_from,
                    valid_until=item.valid_until,
                    grant_reason=item.grant_reason,
                )
                for item in value.resource_sources
            ),
            reason_codes=value.reason_codes,
            evaluated_at=value.evaluated_at,
            data_query_rule=ExplainedDataQueryRuleResponse.model_validate(
                asdict(value.data_query_rule)
            )
            if value.data_query_rule
            else None,
        )
