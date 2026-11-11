from datetime import date

from app.application.analysis.operating_analysis_service import OperatingAnalysisService
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.context.query_plan import QueryPlan
from app.domain.workspace.intent_router import WorkspaceIntentRouter


def _packet(query: str = "2020年销售额") -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="request-1",
            session_id="session-1",
            workspace_mode="business",
            raw_query=query,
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


def _candidate(*, time_expression: str | None = "2020年", entities: list[str] | None = None):
    return UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="sales_analysis",
        capability_candidates=["descriptive_analytics"],
        entity_mentions=entities or [],
        time_expression=time_expression,
        desired_output="analysis",
        deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
        confidence=0.9,
    )


def _service(*, capabilities: set[str] | None = None) -> OperatingAnalysisService:
    registry = AgentRunRegistry(
        roles={
            "analyst": RolePolicy(
                capabilities=capabilities if capabilities is not None else {"descriptive_analytics"}
            )
        },
        sources=[
            SourceRegistration(source_id="sales_smoke", source_type="analytics", status="enabled")
        ],
    )
    return OperatingAnalysisService(registry=registry, legacy_router=WorkspaceIntentRouter())


def test_prepare_compiles_only_an_authorized_bound_analysis_plan() -> None:
    prepared = _service().prepare(
        packet=_packet(),
        candidate=_candidate(),
        role="analyst",
        reference_date=date(2020, 12, 31),
        explicit_workspace="business",
    )

    assert prepared.status == "ready"
    assert prepared.execution_plan is not None
    assert prepared.execution_plan.shape == "single"
    assert prepared.execution_plan.source_binding_id == "sales_smoke"


def test_prepare_clarifies_before_compilation_for_denied_or_unresolved_inputs() -> None:
    denied = _service(capabilities=set()).prepare(
        packet=_packet(),
        candidate=_candidate(),
        role="analyst",
        reference_date=date(2020, 12, 31),
    )
    unresolved = _service().prepare(
        packet=_packet(),
        candidate=_candidate(entities=["未注册客户"]),
        role="analyst",
        reference_date=date(2020, 12, 31),
    )

    assert denied.status == "clarify"
    assert denied.execution_plan is None
    assert unresolved.status == "clarify"
    assert unresolved.resolved.missing_slots == ["entity"]


def test_prepare_requires_query_or_candidate_time_under_governed_reference_date() -> None:
    missing = _service().prepare(
        packet=_packet("销售额"),
        candidate=_candidate(time_expression=None),
        role="analyst",
        reference_date=date(2020, 12, 31),
    )
    deterministic = _service().prepare(
        packet=_packet("2020年销售额"),
        candidate=_candidate(time_expression=None),
        role="analyst",
        reference_date=date(2020, 12, 31),
    )

    assert missing.status == "clarify"
    assert missing.resolved.missing_slots == ["time_range"]
    assert deterministic.status == "ready"
    assert "TIME_EXPRESSION_DETERMINISTIC" in deterministic.resolved.deterministic_rule_hits
