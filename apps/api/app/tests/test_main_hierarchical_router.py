from datetime import date

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.policy import AuthorizationContext, UnderstandingPolicy
from app.domain.agent_run.resolver import ResolvedUnderstanding, SourceBindingReference
from app.domain.agent_run.router import MainHierarchicalRouter, RouterInputSnapshot
from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.analytics.time_model import TimeRange
from app.domain.context.query_plan import QueryPlan
from app.domain.workspace.intent_router import WorkspaceIntentRouter


def _packet() -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="request-1",
            session_id="session-1",
            workspace_mode="business",
            raw_query="2020年销售额",
            release_id="r1",
            model_version=None,
        ),
        effective_query="2020年销售额",
        query_plan=QueryPlan(
            raw_query="2020年销售额",
            action="pass_through",
            relation_type="standalone",
            effective_query="2020年销售额",
            history_scope="none",
        ),
        memory_summary="东丽销售上下文",
    )


def _resolved() -> ResolvedUnderstanding:
    return ResolvedUnderstanding(
        candidate=UnderstandingCandidate(
            workspace_candidate="business",
            task_candidate="sales_analysis",
            capability_candidates=["descriptive_analytics"],
            entity_mentions=[],
            time_expression="2020年",
            desired_output="analysis",
            deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
            confidence=0.9,
        ),
        time_range=TimeRange(period_type="year", start=date(2020, 1, 1), end=date(2020, 12, 31)),
        source_binding=SourceBindingReference(binding_id="sales-smoke", status="enabled"),
    )


def test_main_router_emits_only_deidentified_snapshot_and_execution_policy() -> None:
    packet = _packet()
    resolved = _resolved()
    policy = UnderstandingPolicy().decide(
        packet=packet,
        resolved=resolved,
        authorization=AuthorizationContext(
            role="analyst", allowed_capabilities={"descriptive_analytics"}
        ),
        explicit_workspace="business",
    )

    snapshot = RouterInputSnapshot.from_context(packet=packet, resolved=resolved)
    decision = MainHierarchicalRouter(WorkspaceIntentRouter()).route(
        snapshot=snapshot, policy=policy
    )

    assert snapshot.context_summary_hash != packet.memory_summary
    assert snapshot.entity_refs == []
    assert decision.workspace == "business"
    assert decision.task_type == "sales_analysis"
    assert decision.execution_policy == "single_or_composite_plan_required"


def test_main_router_uses_existing_rule_router_only_for_fallback() -> None:
    packet = _packet()
    resolved = _resolved().model_copy(
        update={
            "candidate": UnderstandingCandidate.empty(),
            "missing_slots": ["semantic_understanding_unavailable"],
        }
    )
    policy = UnderstandingPolicy().decide(
        packet=packet,
        resolved=resolved,
        authorization=AuthorizationContext(
            role="analyst", allowed_capabilities={"descriptive_analytics"}
        ),
    )

    decision = MainHierarchicalRouter(WorkspaceIntentRouter()).route(
        snapshot=RouterInputSnapshot.from_context(packet=packet, resolved=resolved), policy=policy
    )

    assert policy.action == "fallback"
    assert decision.decision_source == "legacy_fallback"
    assert decision.workspace == "analytics"
