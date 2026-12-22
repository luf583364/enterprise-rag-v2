import pytest
import yaml
from pathlib import Path
from datetime import datetime

from app.core.config import FeatureFlags

from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.execution.plan_executor import PlanExecutor
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.tests.test_goal_database_query_access import NOW, _case, _REGISTRY
from app.tests.test_route_plan_cutover import (
    _enable_shared_context,
    _collect,
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.db.executor import SqlExecutionError
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_report_switch_default_off_and_configuration_mirrors(monkeypatch):
    monkeypatch.delenv("FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1", raising=False)
    assert FeatureFlags(_env_file=None).multi_goal_report_delivery_v1 is False
    with pytest.raises(ValueError, match="FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1 requires"):
        FeatureFlags(_env_file=None, multi_goal_report_delivery_v1=True)
    enabled = FeatureFlags(
        _env_file=None,
        multi_goal_report_delivery_v1=True,
        multi_goal_execution_v1=True,
        multi_goal_route_entry_v1=True,
        goal_execution_resolution_v1=True,
        query_envelope_v1=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
        route_plan_v1=True,
        pending_route_state=True,
        knowledge_base_snapshot_pinning=True,
    )
    assert enabled.multi_goal_report_delivery_v1 is True
    root = Path(__file__).resolve().parents[4]
    for filename, expected in ((".env", True), (".env.example", False)):
        lines = (
            (configuration_surface_path(root, filename)).read_text(encoding="utf-8").splitlines()
        )
        index = lines.index(f"FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1={str(expected).lower()}")
        assert lines[index - 1].startswith("#") and "关闭" in lines[index - 1]
    for variant, expected in (("local", True), ("example", False)):
        data = yaml.safe_load(
            (
                configuration_surface_path(root, f"apps/api/config/application.{variant}.yaml")
            ).read_text(encoding="utf-8")
        )
        assert data["feature_flags"]["multi_goal_report_delivery_v1"] is expected


@pytest.mark.anyio
@pytest.mark.parametrize("failed_dependency", [False, True])
async def test_report_delivery_references_only_verified_dependencies(failed_dependency):
    handoff, context, tool, _, _, compilation = _case(two_orders=True, include_report=True)
    bound = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(bound.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    if failed_dependency:
        first, second = batch.results
        failed = GoalToolResultV1.build(
            **{
                **second.model_dump(exclude={"content_hash", "schema_version"}),
                "status": "failed",
                "typed_payload": None,
                "source_versions": {},
                "error_code": "TEST_FAILURE",
            }
        )
        batch = GoalExecutionBatchV1.build(
            **{
                **batch.model_dump(
                    exclude={"content_hash", "schema_version", "disposition", "results"}
                ),
                "results": (first, failed),
            }
        )
    status = build_goal_evidence_status_batch(
        handoff.route,
        compilation,
        batch,
        handoff.grant,
        assessed_at=NOW,
    )
    evidence = build_goal_business_evidence(
        handoff, compilation, batch, tool._factory, assessed_at=NOW
    )
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW)
    business = project_goal_business(analysis, handoff.grant, projected_at=NOW)
    delivery = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        business=business,
        projected_at=NOW,
        report_enabled=True,
    )
    assert delivery.outcome == "partial"  # A layout is not a persisted report artifact.
    assert len(delivery.citation_catalog) == (1 if failed_dependency else 2)
    assert delivery.text.count("【1】") == 1
    assert ("依赖目标未完成" if failed_dependency else "能力尚未就绪") in delivery.text
    if failed_dependency:
        assert "依赖目标未完成" in delivery.text
        assert "【2】" not in delivery.text
    else:
        assert delivery.text.count("【2】") == 1
        assert (
            delivery.text.index("### 1.")
            < delivery.text.index("### 2.")
            < delivery.text.index("### 3.")
        )
    assert (
        GoalCompositeDeliveryProjectionV1.model_validate(delivery.model_dump(mode="json"))
        == delivery
    )
    disabled = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        business=business,
        projected_at=NOW,
    )
    assert disabled.outcome == "partial" and disabled.text.count("【1】") == 1
    foreign = type(analysis).build(
        **{
            **analysis.model_dump(exclude={"content_hash", "schema_version"}),
            "route_hash": "f" * 64,
            "entries": analysis.entries,
        }
    )
    with pytest.raises(ValueError, match="PROVIDER_MISMATCH"):
        GoalCompositeDeliveryProjectionV1.build(
            route_plan=handoff.route,
            grant=handoff.grant,
            status=status,
            business=project_goal_business(foreign, handoff.grant, projected_at=NOW),
            projected_at=NOW,
        )


@pytest.mark.parametrize("report_enabled", [False, True])
@pytest.mark.parametrize("failed_dependency", [False, True])
def test_two_orders_and_dependent_report_chat_sse(monkeypatch, report_enabled, failed_dependency):
    _enable_shared_context(monkeypatch)
    handoff, _, tool, _, sink, _ = _case(two_orders=True, include_report=True)
    if failed_dependency:
        original = tool._service._executor

        class SelectiveExecutor:
            def execute(self, query):
                if query.params == ("RD87654321",):
                    raise SqlExecutionError("executor_failure", "synthetic dependency failure")
                return original.execute(query)

        tool._service._executor = SelectiveExecutor()

    class FixtureDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is not None else NOW.replace(tzinfo=None)

    class GoalRouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            return None

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", FixtureDateTime)
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_REGISTRY), clock=lambda: NOW, multi_goal_order_lookup_enabled=True
        ),
        goal_validator=MultiGoalRoutePlanValidator(_REGISTRY),
        clock=lambda: NOW,
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=GoalRouteService(
            RoutePlanningResult(
                status="planned",
                authorization_outcome="full",
                multi_goal_handoff=handoff,
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_database_query_access_factory=tool._factory,
        goal_report_delivery_enabled=report_enabled,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    assert len(sink.records) == 2 and len(citations.items) == (1 if failed_dependency else 2)
    assert all(item.source_type == "db_row" for item in citations.items)
    assert answer.splitlines().count("- ORDERNUM：RD0792504250068") == 1
    assert answer.count("【1】") == 1
    assert answer.count("【2】") == (0 if failed_dependency else 1)
    assert ("依赖目标未完成" if failed_dependency else "能力尚未就绪") in answer
    assert answer.index("### 1.") < answer.index("### 2.") < answer.index("### 3.")
    if failed_dependency:
        assert "依赖目标未完成" in answer
        assert "- ORDERNUM：RD87654321" not in answer.splitlines()
    else:
        assert answer.splitlines().count("- ORDERNUM：RD87654321") == 1
