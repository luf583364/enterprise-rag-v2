from datetime import date

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.policy import AuthorizationContext, UnderstandingPolicy
from app.domain.agent_run.resolver import (
    EntityReference,
    ResolvedUnderstanding,
    SourceBindingReference,
)
from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.analytics.time_model import TimeRange
from app.domain.context.query_plan import QueryPlan, history_recall_plan


def _packet(query: str, *, workspace: str = "business") -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="request-1",
            session_id="session-1",
            workspace_mode=workspace,
            raw_query=query,
            release_id="release-1",
            model_version=None,
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            action="pass_through",
            relation_type="standalone",
            effective_query=query,
            history_scope="none",
        ),
        memory_summary="safe context summary",
    )


def _resolved(*, capability: str = "descriptive_analytics", missing: list[str] | None = None):
    candidate = UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="sales_analysis",
        capability_candidates=[capability],
        entity_mentions=["东丽"],
        time_expression="2020年",
        desired_output="analysis",
        deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
        confidence=0.9,
    )
    return ResolvedUnderstanding(
        candidate=candidate,
        entity_refs=[
            EntityReference(entity_id="company-toray", display_name="东丽", entity_type="company")
        ],
        time_range=TimeRange(period_type="year", start=date(2020, 1, 1), end=date(2020, 12, 31)),
        source_binding=SourceBindingReference(binding_id="sales-smoke", status="enabled"),
        missing_slots=missing or [],
    )


def test_explicit_workspace_then_capability_then_resolution_is_the_policy_order() -> None:
    decision = UnderstandingPolicy().decide(
        packet=_packet("东丽2020年销售额"),
        resolved=_resolved(),
        authorization=AuthorizationContext(
            role="analyst", allowed_capabilities={"descriptive_analytics"}
        ),
        explicit_workspace="business",
    )

    assert decision.action == "approved"
    assert decision.workspace == "business"
    assert decision.reason_codes == [
        "EXPLICIT_WORKSPACE",
        "CAPABILITY_ALLOWED",
        "RESOLUTION_COMPLETE",
    ]


def test_policy_clarifies_missing_order_identifier_without_blocking_authorized_aggregate() -> None:
    policy = UnderstandingPolicy()
    authorization = AuthorizationContext(
        role="analyst", allowed_capabilities={"business_lookup", "descriptive_analytics"}
    )

    lookup = policy.decide(
        packet=_packet("查询订单", workspace="business"),
        resolved=_resolved(capability="business_lookup"),
        authorization=authorization,
        explicit_workspace="business",
    )
    aggregate = policy.decide(
        packet=_packet("2020年销售额", workspace="business"),
        resolved=_resolved(),
        authorization=authorization,
        explicit_workspace="business",
    )

    assert lookup.action == "clarify"
    assert "order_identifier" in lookup.missing_slots
    assert aggregate.action == "approved"


def test_policy_does_not_accept_llm_capability_outside_allowlist() -> None:
    decision = UnderstandingPolicy().decide(
        packet=_packet("东丽2020年销售额"),
        resolved=_resolved(),
        authorization=AuthorizationContext(role="viewer", allowed_capabilities={"business_lookup"}),
        explicit_workspace="business",
    )

    assert decision.action == "clarify"
    assert decision.reason_codes == ["EXPLICIT_WORKSPACE", "CAPABILITY_DENIED"]


def test_history_recall_bypasses_router_and_all_tools() -> None:
    packet = _packet("我第一个问题是什么", workspace="knowledge")
    plan = history_recall_plan(packet.effective_query, [])
    assert plan is not None
    packet = packet.model_copy(update={"query_plan": plan})

    decision = UnderstandingPolicy().decide(
        packet=packet,
        resolved=_resolved(),
        authorization=AuthorizationContext(
            role="analyst", allowed_capabilities={"descriptive_analytics"}
        ),
    )

    assert decision.action == "history_recall"
    assert decision.execution_policy == "conversation_history"
