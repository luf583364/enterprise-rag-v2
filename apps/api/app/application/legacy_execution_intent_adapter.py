"""Temporary QR-11 adapter from governed Goals to existing execution paths.

The mapping is explicit and allowlisted.  It is the only place where legacy
``doc/db/hybrid/chat/business`` labels are derived from a RoutePlan; those
labels never flow back into the semantic contract.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class LegacyExecutionIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    route: Literal["doc", "db", "hybrid", "chat", "business"]
    route_plan_id: str
    route_plan_revision: int
    route_plan_hash: str
    grant_id: str
    grant_hash: str
    reason_codes: tuple[str, ...]


class LegacyExecutionIntentDenied(PermissionError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class LegacyExecutionIntentAdapter:
    def __init__(
        self,
        validator: RoutePlanValidator,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._validator = validator
        self._clock = clock

    def adapt(
        self,
        *,
        plan: RoutePlan,
        grant: AuthorizedScopeGrant | None,
    ) -> LegacyExecutionIntent:
        validated = self._validator.validate(plan)
        if validated.disposition != "proceed":
            raise LegacyExecutionIntentDenied("ROUTE_PLAN_NOT_EXECUTABLE")
        if grant is None:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_MISSING")
        ref = validated.scope.authorized_scope_grant_ref
        if ref is None:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_REF_MISSING")
        if (
            ref.grant_id != grant.grant_id
            or ref.grant_hash != grant.grant_hash
            or ref.grant_version != grant.grant_version
            or ref.expires_at != grant.expires_at
        ):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_MISMATCH")
        if self._clock() >= grant.expires_at:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_EXPIRED")
        if (
            grant.request_id != validated.request_ref.request_id
            or grant.trace_id != validated.request_ref.trace_id
        ):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_REQUEST_MISMATCH")
        requested = {goal.goal_type for goal in validated.goals}
        if not requested.issubset(set(grant.authorized_goal_types)):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_GOAL_MISMATCH")

        route = _route_for_goals(requested)
        return LegacyExecutionIntent(
            route=route,
            route_plan_id=validated.route_plan_id,
            route_plan_revision=validated.revision,
            route_plan_hash=canonical_sha256(validated),
            grant_id=grant.grant_id,
            grant_hash=grant.grant_hash,
            reason_codes=("ROUTE_PLAN_EXECUTION_ADAPTED", f"LEGACY_ROUTE_{route.upper()}"),
        )


def _route_for_goals(goal_types: set[str]) -> str:
    known = {
        "knowledge.question_answer",
        "business.order.lookup",
        "business.descriptive_analysis",
        "business.comparison",
        "conversation.social_reply",
        "conversation.history_recall",
        "delivery.report_request",
    }
    if not goal_types or not goal_types.issubset(known):
        raise LegacyExecutionIntentDenied("GOAL_MAPPING_NOT_AVAILABLE")

    conversation = {
        "conversation.social_reply",
        "conversation.history_recall",
    }
    business_analysis = {
        "business.descriptive_analysis",
        "business.comparison",
        "delivery.report_request",
    }
    if goal_types.issubset(conversation):
        return "chat"
    if goal_types == {"knowledge.question_answer"}:
        return "doc"
    if goal_types == {"business.order.lookup"}:
        return "db"
    if goal_types == {"knowledge.question_answer", "business.order.lookup"}:
        return "hybrid"
    if goal_types.issubset(business_analysis):
        return "business"
    # The existing execution chain cannot losslessly satisfy other composite
    # Goal sets.  Refuse instead of silently dropping a Goal.
    raise LegacyExecutionIntentDenied("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE")
