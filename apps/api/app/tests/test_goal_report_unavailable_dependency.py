"""An unexecuted knowledge dependency needs no fabricated retrieval scope."""

from threading import BoundedSemaphore
from types import SimpleNamespace

import pytest

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.data_services.db_service import DbService
from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.execution.goal_business_lookup_tool import GoalBusinessLookupTool
from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.access.goal_database_query_access import GoalDatabaseQueryAccessFactory
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.execution.multi_goal_execution_plan_compiler import (
    MultiGoalExecutionPlanCompiler,
)
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanService
from app.core.app_config import DatabaseSlotConfig
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import DeterministicResolver
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_registry_provider import source_binding_version
from app.domain.reporting.goal_report_artifact import GoalReportArtifactRequestV1
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_database_query_access import access_fixture
from app.tests.test_db_catalog_policy import _config_with_catalog, _order_catalog_item
from app.tests.test_goal_database_query_access import NOW, _REGISTRY
from app.tests.test_goal_report_html_artifact import report_case
from app.tests.test_multi_goal_scope_issuance import _query_context


@pytest.mark.anyio
async def test_unavailable_knowledge_and_successful_order_produce_blocked_report_without_scope(
    tmp_path,
):
    old, state, access_factory = access_fixture()
    registry = AgentRunRegistry.model_validate(
        {
            "roles": {
                "viewer": {
                    "capabilities": ["knowledge_search", "business_lookup", "report_generation"]
                }
            },
            "sources": [
                {
                    "source_id": "kb_test",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": ["kb-test"],
                },
                {
                    "source_id": "sales_db",
                    "source_type": "analytics",
                    "status": "enabled",
                    "capabilities": ["governed_database_lookup"],
                },
            ],
        }
    )
    candidate, envelope, packet = _query_context(
        (
            ("总结一般说明", "knowledge.question_answer"),
            ("查订单 RD0792504250068", "business.order.lookup"),
            ("将前述结果生成报告", "delivery.report_request"),
        )
    )
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                candidate.goal_candidates[0].model_copy(update={"output_intent": "summary"}),
                candidate.goal_candidates[1],
                candidate.goal_candidates[2].model_copy(
                    update={"output_intent": "report", "depends_on_candidate_ids": ("g1", "g2")}
                ),
            )
        }
    )
    envelope = envelope.model_copy(
        update={
            "actor_context": old.envelope.actor_context,
            "runtime_snapshot": envelope.runtime_snapshot.model_copy(
                update={"source_binding_version": source_binding_version(registry)}
            ),
            "delivery_preference": envelope.delivery_preference.model_copy(
                update={"mode": "report"}
            ),
        }
    )
    resolved = DeterministicResolver(reference_date=NOW.date()).resolve_goals(
        candidate, packet, goal_registry=_REGISTRY
    )
    ids = {"g1": "goal:1", "g2": "goal:2", "g3": "goal:3"}
    grant = AuthorizedScopeService(
        registry,
        record_query_source_bindings={"sales_order": "sales_db"},
        upper_grant_decorator=lambda _env, upper, _at: upper.model_copy(
            update={
                "authorization_mode": "enforce",
                "authorization_revision": 12,
            }
        ),
    ).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        goal_registry=_REGISTRY,
        grant_id="grant:mixed-unavailable",
        issued_at=NOW,
    )
    validator = RoutePlanValidator(_REGISTRY)
    route = RoutePlanService(
        goal_routing=None,
        validator=validator,
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).compose_v3(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        goal_registry=_REGISTRY,
        grant=grant,
    )
    handoff = MultiGoalRouteHandoffV1(route, grant, envelope, packet, resolved, ids)
    state.registry = registry
    access_factory.catalog = build_query_catalog(
        _config_with_catalog(_order_catalog_item(roles=["viewer"]))
    )
    factory = GoalDatabaseQueryAccessFactory(
        access_factory,
        registry=SimpleNamespace(snapshot=lambda _ctx: registry),
        databases={
            "sales_db": DatabaseSlotConfig(
                enabled=True, driver="oracle+oracledb", user="synthetic", dsn="synthetic"
            )
        },
    )
    tool = GoalBusinessLookupTool(
        DbService(
            InMemorySqlExecutor({("sales_order", "RD0792504250068"): [["RD0792504250068"]]}),
            catalog=access_factory.catalog,
            observability_sink=RecordingAuditSink(),
        ),
        access_factory=factory,
        query_slots=BoundedSemaphore(1),
    )
    compiler = MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(
            validator, clock=lambda: NOW, multi_goal_order_lookup_enabled=True
        ),
        validator=MultiGoalRoutePlanValidator(_REGISTRY),
        goal_tools=(tool,),
    )
    compilation = compiler.compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        max_calls=1,
        max_elapsed_ms=20_000,
    )
    assert [part.disposition for part in compilation.decisions] == [
        "unavailable",
        "scheduled",
        "blocked",
    ]
    context = GoalToolExecutionContext(compilation, route, grant)
    bound = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(bound.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    status = build_goal_evidence_status_batch(route, compilation, batch, grant, assessed_at=NOW)
    evidence = build_goal_business_evidence(handoff, compilation, batch, factory, assessed_at=NOW)
    business = project_goal_business(
        analyze_goal_business(evidence, route, grant, analyzed_at=NOW), grant, projected_at=NOW
    )
    composite = GoalCompositeDeliveryProjectionV1.build(
        route_plan=route,
        grant=grant,
        status=status,
        business=business,
        report_enabled=True,
        projected_at=NOW,
    )
    request = GoalReportArtifactRequestV1.build(
        composite=composite,
        report_goal_id="goal:3",
        actor_context=envelope.actor_context,
        runtime_snapshot=envelope.runtime_snapshot,
        compilation=compilation,
        execution_batch=batch,
        requested_at=NOW,
        knowledge_scopes=(),
    )
    _, actor, service, _, checker, sessions, _ = await report_case(tmp_path)
    result = service.create_goal_report_html(request, actor)
    assert result.outcome == "blocked" and result.artifact is None and not checker.calls
    assert "RD0792504250068" in composite.text and request.knowledge_scopes == ()
    from sqlalchemy import select
    from app.infrastructure.persistence.tables import GoalReportArtifactRow

    with sessions() as session:
        assert session.scalars(select(GoalReportArtifactRow)).all() == []
