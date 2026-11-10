"""Unknown policy terms stay with the policy Goal, without dropping DB conditions."""

from copy import deepcopy

import pytest

from app.tests import test_goal_routing_service as routing
from app.tests.test_database_routing_delivery_integration import _setup, ORDER


def _policy_mentions(monkeypatch, *, fault=None, mode="super_admin", enabled=True):
    original = routing._Model

    def model(candidate):
        value = deepcopy(candidate)
        business, knowledge = value["goal_candidates"]
        term = "订单付款取消规则"  # The standalone query contains intervening conjunctions.
        business["entity_mentions"] = [ORDER]
        knowledge["entity_mentions"] = [term]
        knowledge["slot_candidates"] = [{"slot_type": "entity", "value": term}]
        value["entity_mentions"] = [ORDER, term]
        if fault == "unassigned":
            value["entity_mentions"].append("Unknown business company")
        elif fault == "business_entity":
            business["entity_mentions"].append("Unknown business company")
        elif fault == "business_entity_slot":
            business["slot_candidates"] = [{"slot_type": "entity", "value": "Unknown company"}]
        elif fault == "different_order":
            business["standalone_query"] = "查询订单 RD0792504250069"
        elif fault == "ambiguous_policy":
            business["standalone_query"] += term
        elif fault == "only_identifier":
            knowledge["entity_mentions"] = []
            knowledge["slot_candidates"] = []
            value["entity_mentions"] = [ORDER]
        return original(value)

    monkeypatch.setattr(routing, "_Model", model)
    return _setup(monkeypatch, mode, composite=True, composite_enabled=enabled)


@pytest.mark.parametrize("fault", [None, "only_identifier"])
def test_explicit_policy_ownership_does_not_pollute_database_entities(monkeypatch, fault):
    planned, _, _, _, _, sql, *_ = _policy_mentions(monkeypatch, fault=fault)
    assert planned.plan.disposition == "proceed"
    assert planned.grant.authorized_source_ids == ("kb_default", "sales_db")
    assert all(goal.entity_refs == () for goal in planned.plan.goals)
    assert all(
        req.subject_refs == () for goal in planned.plan.goals for req in goal.evidence_requirements
    )
    assert "KNOWLEDGE_RECORD_ENTITY_SCOPE_PARTITIONED" in planned.reason_codes
    assert not sql.calls


@pytest.mark.parametrize(
    "fault",
    [
        "unassigned",
        "business_entity",
        "business_entity_slot",
        "different_order",
        "ambiguous_policy",
    ],
)
def test_extra_database_or_unattributed_entity_still_requires_clarification(monkeypatch, fault):
    planned, _, _, _, _, sql, *_ = _policy_mentions(monkeypatch, fault=fault)
    assert planned.plan is None or planned.plan.disposition != "proceed"
    assert not sql.calls


@pytest.mark.parametrize("mode", ["database_only", "wrong_database", "unauthorized"])
def test_policy_term_preservation_never_substitutes_for_either_resource_permission(
    monkeypatch, mode
):
    planned, _, _, _, _, sql, *_ = _policy_mentions(monkeypatch, mode=mode)
    assert planned.plan is None or planned.plan.disposition != "proceed"
    assert not sql.calls


def test_disabled_composite_keeps_existing_entity_gate(monkeypatch):
    planned, _, _, _, _, sql, *_ = _policy_mentions(monkeypatch, enabled=False)
    assert planned.plan is None or planned.plan.disposition != "proceed"
    assert not sql.calls


def _select_policy(monkeypatch):
    from app.application.query_routing.query_envelope_service import QueryEnvelopeService
    from app.domain.query_routing.query_envelope import RequestedResources

    original = QueryEnvelopeService.build

    def with_server_selection(self, *args, **kwargs):
        envelope = original(self, *args, **kwargs)
        return envelope.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped",
                    knowledge_base_ids=("policy",),
                )
            }
        )

    monkeypatch.setattr(QueryEnvelopeService, "build", with_server_selection)


def test_explicit_selected_policy_does_not_replace_registered_composite_database(monkeypatch):
    _select_policy(monkeypatch)
    planned, _, _, _, _, sql, *_ = _policy_mentions(monkeypatch)
    assert planned.plan.disposition == "proceed"
    assert planned.grant.knowledge_base_ids == ("policy",)
    assert planned.grant.authorized_source_ids == ("kb_default", "sales_db")
    assert planned.grant.row_policy_refs == planned.grant.field_policy_refs == ()
    assert sql.calls == []


def test_single_record_with_selected_file_keeps_its_existing_file_lookup_binding(monkeypatch):
    _select_policy(monkeypatch)
    planned, _, _, _, _, sql, *_ = _setup(monkeypatch, "super_admin", composite=False)
    assert planned.grant.authorized_source_ids == ("kb_default",)
    assert planned.grant.knowledge_base_ids == ("policy",)
    assert sql.calls == []


def test_explicit_selected_policy_never_allows_database_without_permission(monkeypatch):
    _select_policy(monkeypatch)
    planned, _, _, _, _, sql, *_ = _policy_mentions(monkeypatch, mode="wrong_database")
    assert planned.plan is None or planned.plan.disposition != "proceed"
    assert sql.calls == []


def test_explicit_selection_with_composite_disabled_keeps_old_refusal(monkeypatch):
    _select_policy(monkeypatch)
    planned, _, _, _, _, sql, *_ = _setup(
        monkeypatch,
        "super_admin",
        composite=True,
        composite_enabled=False,
    )
    assert planned.plan is None or planned.plan.disposition != "proceed"
    assert sql.calls == []


def _registered_case(
    monkeypatch,
    *,
    business=False,
    knowledge=False,
    ambiguous=False,
    logistics=False,
    move_business=False,
    no_clause_anchor=False,
):
    from app.application.query_routing.goal_routing_service import GoalRoutingService
    from app.application.query_routing.query_envelope_service import QueryEnvelopeService
    from app.domain.agent_run.registry import EntityRegistration

    original_registries, original_model = routing._registries, routing._Model
    original_packet, original_build = routing._packet, QueryEnvelopeService.build
    original_route = GoalRoutingService.route
    captured = []
    extra_terms = (["AcmeDB"] if business else []) + (["AcmePolicy"] if knowledge else [])
    extra_terms += ["UnassignedCompany"] if ambiguous else []
    extra_terms += ["物流规则"] if logistics else []
    suffix = " " + " ".join(extra_terms)

    def original_query(query):
        if move_business:
            query = query.replace(f"查询订单 {ORDER}", f"查询 AcmeDB 公司的订单 {ORDER}")
        if no_clause_anchor:
            query = query.replace("同时", "，")
        return query + suffix

    def registries(*args, **kwargs):
        goals, registry = original_registries(*args, **kwargs)
        return goals, registry.model_copy(
            update={
                "entities": [
                    EntityRegistration(
                        entity_id=key,
                        entity_type="company",
                        canonical_name=name,
                        status="enabled",
                        source_ids={"sales_db": key},
                    )
                    for key, name in [
                        ("db-company", "AcmeDB"),
                        ("policy-company", "AcmePolicy"),
                        ("unassigned-company", "UnassignedCompany"),
                    ]
                ]
            }
        )

    def packet(query, *args, **kwargs):
        return original_packet(original_query(query), *args, **kwargs)

    def build(self, ingress, **kwargs):
        return original_build(
            self, ingress.model_copy(update={"message": original_query(ingress.message)}), **kwargs
        )

    def model(candidate):
        value = deepcopy(candidate)
        db, kb = value["goal_candidates"]
        db["entity_mentions"] = [ORDER, *(["AcmeDB"] if business else [])]
        kb["entity_mentions"] = (["AcmePolicy"] if knowledge else []) + (
            ["物流规则"] if logistics else []
        )
        db["standalone_query"] += " AcmeDB" if business else ""
        kb["standalone_query"] += " AcmePolicy" if knowledge else ""
        kb["standalone_query"] += " 物流规则" if logistics else ""
        if move_business:
            kb["standalone_query"] += " AcmeDB"
            kb["entity_mentions"].append("AcmeDB")
        value["entity_mentions"] = [
            *db["entity_mentions"],
            *kb["entity_mentions"],
            *(["UnassignedCompany"] if ambiguous else []),
        ]
        return original_model(value)

    def route(self, **kwargs):
        result = original_route(self, **kwargs)
        captured.append(result)
        return result

    monkeypatch.setattr(routing, "_registries", registries)
    monkeypatch.setattr(routing, "_packet", packet)
    monkeypatch.setattr(routing, "_Model", model)
    monkeypatch.setattr(QueryEnvelopeService, "build", build)
    monkeypatch.setattr(GoalRoutingService, "route", route)
    planned, *rest = _setup(monkeypatch, "super_admin", composite=True)
    return planned, captured[-1], rest


def test_registered_company_only_in_knowledge_cannot_block_or_filter_database(monkeypatch):
    planned, routed, _ = _registered_case(monkeypatch, knowledge=True)
    assert planned.plan.disposition == "proceed"
    assert all(goal.entity_refs == () for goal in routed.goals)
    assert routed.resolved.entity_refs == []
    assert routed.grant.authorized_entity_ids == ()
    assert "AcmePolicy" in routed.goals[1].standalone_query


@pytest.mark.parametrize("knowledge", [False, True])
def test_business_entity_is_preserved_only_for_db_and_not_silently_granted(monkeypatch, knowledge):
    planned, routed, rest = _registered_case(monkeypatch, business=True, knowledge=knowledge)
    assert routed.goals[0].entity_refs == ("db-company",)
    assert routed.goals[1].entity_refs == ()
    assert routed.goals[0].evidence_requirements[0].subject_refs == ("db-company",)
    assert routed.goals[1].evidence_requirements[0].subject_refs == ()
    assert routed.scope_intent.inferred_entity_refs == ("db-company",)
    assert routed.grant.authorized_entity_ids == ()
    # Exact SQL catalog grants do not implement an additional company filter.
    # The entity constraint must remain visible so the execution gate can deny it.
    from app.application.execution.goal_execution_resolver import GoalExecutionResolver
    from app.domain.agent_run.goal_execution_resolution import ExecutionResolutionError

    envelope, _, validator, _, sql, *_ = rest
    if planned.plan is not None:
        with pytest.raises(ExecutionResolutionError, match="SCOPE_GRANT_ENTITY_MISMATCH"):
            GoalExecutionResolver(
                validator, clock=lambda: rest[-1], knowledge_record_enabled=True
            ).resolve(
                plan=planned.plan,
                grant=planned.grant,
                envelope=envelope,
            )
    assert sql.calls == []


def test_unassigned_registered_company_remains_an_explicit_ambiguity(monkeypatch):
    planned, routed, _ = _registered_case(monkeypatch, knowledge=True, ambiguous=True)
    assert routed.status == "clarify" and routed.missing_requirements == ("entity",)
    assert planned.plan is None or planned.plan.disposition != "proceed"


def test_logistics_term_in_knowledge_does_not_change_sales_order_database_binding(monkeypatch):
    planned, routed, _ = _registered_case(monkeypatch, logistics=True)
    assert planned.plan.disposition == "proceed"
    assert routed.resolved.source_binding.binding_id == "sales_db"
    assert planned.grant.authorized_source_ids == ("kb_default", "sales_db")


def test_model_cannot_move_registered_business_company_condition_into_knowledge_goal(monkeypatch):
    planned, routed, _ = _registered_case(monkeypatch, move_business=True)
    assert routed.status == "clarify" and routed.missing_requirements == ("entity",)
    assert planned.plan is None or planned.plan.disposition != "proceed"


def test_registered_condition_without_deterministic_clause_anchor_requires_clarification(
    monkeypatch,
):
    planned, routed, _ = _registered_case(monkeypatch, knowledge=True, no_clause_anchor=True)
    assert routed.status == "clarify" and routed.missing_requirements == ("entity",)
    assert planned.plan is None or planned.plan.disposition != "proceed"
