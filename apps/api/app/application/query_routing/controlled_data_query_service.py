"""Memory-free Routing adapter into the shared LF five-layer runtime."""

from datetime import UTC, datetime, timedelta
from typing import Callable

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
)
from app.application.data_services.lf_analytics_request import select_lf_metric_request
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
)
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.resolver import ResolvedGoalV1, SourceBindingReference
from app.domain.analytics.time_model import TimeRange
from app.domain.context.query_plan import QueryPlan
from app.domain.identity.models import IdentityPrincipal, UserStatus
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.analytics.period_dataset import PERIOD_RULES
from app.domain.query_routing.query_envelope import PeriodDataQueryV1, RuntimeSnapshot
from app.schemas.data_platform import PeriodDataResultV1
from app.domain.query_routing.route_plan import (
    EvidenceRequirement,
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.schemas.data_platform import (
    SalesDataQueryRequestV1,
    SalesDataQueryResponseV1,
    LogisticsDataQueryRequestV1,
    LogisticsDataQueryResponseV1,
)
from app.schemas.data_query_rules import DataQueryRuleResponse


class ControlledDataQueryDenied(PermissionError):
    pass


class ControlledDataQueryConflict(ValueError):
    code = "data_query_rule_definition_conflict"


def require_query_definition(
    request: SalesDataQueryRequestV1 | LogisticsDataQueryRequestV1 | PeriodDataQueryV1,
    definition: DataQueryRuleResponse,
) -> None:
    if (
        definition.rule_id != request.rule_id
        or definition.rule_version != request.rule_version
        or definition.definition_hash != request.definition_hash
    ):
        raise ControlledDataQueryConflict("query rule definition changed; refresh the rule list")


class ControlledDataQueryService:
    """Reuse the same authorization, execution and verified display as Agent."""

    def __init__(
        self,
        *,
        primary: GovernedAnalyticsChatPrimary,
        authorization: AuthorizedScopeService,
        resource_authorization: ResourceAuthorizationRuntimeService,
        validator: RoutePlanValidator,
        rule_access: Callable[[AuthorizationContext, str], DataQueryRuleResponse],
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._primary = primary
        self._authorization = authorization
        self._resource_authorization = resource_authorization
        self._validator = validator
        self._rule_access = rule_access
        self._clock = clock or (lambda: datetime.now(UTC))

    async def query(
        self,
        request: SalesDataQueryRequestV1 | LogisticsDataQueryRequestV1 | PeriodDataQueryV1,
        *,
        principal: IdentityPrincipal,
        authorization_context: AuthorizationContext,
        runtime_snapshot: RuntimeSnapshot,
        request_id: str,
        root_span_id: str,
    ) -> SalesDataQueryResponseV1 | LogisticsDataQueryResponseV1 | PeriodDataResultV1:
        period_query = isinstance(request, PeriodDataQueryV1)
        request_type = (
            PeriodDataQueryV1
            if period_query
            else (
                LogisticsDataQueryRequestV1
                if isinstance(request, LogisticsDataQueryRequestV1)
                else SalesDataQueryRequestV1
            )
        )
        request = request_type.model_validate(request.model_dump())
        if authorization_context.user_status != UserStatus.ACTIVE:
            raise ControlledDataQueryDenied("DATA_QUERY_ACTOR_UNAVAILABLE")
        require_query_definition(request, self._rule_access(authorization_context, request.rule_id))
        now = self._clock()
        envelope = QueryEnvelopeService().build_data_query(
            request,
            principal=principal,
            authorization_context=authorization_context,
            runtime_snapshot=runtime_snapshot,
            request_id=request_id,
            root_span_id=root_span_id,
            received_at=now,
        )
        raw = envelope.query_input.raw_query
        packet = ContextPacket(
            envelope=AgentRunEnvelope(
                agent_run_id=f"data-query:{request_id}",
                request_id=request_id,
                session_id=None,
                workspace_mode="business",
                raw_query=raw,
                release_id=runtime_snapshot.release_id,
            ),
            effective_query=raw,
            query_plan=QueryPlan(
                raw_query=raw,
                effective_query=raw,
                action="pass_through",
                relation_type="standalone",
                history_scope="none",
            ),
            selection_mode="none",
            relevance_reason="STRUCTURED_DATA_QUERY_NO_MEMORY",
        )
        time_scope = f"{request.period_start}/{request.period_end_exclusive - timedelta(days=1)}"
        if period_query:
            _, source_id, subject_ref, _ = PERIOD_RULES[request.rule_id]
        else:
            selection = select_lf_metric_request(request.rule_id)
            source_id, subject_ref = selection.source_id, selection.subject_ref
        slot_ref = f"slot:time_scope:{canonical_sha256(time_scope)[:24]}"
        resolved = ResolvedGoalV1(
            candidate_id="structured-sales",
            resolved_slot_refs=(slot_ref,),
            source_binding=SourceBindingReference(binding_id=source_id, status="enabled"),
            time_scope=TimeRange(
                period_type="custom",
                start=request.period_start,
                end=request.period_end_exclusive - timedelta(days=1),
            ),
        )
        grant = self._authorization.authorize(
            envelope=envelope,
            goal_types=("business.descriptive_analysis",),
            resolved=resolved,
            grant_id=f"data-query-grant:{request_id}",
            issued_at=now,
            lf_subject_ref=subject_ref,
        )
        grant = self._resource_authorization.decorate(
            envelope=envelope,
            grant=grant,
            issued_at=now,
        ).grant
        if (
            grant.scope_outcome != "full"
            or source_id not in grant.authorized_source_ids
            or "business.descriptive_analysis" not in grant.authorized_goal_types
        ):
            raise ControlledDataQueryDenied("DATA_QUERY_SCOPE_DENIED")
        route = RoutePlan(
            route_plan_id=f"data-query-route:{request_id}",
            revision=1,
            disposition="proceed",
            request_ref=RequestRef(
                request_id=request_id,
                trace_id=request_id,
                query_envelope_hash=canonical_sha256(envelope),
                context_packet_id=packet.context_packet_id,
                context_packet_revision=0,
            ),
            query_resolution=QueryResolution(
                effective_query=raw,
                dialogue_act="structured_data_query",
                conversation_action="new_question",
                relation_type="standalone",
            ),
            goals=(
                GoalSpec(
                    goal_id=f"data-query-goal:{request_id}",
                    ordinal=1,
                    domain="business",
                    goal_type="business.descriptive_analysis",
                    objective=request.rule_id,
                    standalone_query=raw,
                    resolved_slot_refs=(slot_ref,),
                    confidence=1,
                    evidence_requirements=(
                        EvidenceRequirement(
                            requirement_id=f"data-query-evidence:{request_id}",
                            evidence_kind="aggregate_metric",
                            subject_refs=(subject_ref,),
                            time_scope=time_scope,
                            granularity=request.granularity,
                        ),
                    ),
                ),
            ),
            scope=RouteScope(
                scope_intent=ScopeIntent(
                    requested_resource_refs=envelope.requested_resources,
                    time_scope=time_scope,
                    derivation="explicit_user_selection",
                ),
                authorized_scope_grant_ref=grant.to_ref(),
                scope_outcome="full",
            ),
            delivery_intent=envelope.delivery_preference,
            policy_summary=PolicySummary(
                semantic_confidence=1,
                deterministic_rule_hits=("STRUCTURED_SALES_RULE_V1",),
                goal_registry_version=self._validator.registry_version,
                slot_schema_version="structured-sales-slots.v1",
                policy_snapshot_version=f"authorization-revision:{grant.authorization_revision}",
            ),
        )
        route = self._validator.validate(route, grant=grant)
        answer = await self._primary.run(
            query_envelope=envelope,
            context_packet=packet,
            route_plan=route,
            grant=grant,
        )
        require_query_definition(request, self._rule_access(authorization_context, request.rule_id))
        if period_query:
            return PeriodDataResultV1.model_validate(answer)
        response_type = (
            LogisticsDataQueryResponseV1
            if isinstance(request, LogisticsDataQueryRequestV1)
            else SalesDataQueryResponseV1
        )
        return response_type(
            request_id=request_id,
            trace_id=request_id,
            rule_id=request.rule_id,
            definition_hash=request.definition_hash,
            period_start=request.period_start,
            period_end_exclusive=request.period_end_exclusive,
            source_id=source_id,
            answer_view=answer,
        )
