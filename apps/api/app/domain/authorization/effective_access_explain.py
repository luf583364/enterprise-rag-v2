"""Read-only Effective Access Explain contracts.

These projections explain decisions already made by the formal authorization
boundaries.  They are deliberately not ScopeGrant inputs and cannot be used to
authorize a request.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


ExplainDecision = Literal["ALLOW", "DENY"]
RuntimeMode = Literal["legacy", "shadow", "enforce"]


@dataclass(frozen=True, slots=True)
class ExplainedRole:
    role_id: str
    role_key: str
    name: str


@dataclass(frozen=True, slots=True)
class ExplainedMembership:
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


@dataclass(frozen=True, slots=True)
class ExplainedGrantSource:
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


@dataclass(frozen=True, slots=True)
class ExplainedDataQueryRule:
    rule_id: str
    source_id: str
    source_authorized: bool
    rule_authorized: bool
    enabled: bool
    ready: bool
    source_ready: bool
    source_sources: tuple[ExplainedGrantSource, ...]


@dataclass(frozen=True, slots=True)
class EffectiveAccessExplanation:
    actor_id: str
    resource_type: str
    resource_id: str
    action: str
    decision: ExplainDecision
    runtime_mode: RuntimeMode
    authorization_revision: int
    account_status: str
    functional_capability: str
    functional_capability_allowed: bool
    roles: tuple[ExplainedRole, ...]
    memberships: tuple[ExplainedMembership, ...]
    v1_allowed: bool
    v2_allowed: bool
    effective_decision_source: Literal["V1", "V2"]
    resource_available: bool
    availability_reason: str | None
    resource_sources: tuple[ExplainedGrantSource, ...]
    reason_codes: tuple[str, ...]
    evaluated_at: datetime
    data_query_rule: ExplainedDataQueryRule | None = None
