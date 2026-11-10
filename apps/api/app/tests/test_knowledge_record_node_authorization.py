"""One composite grant, independently narrowed and revalidated data invocations."""

from dataclasses import replace

import pytest

from app.application.execution.agent_tools import ToolExecutionContext
from app.application.access.database_query_access import DatabaseQueryAccessDenied
from app.application.execution.execution_control_context import (
    bind_execution_plan,
    build_execution_control_context,
    ExecutionScopeViolation,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.knowledge_base.snapshots import AuthorizedKnowledgeBaseCatalogSnapshot
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_grant import KNOWLEDGE_RECORD_GOAL_TYPES
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1, KnowledgeSkillSourceV1
from app.tests import test_knowledge_base_realtime_security as kb
from app.tests.test_database_query_access import access_fixture, binding_plan, QUERY
from app.tests.test_knowledge_skill_selected_scope import _snapshot_ref


def composite_fixture():
    original, state, factory = access_fixture()
    envelope = original.envelope
    grant = original.grant.model_copy(
        update={
            "workspace": "hybrid",
            "requested_goal_types": KNOWLEDGE_RECORD_GOAL_TYPES,
            "authorized_goal_types": KNOWLEDGE_RECORD_GOAL_TYPES,
            "authorized_capability_ids": ("business_lookup", "knowledge_search"),
            "authorized_source_ids": ("policy", "sales_db"),
            "knowledge_base_ids": ("policy",),
        }
    )
    route = binding_plan(grant, envelope)
    db_goal = route.goals[0].model_copy(
        update={
            "goal_id": "order-goal",
            "evidence_requirements": (
                route.goals[0]
                .evidence_requirements[0]
                .model_copy(
                    update={
                        "requirement_id": "order-rows",
                        "evidence_kind": "business_record",
                    }
                ),
            ),
        }
    )
    knowledge_goal = db_goal.model_copy(
        update={
            "goal_id": "knowledge-goal",
            "ordinal": 2,
            "goal_type": "knowledge.question_answer",
            "domain": "knowledge",
            "standalone_query": "Explain the company reimbursement policy.",
            "evidence_requirements": (
                db_goal.evidence_requirements[0].model_copy(
                    update={
                        "requirement_id": "policy-content",
                        "evidence_kind": "document_support",
                    }
                ),
            ),
        }
    )
    route = route.model_copy(update={"goals": (db_goal, knowledge_goal)})
    db_node = ExecutionNode(
        node_id="order-node",
        tool_name="business_lookup",
        source_ids=("sales_db",),
        requirement_ids=["order-rows"],
        entity_refs=db_goal.entity_refs,
        inputs={"query": QUERY, "goal_id": db_goal.goal_id},
    )
    knowledge_node = ExecutionNode(
        node_id="policy-node",
        tool_name="knowledge_search",
        source_ids=("policy",),
        knowledge_base_ids=("policy",),
        requirement_ids=["policy-content"],
        inputs={"query": knowledge_goal.standalone_query, "goal_id": knowledge_goal.goal_id},
    )
    plan = ExecutionPlan(
        execution_id="composite-test",
        shape="composite",
        nodes=[db_node, knowledge_node],
        dependencies={"order-node": [], "policy-node": []},
        approved_capabilities=["business_lookup", "knowledge_search"],
        source_binding_id="sales_db",
        required_evidence_ids=["order-rows", "policy-content"],
        requirement_types={"order-rows": "business_record", "policy-content": "document_support"},
        max_calls=2,
        max_elapsed_ms=5000,
    )
    plan = bind_execution_plan(
        plan,
        grant=grant,
        request_ref=RequestRef(
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            actor_id=grant.actor_id,
            workspace=grant.workspace,
            agent_run_id=grant.request_id,
            query_envelope_hash=canonical_sha256(envelope),
            context_packet_id=route.request_ref.context_packet_id,
            context_packet_revision=route.request_ref.context_packet_revision,
        ),
        runtime_ref=RuntimeRef(
            release_id=envelope.runtime_snapshot.release_id,
            runtime_data_profile_id="composite",
            runtime_data_profile_version=grant.data_profile_version,
            capability_registry_version=grant.capability_registry_version,
            source_binding_version=grant.source_binding_version,
            policy_snapshot_version=route.policy_summary.policy_snapshot_version,
        ),
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        route_plan_hash=canonical_sha256(route),
    )
    scope = KnowledgeSkillScopeV1(
        grant=grant,
        snapshot=AuthorizedKnowledgeBaseCatalogSnapshot(
            snapshot_id="composite-snapshot",
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_bases=(_snapshot_ref("policy"),),
            captured_at=state.now,
            expires_at=grant.expires_at,
        ),
        sources=(KnowledgeSkillSourceV1(source_id="policy", kb_id="policy"),),
        auth_session_id=envelope.actor_context.auth_session_id,
        identity_version="identity.v1",
    )
    context = ToolExecutionContext(
        control=build_execution_control_context(plan, validated_at=state.now),
        effective_query="Combined root question",
        knowledge_scope=scope,
    )
    args = dict(
        grant=grant,
        envelope=envelope,
        route_plan=route,
        query=QUERY,
        execution_plan=plan,
        node=db_node,
    )
    return factory, args, context, state


def test_node_projection_keeps_one_parent_ref_but_separates_query_and_resources():
    factory, args, context, _ = composite_fixture()
    db_node, knowledge_node = args["execution_plan"].nodes
    database = context.for_node(db_node)
    knowledge = context.for_node(knowledge_node)
    assert database.control is knowledge.control is context.control
    assert database.effective_query == QUERY
    assert database.source_ids == ("sales_db",)
    assert database.knowledge_scope is None and database.knowledge_base_id is None
    assert database.document_ids == database.attachment_refs == ()
    assert knowledge.effective_query == knowledge_node.inputs["query"]
    assert knowledge.source_ids == ("policy",) and knowledge.knowledge_base_id == "policy"
    assert knowledge.entity_refs == ()
    assert knowledge.knowledge_scope is context.knowledge_scope
    database.assert_node_authorized(db_node)
    knowledge.assert_node_authorized(knowledge_node)
    access = factory.bind(**args)
    assert access.grant is args["grant"]
    access.revalidate()


@pytest.mark.parametrize(
    "field,value",
    [
        ("inputs", {"query": "changed query", "goal_id": "order-goal"}),
        ("inputs", {"query": QUERY, "goal_id": "knowledge-goal"}),
        ("source_ids", ("policy",)),
        ("knowledge_base_ids", ("policy",)),
        ("document_ids", ("secret-doc",)),
        ("attachment_refs", ("private-upload",)),
        ("requirement_ids", ["policy-content"]),
        ("entity_refs", ("different-entity",)),
    ],
)
def test_forged_database_node_cannot_borrow_knowledge_or_another_query(field, value):
    factory, args, context, _ = composite_fixture()
    bad = args["node"].model_copy(update={field: value})
    with pytest.raises(DatabaseQueryAccessDenied):
        factory.bind(**{**args, "node": bad})
    with pytest.raises(ExecutionScopeViolation):
        context.for_node(bad)


@pytest.mark.parametrize(
    "fault",
    [
        "missing_node",
        "missing_plan",
        "wrong_goal",
        "wrong_request",
        "changed_binding",
        "pure_legacy_entry",
    ],
)
def test_union_grant_requires_complete_sealed_composite_invocation(fault):
    factory, args, _, _ = composite_fixture()
    if fault == "missing_node":
        args["node"] = None
    if fault == "missing_plan":
        args["execution_plan"] = None
    if fault == "wrong_goal":
        goal = args["route_plan"].goals[0].model_copy(update={"standalone_query": "another order"})
        args["route_plan"] = args["route_plan"].model_copy(
            update={"goals": (goal, args["route_plan"].goals[1])}
        )
    if fault == "wrong_request":
        args["envelope"] = args["envelope"].model_copy(
            update={
                "actor_context": args["envelope"].actor_context.model_copy(
                    update={"actor_id": "another-user"}
                )
            }
        )
    if fault == "changed_binding":
        binding = args["execution_plan"].scope_binding.model_copy(
            update={"authorized_source_ids": ("policy", "sales_db", "unrelated")}
        )
        args["execution_plan"] = args["execution_plan"].model_copy(
            update={"scope_binding": binding}
        )
    if fault == "pure_legacy_entry":
        args.pop("node")
        args.pop("execution_plan")
    with pytest.raises(DatabaseQueryAccessDenied):
        factory.bind(**args)


@pytest.mark.parametrize("fault", ["mutated_plan", "revoked", "expired", "capability", "session"])
def test_bound_composite_query_rechecks_plan_and_current_rights(fault):
    factory, args, _, state = composite_fixture()
    access = factory.bind(**args)
    if fault == "mutated_plan":
        args["execution_plan"].nodes[0].inputs["query"] = "another order"
    if fault == "revoked":
        state.databases = ()
    if fault == "expired":
        state.now = access.grant.expires_at
    if fault == "capability":
        state.formal.capability_keys = set()
    if fault == "session":
        state.session.revoked_at = state.now
    with pytest.raises(DatabaseQueryAccessDenied):
        access.revalidate()


@pytest.mark.parametrize("stage", kb.STAGES)
def test_knowledge_guard_accepts_composite_goal_membership_without_expanding_kb(stage):
    grant = kb._grant(
        workspace="hybrid",
        requested_goal_types=KNOWLEDGE_RECORD_GOAL_TYPES,
        authorized_goal_types=KNOWLEDGE_RECORD_GOAL_TYPES,
        authorized_capability_ids=("business_lookup", "knowledge_search"),
        authorized_source_ids=("knowledge-source", "sales_db"),
    )
    current = kb._authorization(workspace="hybrid")
    reader = kb._AuthorizationReader(current)
    guard = kb._guard(authorization=reader)
    args = dict(
        stage=stage,
        grant=grant,
        actor_id=grant.actor_id,
        source_bindings=kb._source_bindings(),
        checked_at=kb.NOW,
    )
    assert guard.require_access(**args, targets=(kb._target(),)).grant_hash == grant.grant_hash
    with pytest.raises(KnowledgeBaseRealtimeAccessDenied):
        guard.require_access(**args, targets=(kb._target(kb_id="other-kb"),))
    reader.state = replace(current, authorized_capability_ids=())
    with pytest.raises(KnowledgeBaseRealtimeAccessDenied):
        guard.require_access(**args, targets=(kb._target(),))
