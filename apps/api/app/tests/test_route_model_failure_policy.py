from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.policy import AuthorizationContext, UnderstandingPolicy
from app.domain.agent_run.resolver import ResolvedUnderstanding
from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.context.query_plan import QueryPlan


def _packet() -> ContextPacket:
    query = "请介绍公司的安全管理制度"
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="req-1",
            session_id="session-1",
            workspace_mode="knowledge",
            raw_query=query,
            release_id="release-1",
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            action="pass_through",
            relation_type="standalone",
            effective_query=query,
            history_scope="none",
        ),
    )


def test_strict_model_failure_policy_clarifies_without_legacy_router_fallback() -> None:
    decision = UnderstandingPolicy(strict_model_failure=True).decide(
        packet=_packet(),
        resolved=ResolvedUnderstanding(
            candidate=UnderstandingCandidate.empty(),
            missing_slots=["semantic_understanding_unavailable"],
        ),
        authorization=AuthorizationContext(
            role="analyst",
            allowed_capabilities={"knowledge_search"},
        ),
    )

    assert decision.action == "clarify"
    assert decision.execution_policy == "clarification"
    assert decision.reason_codes == ["SEMANTIC_CANDIDATE_UNAVAILABLE"]
    assert decision.missing_slots == ["semantic_understanding"]


def test_legacy_policy_default_remains_unchanged_for_flag_off_compatibility() -> None:
    decision = UnderstandingPolicy().decide(
        packet=_packet(),
        resolved=ResolvedUnderstanding(candidate=UnderstandingCandidate.empty()),
        authorization=AuthorizationContext(role="analyst"),
    )

    assert decision.action == "fallback"
    assert decision.execution_policy == "legacy_fallback"
