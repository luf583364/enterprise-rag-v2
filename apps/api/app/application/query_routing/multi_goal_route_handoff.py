"""Server-only Routing proof handed to Execution, never a client permission."""

from dataclasses import dataclass
from typing import Literal

from app.application.access.authorized_scope_service import (
    GoalDocumentAuthorizationDecisionV1,
    GoalDocumentAuthorizationDecisionV2,
    GoalDocumentSubjectFinalAuthorizationV1,
)
from app.application.query_routing.route_clarification_service import (
    MultiGoalClarificationTransition,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.resolver import ResolvedGoalsV1
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.pending_state import (
    PendingRouteStateV2,
    PendingRouteStateV4,
    PendingRouteStateV5,
)
from app.domain.query_routing.query_envelope import QueryEnvelope, QueryEnvelopeV2, QueryEnvelopeV3
from app.domain.query_routing.route_plan import RoutePlanV3, RoutePlanV6
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


@dataclass(frozen=True, slots=True)
class MultiGoalRouteHandoffV1:
    route: RoutePlanV3 | RoutePlanV4 | RoutePlanV6
    grant: AuthorizedScopeGrantV3
    envelope: QueryEnvelopeV3 | QueryEnvelopeV2 | QueryEnvelope
    packet: ContextPacket
    resolved: ResolvedGoalsV1
    goal_ids: dict[str, str]
    pending_state: PendingRouteStateV2 | None = None
    previous_pending_state: PendingRouteStateV2 | PendingRouteStateV4 | None = None
    transition: MultiGoalClarificationTransition | None = None
    document_decision: (
        GoalDocumentAuthorizationDecisionV1 | GoalDocumentAuthorizationDecisionV2 | None
    ) = None
    original_context: OriginalGoalRoutingContextV1 | None = None
    checkpoint_ref: str | None = None
    schema_version: Literal["multi-goal-route-handoff.v1"] = "multi-goal-route-handoff.v1"

    def __post_init__(self):
        if type(self.route) is RoutePlanV4 and (
            self.original_context is None
            or type(self.previous_pending_state) is not PendingRouteStateV4
            or type(self.document_decision) is not GoalDocumentAuthorizationDecisionV1
            or self.pending_state is not None
        ):
            raise ValueError("v4 handoff requires original semantics and final document proof")
        if self.grant.request_id != self.envelope.request_context.request_id:
            raise ValueError("handoff requires a current-request Grant")


@dataclass(frozen=True, slots=True, kw_only=True)
class MultiGoalRouteHandoffV2(MultiGoalRouteHandoffV1):
    """V5-only final subject authorization; never a client permission."""

    route: RoutePlanV5
    previous_pending_state: PendingRouteStateV5
    document_decision: GoalDocumentAuthorizationDecisionV2
    original_context: OriginalGoalRoutingContextV1
    final_authorization: GoalDocumentSubjectFinalAuthorizationV1
    schema_version: Literal["multi-goal-route-handoff.v2"] = "multi-goal-route-handoff.v2"

    def __post_init__(self):
        super(MultiGoalRouteHandoffV2, self).__post_init__()
        if (
            type(self.route) is not RoutePlanV5
            or type(self.previous_pending_state) is not PendingRouteStateV5
            or self.document_decision != self.final_authorization.decision
            or self.grant != self.document_decision.grant
            or self.pending_state is not None
        ):
            raise ValueError("v5 handoff requires final per-subject authorization")
