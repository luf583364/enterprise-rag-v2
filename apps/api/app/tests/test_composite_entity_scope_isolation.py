"""Unused parent/knowledge terms cannot become database invocation scope."""

import pytest

from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.query_routing.route_plan_service import RoutePlanService
from app.application.access.database_query_access import (
    AuthorizedDatabaseQueryService,
    DatabaseQueryAccessDenied,
)
from app.application.data_services.db_service import DbService
from app.domain.agent_run.registry import EntityRegistration, SourceRegistration
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests import test_goal_routing_service as routing
from app.tests.test_governed_record_lookup_primary import _Executor, ORDER
from app.tests.test_knowledge_record_node_authorization import composite_fixture


def test_database_invocation_uses_projected_entity_scope_not_unrelated_parent_terms():
    _, args, context, _ = composite_fixture()
    # The parent may carry context belonging to the knowledge Goal. The DB node
    # is already sealed and its scope contains no entity filter.
    parent = context.model_copy(update={"entity_refs": ("kb-only-company",)})
    projected = parent.for_node(args["node"])
    assert projected.entity_refs == args["node"].entity_refs == ()
    assert projected.effective_query == args["query"]
    parent.assert_node_authorized(args["node"])


@pytest.mark.parametrize(
    "suffix",
    [
        "，同时解释东丽公司的规则",
        "，同时解释物流制度",
        "，以及订单 RD0792504259999",
    ],
)
def test_database_adapter_rejects_parent_or_other_goal_text_before_sql(suffix):
    factory, args, _, _ = composite_fixture()
    access = factory.bind(**args)
    executor = _Executor([[ORDER]])
    service = AuthorizedDatabaseQueryService(DbService(executor, catalog=factory.catalog), access)
    with pytest.raises(DatabaseQueryAccessDenied) as denied:
        service.query(
            args["query"] + suffix, role=access.grant.role, request_id=access.grant.request_id
        )
    assert denied.value.code == "governed_database_query_mismatch"
    assert executor.calls == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("entity_refs", ("kb-only-company",)),
        ("inputs", {"query": "解释东丽公司的规则", "goal_id": "knowledge-goal"}),
    ],
)
def test_knowledge_goal_cannot_be_substituted_for_the_sealed_database_node(field, value):
    factory, args, _, _ = composite_fixture()
    args["node"] = args["node"].model_copy(update={field: value})
    with pytest.raises(DatabaseQueryAccessDenied) as denied:
        factory.bind(**args)
    assert denied.value.code == "governed_database_node_scope_mismatch"


@pytest.mark.parametrize(
    "knowledge_query",
    [
        "解释示例公司的付款制度",
        "解释示例产品的售后规则",
        "解释公司物流制度",
    ],
)
def test_registered_knowledge_terms_never_change_order_goal_scope_or_database_slot(knowledge_query):
    goal_registry, registry = routing._registries()
    registry = registry.model_copy(
        update={
            "sources": [
                *registry.sources,
                *(
                    SourceRegistration(
                        source_id=slot,
                        source_type="analytics",
                        status="enabled",
                        capabilities={"governed_database_lookup"},
                    )
                    for slot in ("sales_db", "express_db")
                ),
            ],
            "entities": [
                EntityRegistration(
                    entity_id="company-example",
                    entity_type="company",
                    canonical_name="示例公司",
                    source_ids={"sales_db": "example-company"},
                    status="enabled",
                ),
                EntityRegistration(
                    entity_id="product-example",
                    entity_type="product",
                    canonical_name="示例产品",
                    source_ids={"sales_db": "example-product"},
                    status="enabled",
                ),
            ],
        }
    )
    database_query = f"查询订单 {ORDER} 的数量和状态"
    query = database_query + "，同时" + knowledge_query
    envelope = routing._envelope(query, workspace_preference="auto")
    candidate = dict(
        workspace_candidate="hybrid",
        task_candidate="lookup",
        entity_mentions=[],
        deliverable_spec={"response_mode": "answer_only"},
        confidence=0.95,
        goal_candidates=[
            dict(
                candidate_id="order",
                ordinal=1,
                goal_type="business.order.lookup",
                objective="查询订单",
                standalone_query=database_query,
                confidence=0.95,
            ),
            dict(
                candidate_id="policy",
                ordinal=2,
                goal_type="knowledge.question_answer",
                objective="解释制度",
                standalone_query=knowledge_query,
                confidence=0.95,
            ),
        ],
    )
    service = GoalRoutingService(
        goal_registry=goal_registry,
        agent_registry=registry,
        semantic_understanding=SemanticUnderstanding(routing._Model(candidate)),
        reference_date=routing.NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        legacy_hybrid_enabled=False,
        knowledge_record_enabled=True,
        record_query_source_bindings={"sales_order": "sales_db", "express_by_order": "express_db"},
        clock=lambda: routing.NOW,
        grant_id_factory=lambda: "isolated-composite",
    )
    validator = RoutePlanValidator(goal_registry)
    planned = RoutePlanService(
        goal_routing=service,
        validator=validator,
        clarification=None,
        pending_enabled=False,
        clock=lambda: routing.NOW,
    ).plan(
        packet=routing._packet(query),
        envelope=envelope,
    )
    assert planned.plan is not None and planned.plan.disposition == "proceed", planned
    goal = next(goal for goal in planned.plan.goals if goal.goal_type == "business.order.lookup")
    assert goal.standalone_query == database_query
    assert goal.entity_refs == ()
    assert all(requirement.subject_refs == () for requirement in goal.evidence_requirements)
    assert planned.grant.authorized_source_ids == ("kb_default", "sales_db")
    assert planned.grant.authorized_entity_ids == ()
    resolution = GoalExecutionResolver(
        validator,
        clock=lambda: routing.NOW,
        legacy_hybrid_enabled=False,
        knowledge_record_enabled=True,
    ).resolve(
        plan=planned.plan,
        grant=planned.grant,
        envelope=envelope,
    )
    assert resolution.target == "knowledge_record"
