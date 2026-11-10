"""Composite KB selection and its sealed projection retain the knowledge Goal."""

import pytest

from app.application.execution.authorized_resource_routing_service import (
    AuthorizedResourceRoutingError,
)
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import GoalSpec
from app.domain.query_routing.scope_grant import KNOWLEDGE_RECORD_GOAL_TYPES
from app.tests import test_authorized_resource_routing_service as resources


KNOWLEDGE_QUERY = "人事制度有哪些要求？"
COMBINED_QUERY = "查询采购订单 RD0792504250068，同时" + KNOWLEDGE_QUERY


def _routing():
    envelope = resources._envelope(RequestedResources(selection_mode="auto"))
    envelope = envelope.model_copy(
        update={
            "workspace_preference": "auto",
            "query_input": envelope.query_input.model_copy(update={"raw_query": COMBINED_QUERY}),
        }
    )
    grant = resources._grant(("kb-hr", "kb-procurement")).model_copy(
        update={
            "workspace": "hybrid",
            "requested_goal_types": KNOWLEDGE_RECORD_GOAL_TYPES,
            "authorized_goal_types": KNOWLEDGE_RECORD_GOAL_TYPES,
            "authorized_capability_ids": ("business_lookup", "knowledge_search"),
            "authorized_source_ids": ("knowledge-main", "sales_db"),
        }
    )
    routed = resources._routing(envelope, grant)
    knowledge = routed.plan.goals[0].model_copy(
        update={
            "ordinal": 2,
            "standalone_query": KNOWLEDGE_QUERY,
        }
    )
    database = GoalSpec(
        goal_id="database-goal",
        ordinal=1,
        domain="business",
        goal_type="business.order.lookup",
        objective="Query procurement order",
        standalone_query="查询采购订单 RD0792504250068",
        confidence=1,
    )
    return envelope, routed.model_copy(
        update={
            "plan": routed.plan.model_copy(update={"goals": (database, knowledge)}),
        }
    )


def _semantic_decision():
    envelope, routed = _routing()
    semantic = resources._FakeSemanticSelector((resources._profile_match("kb-hr", score=1),))
    service = resources._semantic_service(semantic=semantic, reranker=resources._FakeReranker(()))
    return envelope, routed, service.select(envelope=envelope, route_planning=routed)


def test_deterministic_kb_routing_uses_knowledge_goal_instead_of_order_terms():
    envelope, routed = _routing()
    decision = resources._service().select(envelope=envelope, route_planning=routed)
    assert decision.plan.selected_resource_ids == ("kb-hr",)


def test_semantic_selector_receives_only_approved_knowledge_subquery_without_second_rerank():
    envelope, routed = _routing()
    semantic = resources._FakeSemanticSelector(
        (
            resources._profile_match("kb-hr", score=0.9),
            resources._profile_match("kb-procurement", score=0.8),
        )
    )
    reranker = resources._FakeReranker(
        (
            resources.KnowledgeBaseRerankResult(
                kb_id="kb-hr",
                confidence=0.99,
                reason_codes=("SEMANTIC_PRIMARY",),
            ),
        )
    )
    decision = resources._semantic_service(semantic=semantic, reranker=reranker).select(
        envelope=envelope,
        route_planning=routed,
    )
    assert semantic.calls[0]["query"] == KNOWLEDGE_QUERY
    assert reranker.calls == []
    assert decision.plan.selected_resource_ids == ("kb-hr", "kb-procurement")


def test_scope_projection_preserves_original_grant_and_selected_snapshot():
    envelope, routed, decision = _semantic_decision()
    scope = decision.to_knowledge_scope(grant=routed.grant, envelope=envelope)
    assert scope.grant is routed.grant
    assert scope.snapshot is decision.knowledge_base_snapshot
    assert tuple(source.kb_id for source in scope.sources) == decision.plan.selected_resource_ids
    assert scope.sources[0].source_id == "knowledge-main"
    assert scope.auth_session_id == envelope.actor_context.auth_session_id


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor_id", "another-actor"),
        ("auth_session_id", "another-session"),
        ("identity_version", "another-identity"),
        ("role", "admin"),
    ],
)
def test_projection_rejects_identity_mismatch(field, value):
    envelope, routed, decision = _semantic_decision()
    envelope = envelope.model_copy(
        update={
            "actor_context": envelope.actor_context.model_copy(update={field: value}),
        }
    )
    with pytest.raises(AuthorizedResourceRoutingError, match="RESOURCE_ROUTING_SCOPE_MISMATCH"):
        decision.to_knowledge_scope(grant=routed.grant, envelope=envelope)


def test_projection_rejects_another_request_even_for_same_actor_and_session():
    envelope, routed, decision = _semantic_decision()
    envelope = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={
                    "request_id": "other-request",
                    "trace_id": "other-request",
                }
            ),
        }
    )
    with pytest.raises(AuthorizedResourceRoutingError, match="RESOURCE_ROUTING_SCOPE_MISMATCH"):
        decision.to_knowledge_scope(grant=routed.grant, envelope=envelope)


@pytest.mark.parametrize(
    "field,value",
    [
        ("request_id", "other-request"),
        ("trace_id", "other-request"),
        ("scope_grant_id", "other-grant"),
        ("scope_grant_hash", "f" * 64),
    ],
)
def test_projection_rejects_selection_plan_bound_to_another_request_or_grant(field, value):
    envelope, routed, decision = _semantic_decision()
    decision = decision.model_copy(update={"plan": decision.plan.model_copy(update={field: value})})
    with pytest.raises(AuthorizedResourceRoutingError, match="RESOURCE_ROUTING_SCOPE_MISMATCH"):
        decision.to_knowledge_scope(grant=routed.grant, envelope=envelope)


def test_projection_rejects_candidate_source_rebound_to_another_parent_source():
    envelope, routed, decision = _semantic_decision()
    decision = decision.model_copy(
        update={
            "plan": decision.plan.model_copy(
                update={
                    "candidates": tuple(
                        candidate.model_copy(update={"source_id": "sales_db"})
                        for candidate in decision.plan.candidates
                    ),
                }
            )
        }
    )
    with pytest.raises(AuthorizedResourceRoutingError, match="RESOURCE_ROUTING_SCOPE_MISMATCH"):
        decision.to_knowledge_scope(grant=routed.grant, envelope=envelope)
