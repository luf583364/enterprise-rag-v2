"""Catalog-only HTML needs no fabricated metric, period or chunk Citation."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.goal_knowledge_search_tool import GoalKnowledgeCatalogTool
from app.application.execution.agent_tools import KnowledgeSearchTool
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.goal_catalog_analysis import analyze_goal_catalog
from app.domain.agent_run.goal_catalog_delivery import project_goal_catalog
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import DeterministicResolver
from app.domain.evidence.goal_catalog import govern_goal_catalog
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_registry_provider import source_binding_version
from app.domain.reporting.goal_report_artifact import (
    GoalReportArtifactRequestV1,
    GoalReportSnapshotV1,
)
from app.application.delivery.goal_report_html import render_goal_report_html
from app.tests.test_database_query_access import access_fixture
from app.tests.test_goal_report_html_artifact import NOW
from app.tests.test_multi_goal_document_authorization import _registry_for_documents, _source
from app.tests.test_multi_goal_runtime_handoff import _Retrieval, _Membership
from app.tests.test_multi_goal_scope_issuance import _query_context


async def catalog_report_case():
    registry_payload = _registry_for_documents().model_dump(mode="json")
    registry_payload["roles"]["viewer"]["capabilities"].append("report_generation")
    for source in registry_payload["sources"]:
        if source["source_type"] == "knowledge":
            source["document_ids"] = []
    registry = AgentRunRegistry.model_validate(registry_payload)
    goals = GoalRegistry(
        registry_version="catalog-report-test",
        goals=(
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
            GoalDefinition(goal_type="delivery.report_request", domain="business"),
        ),
    )
    candidate, envelope, packet = _query_context(
        (
            ("列出当前授权文档目录", "knowledge.question_answer"),
            ("将目录生成报告", "delivery.report_request"),
        )
    )
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                candidate.goal_candidates[0].model_copy(
                    update={"output_intent": "document_catalog"}
                ),
                candidate.goal_candidates[1].model_copy(
                    update={"output_intent": "report", "depends_on_candidate_ids": ("g1",)}
                ),
            )
        }
    )
    old, _, _ = access_fixture()
    envelope = envelope.model_copy(
        update={
            "actor_context": old.envelope.actor_context,
            "delivery_preference": envelope.delivery_preference.model_copy(
                update={"mode": "report"}
            ),
            "requested_resources": RequestedResources(
                selection_mode="scoped", knowledge_base_ids=("kb-a", "kb-b")
            ),
            "runtime_snapshot": envelope.runtime_snapshot.model_copy(
                update={"source_binding_version": source_binding_version(registry)}
            ),
        }
    )
    resolved = DeterministicResolver(reference_date=NOW.date()).resolve_goals(
        candidate, packet, goal_registry=goals
    )
    ids = {"g1": "goal:1", "g2": "goal:2"}
    grant = AuthorizedScopeService(
        registry,
        document_catalog_goal_enabled=True,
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
        goal_registry=goals,
        grant_id="grant:catalog-report",
        issued_at=NOW,
    )
    validator = RoutePlanValidator(goals)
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
        goal_registry=goals,
        grant=grant,
    )
    handoff = MultiGoalRouteHandoffV1(route, grant, envelope, packet, resolved, ids)
    source = _source()
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        source, clock=lambda: NOW + timedelta(seconds=1)
    )
    retrieval = _Retrieval()
    tool = GoalKnowledgeCatalogTool(
        KnowledgeSearchTool(
            retrieval, membership_verifier=_Membership(), clock=lambda: NOW + timedelta(seconds=1)
        ),
        snapshots=snapshots,
        registry=SimpleNamespace(
            snapshot=lambda _context=None: registry,
            snapshot_for_source_binding_version=lambda _version, _context=None: registry,
            source_binding_version=lambda _registry: source_binding_version(registry),
        ),
        clock=lambda: NOW + timedelta(seconds=1),
        topic_review_reader=SimpleNamespace(
            active_topic_review_for_identity=lambda _identity, _ref: None
        ),
    )
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor(
            (),
            goal_tools=(tool,),
            goal_execution_enabled=True,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        goal_resolver=GoalExecutionResolver(validator, clock=lambda: NOW + timedelta(seconds=1)),
        goal_validator=MultiGoalRoutePlanValidator(goals),
        clock=lambda: NOW + timedelta(seconds=1),
    )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    snapshots._clock = lambda: NOW + timedelta(seconds=3)
    current = snapshots.capture(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        grant=grant,
        retrieval_target_ids=grant.knowledge_base_ids,
        include_document_identities=True,
    )
    reviewed = {
        (identity.kb_id, identity.document_id): None for identity in current.document_identities
    }
    evidence = govern_goal_catalog(
        route,
        grant,
        outcome.batch,
        outcome.knowledge_scopes,
        current.snapshot,
        current.document_identities,
        reviewed,
        contract_version=2,
    )
    analysis = analyze_goal_catalog(evidence, route, grant, analyzed_at=NOW + timedelta(seconds=4))
    catalog = project_goal_catalog(analysis, grant, projected_at=NOW + timedelta(seconds=5))
    status = build_goal_evidence_status_batch(
        route, outcome.compilation, outcome.batch, grant, assessed_at=NOW + timedelta(seconds=5)
    )
    composite = GoalCompositeDeliveryProjectionV1.build(
        route_plan=route,
        grant=grant,
        status=status,
        catalog=catalog,
        report_enabled=True,
        projected_at=NOW + timedelta(seconds=5),
    )
    request = GoalReportArtifactRequestV1.build(
        composite=composite,
        report_goal_id=route.goals[-1].goal_id,
        actor_context=envelope.actor_context,
        runtime_snapshot=envelope.runtime_snapshot,
        compilation=outcome.compilation,
        execution_batch=outcome.batch,
        knowledge_scopes=outcome.knowledge_scopes,
        requested_at=NOW + timedelta(seconds=5),
    )
    assert not retrieval.calls
    return request, snapshots, source, current


@pytest.mark.anyio
async def test_catalog_only_report_preserves_metadata_scopes_and_no_public_citations():
    request, _, _, _ = await catalog_report_case()
    snapshot = GoalReportSnapshotV1.freeze(request, frozen_at=NOW + timedelta(seconds=6))
    assert snapshot.input.knowledge_scopes == request.knowledge_scopes
    assert not snapshot.citation_catalog and snapshot.data_as_of is None
    assert len(snapshot.sections) == 1 and snapshot.sections[0].kind == "document_metadata"
    html = render_goal_report_html(snapshot).decode("utf-8")
    assert "差旅制度.pdf" in html and "产品手册.pdf" in html
    assert "【" not in html and "KPI" not in html and "sales" not in html
    assert "无公开原文引用" in html
    values = {key: value for key, value in request if key not in {"schema_version", "content_hash"}}
    with pytest.raises(ValueError, match="SCOPE_SET_MISMATCH"):
        GoalReportArtifactRequestV1.build(**{**values, "knowledge_scopes": ()})
    scope = request.knowledge_scopes[0]
    with pytest.raises(ValueError, match="SCOPE_BINDING_MISMATCH"):
        from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1

        node = GoalNodeScopeBindingV1.build(
            **{
                **{
                    key: value
                    for key, value in scope.node_scope
                    if key not in {"schema_version", "content_hash"}
                },
                "resolution_hash": "f" * 64,
            }
        )
        GoalReportArtifactRequestV1.build(
            **{**values, "knowledge_scopes": (scope.model_copy(update={"node_scope": node}),)}
        )
