from __future__ import annotations

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.tests.test_multi_goal_route_plan_composition import _service as _multi_goal_service
from app.tests.test_multi_goal_route_plan_v3 import GOAL_IDS, _proof
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY
from app.application.analysis.analysis_directive_state_projector import (
    project_analysis_directive_state,
)
from app.application.analysis.analysis_shadow_runner import AnalysisShadowRunner
from app.application.conversation.legacy_capability_projector import LegacyCapabilityProjection
from app.application.query_routing.route_plan_analysis_directive_resolver import (
    RoutePlanAnalysisDirectiveResolver,
)
from app.application.query_routing.route_plan_service import RoutePlanService, RoutePlanningResult
from app.domain.query_routing.analysis_directive import AnalysisDirective
from app.tests._analysis_v2_fixtures import (
    attachment_input,
    comparison_input,
    metric_envelope,
    requirement,
)
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_fixtures import (
    NOW,
    _FakeGoalRouting,
    _env,
    _packet,
    _proceed,
    _validator,
)


def test_v3_document_goals_get_separate_routing_directives() -> None:
    _, grant, envelope, packet, resolved, document_decision = _proof()
    route = _multi_goal_service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=grant,
        goal_ids=GOAL_IDS,
        goal_registry=_GOAL_REGISTRY,
        document_decision=document_decision,
    )
    service = AnalysisDirectiveService()
    built = tuple(
        service.build_for_knowledge_goal_v3(route, goal.requirement_id) for goal in route.goals
    )
    assert tuple(item.directive.resolved_query for item in built) == tuple(
        goal.standalone_query for goal in route.goals
    )
    assert tuple(item.directive.goal_refs for item in built) == tuple(
        (goal.goal_id,) for goal in route.goals
    )
    assert len({item.directive.directive_hash for item in built}) == len(route.goals)
    with pytest.raises(ValueError, match="GOAL_ANALYSIS_ROUTING_UNSUPPORTED"):
        service.build_for_knowledge_goal_v3(route, "unknown-requirement")


def _monthly_sales_route_plan():
    base = _planned_proceed().plan
    goal = base.goals[0].model_copy(
        update={
            "domain": "business",
            "goal_type": "business.descriptive_analysis",
            "entity_refs": ("sales_order",),
        }
    )

    scope_intent = base.scope.scope_intent.model_copy(
        update={"time_scope": "2025-01-01/2025-01-31"}
    )

    return base.model_copy(
        update={
            "query_resolution": base.query_resolution.model_copy(
                update={"effective_query": "2025年1月销售订单数"}
            ),
            "goals": (goal,),
            "scope": base.scope.model_copy(update={"scope_intent": scope_intent}),
        }
    )


def _attachment_route_plan(
    attachment_refs: tuple[str, ...] = ("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",),
):
    base = _planned_proceed().plan
    source_requirement = base.goals[0].evidence_requirements[0]
    attachment_requirement = source_requirement.model_copy(
        update={
            "requirement_id": "requirement-attachment-full-text",
            "evidence_kind": "temporary_attachment",
            "subject_refs": attachment_refs,
        }
    )
    unrelated_requirement = source_requirement.model_copy(
        update={
            "requirement_id": "requirement-unrelated-document",
            "evidence_kind": "knowledge_excerpt",
            "subject_refs": ("knowledge-base-subject",),
        }
    )
    goal = base.goals[0].model_copy(
        update={
            "goal_type": "knowledge.attachment_full_text_analysis",
            "entity_refs": ("entity-ref-must-not-expand-attachment-scope",),
            "evidence_requirements": (
                attachment_requirement,
                unrelated_requirement,
            ),
        }
    )
    return base.model_copy(update={"goals": (goal,)})


def test_v2_sidecar_builds_only_fixed_singleton_monthly_sales_semantics() -> None:
    plan = _monthly_sales_route_plan()
    result = AnalysisDirectiveService().build_v2(plan)

    assert result.decision.outcome == "ready"
    assert result.directive is not None
    assert result.directive.resolved_query == plan.query_resolution.effective_query
    assert result.directive.time_scope == plan.scope.scope_intent.time_scope
    assert result.directive.goal_refs == (plan.goals[0].goal_id,)
    assert tuple(value.metric_id for value in result.directive.metric_refs) == (
        "sales_order_count",
    )
    assert tuple(value.dimension_id for value in result.directive.dimension_refs) == (
        "sales_month",
    )
    assert result.decision.directive_ref == result.directive.to_ref()


def test_v2_sidecar_rejects_comparison_report_and_mixed_goals_without_fallback() -> None:
    base = _monthly_sales_route_plan()
    for goal_type in ("business.comparison", "delivery.report_request"):
        goal = base.goals[0].model_copy(update={"goal_type": goal_type})
        result = AnalysisDirectiveService().build_v2(base.model_copy(update={"goals": (goal,)}))
        assert result.decision.outcome == "rejected"
        assert result.directive is None

    second = base.goals[0].model_copy(update={"goal_id": "goal-2", "ordinal": 2})
    mixed = AnalysisDirectiveService().build_v2(
        base.model_copy(update={"goals": (base.goals[0], second)})
    )
    assert mixed.decision.outcome == "rejected"
    assert mixed.directive is None


def test_route_planning_result_v2_sidecar_binds_exact_request_goals_time_and_hash() -> None:
    plan = _monthly_sales_route_plan()
    sidecar = AnalysisDirectiveService().build_v2(plan)
    result = RoutePlanningResult(
        status="planned",
        plan=plan,
        analysis_directive_decision_v2=sidecar.decision,
        analysis_directive_v2=sidecar.directive,
    )
    assert result.analysis_directive_v2 == sidecar.directive

    changed_query = plan.query_resolution.model_copy(update={"effective_query": "changed"})
    changed_time = plan.scope.scope_intent.model_copy(
        update={"time_scope": "2022-06-01/2022-06-30"}
    )
    changed_goal = plan.goals[0].model_copy(update={"goal_id": "goal-changed"})
    changed_plans = (
        plan.model_copy(update={"query_resolution": changed_query}),
        plan.model_copy(
            update={"scope": plan.scope.model_copy(update={"scope_intent": changed_time})}
        ),
        plan.model_copy(update={"goals": (changed_goal,)}),
    )
    for changed_plan in changed_plans:
        with pytest.raises(ValueError, match="request/hash binding"):
            RoutePlanningResult(
                status="planned",
                plan=changed_plan,
                analysis_directive_decision_v2=sidecar.decision,
                analysis_directive_v2=sidecar.directive,
            )


def test_routing_builds_a_deterministic_request_local_directive() -> None:
    plan = _planned_proceed().plan
    service = AnalysisDirectiveService()

    first = service.build(plan)
    second = service.build(plan)

    assert first == second
    assert first.decision.outcome == "ready"
    assert first.directive is not None
    assert first.directive.analysis_kind == "grounded_answer"
    assert first.directive.derivation == "routing_deterministic"
    assert first.decision.directive_ref == first.directive.to_ref()
    assert first.directive.directive_hash == second.directive.directive_hash


def test_non_comparison_directive_preserves_governed_subject_refs() -> None:
    planned = _planned_proceed()
    goal = planned.plan.goals[0].model_copy(update={"entity_refs": ("governed-subject-a",)})
    plan = planned.plan.model_copy(update={"goals": (goal,)})

    result = AnalysisDirectiveService().build(plan)

    assert result.decision.outcome == "ready"
    assert result.directive is not None
    assert result.directive.analysis_kind == "grounded_answer"
    assert result.directive.subject_refs == ("governed-subject-a",)


def test_public_web_goal_builds_grounded_answer_directive() -> None:
    base = _planned_proceed().plan
    goal = base.goals[0].model_copy(
        update={"domain": "web", "goal_type": "web.search", "entity_refs": ()}
    )
    plan = base.model_copy(update={"goals": (goal,)})

    result = AnalysisDirectiveService().build(plan)

    assert result.decision.outcome == "ready"
    assert result.directive is not None
    assert result.directive.analysis_kind == "grounded_answer"
    assert result.directive.goal_refs == (goal.goal_id,)
    assert result.directive.requested_output_shapes == ("answer",)


def test_attachment_goal_builds_document_directive_from_only_temporary_requirements() -> None:
    plan = _attachment_route_plan()

    result = AnalysisDirectiveService().build(plan)

    assert result.decision.outcome == "ready"
    assert result.directive is not None
    assert result.directive.analysis_kind == "document_analysis"
    assert result.directive.subject_refs == ("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",)
    assert result.directive.goal_refs == (plan.goals[0].goal_id,)
    assert result.directive.requested_output_shapes == ("answer",)


def test_targeted_attachment_goal_builds_grounded_directive_with_full_attachment_universe() -> None:
    base = _attachment_route_plan()
    plan = base.model_copy(
        update={
            "goals": (
                base.goals[0].model_copy(
                    update={"goal_type": "knowledge.attachment_targeted_question"}
                ),
            )
        }
    )

    result = AnalysisDirectiveService().build(plan)

    assert result.decision.outcome == "ready"
    assert result.directive is not None
    assert result.directive.analysis_kind == "grounded_answer"
    assert result.directive.subject_refs == ("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",)


def test_attachment_goal_without_temporary_requirement_subjects_is_rejected() -> None:
    plan = _attachment_route_plan(())

    result = AnalysisDirectiveService().build(plan)

    assert result.directive is None
    assert result.decision.outcome == "rejected"
    assert result.decision.reason_codes == ("ANALYSIS_DIRECTIVE_ATTACHMENT_SUBJECTS_MISSING",)


def test_legacy_resolver_closes_document_analysis_over_matching_attachment_evidence() -> None:
    plan = _attachment_route_plan()
    analysis_input = attachment_input()

    resolved = RoutePlanAnalysisDirectiveResolver().resolve(
        plan,
        analysis_input.evidence,
    )

    assert resolved.directive is not None
    assert resolved.directive.analysis_kind == "document_analysis"
    assert resolved.directive.subject_refs == ("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",)


def test_legacy_resolver_rejects_attachment_subject_scope_mismatch() -> None:
    plan = _attachment_route_plan(("att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",))
    analysis_input = attachment_input()

    resolved = RoutePlanAnalysisDirectiveResolver().resolve(
        plan,
        analysis_input.evidence,
    )

    assert resolved.directive is None
    assert resolved.reason_codes == ("ANALYSIS_ROUTE_ATTACHMENT_SUBJECT_SCOPE_MISMATCH",)


def test_grounded_answer_wording_does_not_predecide_delivery_shape() -> None:
    planned = _planned_proceed()
    query_resolution = planned.plan.query_resolution.model_copy(
        update={"effective_query": ("列出订单销售记录，输出成交方式、数量、销售单价和采购单价。")}
    )
    plan = planned.plan.model_copy(update={"query_resolution": query_resolution})

    result = AnalysisDirectiveService().build(plan)

    assert result.directive is not None
    assert result.directive.analysis_kind == "grounded_answer"
    assert result.directive.requested_output_shapes == ("answer",)
    assert "ANALYSIS_TABLE_OUTPUT_REQUESTED" not in result.directive.reason_codes


def test_comparison_declares_shared_available_policy_without_reading_evidence() -> None:
    planned = _planned_proceed()
    subjects = ("subject-a", "subject-b")
    goal = planned.plan.goals[0].model_copy(
        update={
            "goal_type": "business.comparison",
            "entity_refs": subjects,
        }
    )
    plan = planned.plan.model_copy(update={"goals": (goal,)})

    result = AnalysisDirectiveService().build(plan)

    assert result.decision.outcome == "ready"
    assert result.directive is not None
    assert result.directive.analysis_kind == "comparison"
    assert result.directive.subject_refs == subjects
    assert result.directive.dimension_ids == ()
    assert result.directive.dimension_requirements[0].selector == "shared_available"
    assert result.directive.comparison_spec is not None
    assert result.directive.derivation == "routing_governed_template"


def test_comparison_without_two_governed_subjects_returns_typed_clarification() -> None:
    planned = _planned_proceed()
    goal = planned.plan.goals[0].model_copy(
        update={
            "goal_type": "business.comparison",
            "entity_refs": ("subject-a",),
        }
    )
    plan = planned.plan.model_copy(update={"goals": (goal,)})

    result = AnalysisDirectiveService().build(plan)

    assert result.directive is None
    assert result.decision.outcome == "clarify"
    assert result.decision.missing_requirements == ("comparison_subjects",)


def test_route_plan_service_flag_adds_an_adjacent_artifact_without_changing_plan() -> None:
    enabled = RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        analysis_directive_enabled=True,
    ).plan(packet=_packet("governed query", "request-1"), envelope=_env("request-1"))
    disabled = RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        analysis_directive_enabled=False,
    ).plan(packet=_packet("governed query", "request-1"), envelope=_env("request-1"))
    v2_enabled = RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        analysis_directive_enabled=False,
        analysis_directive_v2_enabled=True,
    ).plan(packet=_packet("governed query", "request-1"), envelope=_env("request-1"))

    assert enabled.plan == disabled.plan
    assert v2_enabled.plan == disabled.plan
    assert enabled.analysis_directive is not None
    assert enabled.analysis_directive_decision is not None
    assert enabled.analysis_directive_decision_v2 is None
    assert enabled.analysis_directive_v2 is None
    assert disabled.analysis_directive is None
    assert disabled.analysis_directive_decision is None
    assert disabled.analysis_directive_decision_v2 is None
    assert disabled.analysis_directive_v2 is None
    assert v2_enabled.analysis_directive is None
    assert v2_enabled.analysis_directive_decision is None
    assert v2_enabled.analysis_directive_decision_v2 is not None
    assert v2_enabled.analysis_directive_decision_v2.outcome == "rejected"
    assert v2_enabled.analysis_directive_v2 is None


def test_route_plan_service_explicit_v2_flag_can_emit_ready_sales_sidecar() -> None:
    routed = _proceed()
    time_scope = "2025-01-01/2025-01-31"
    requirement = (
        routed.goals[0]
        .evidence_requirements[0]
        .model_copy(update={"evidence_kind": "aggregate_metric", "time_scope": time_scope})
    )
    goal = routed.goals[0].model_copy(
        update={
            "domain": "business",
            "goal_type": "business.descriptive_analysis",
            "entity_refs": ("sales_order",),
            "resolved_slot_refs": (f"slot:time_scope:{time_scope}",),
            "evidence_requirements": (requirement,),
        }
    )
    grant = routed.grant.model_copy(
        update={
            "workspace": "business",
            "requested_goal_types": ("business.descriptive_analysis",),
            "authorized_goal_types": ("business.descriptive_analysis",),
            "authorized_capability_ids": ("descriptive_analytics",),
            "authorized_source_ids": ("or-sales-operational",),
            "row_policy_refs": ("row-policy:p0-sales",),
            "field_policy_refs": ("field-policy:p0-sales",),
        }
    )
    business = routed.model_copy(
        update={
            "goals": (goal,),
            "grant": grant,
            "scope_intent": routed.scope_intent.model_copy(update={"time_scope": time_scope}),
        }
    )
    result = RoutePlanService(
        goal_routing=_FakeGoalRouting(business),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        analysis_directive_v2_enabled=True,
    ).plan(packet=_packet("2025年1月销售订单数", "request-1"), envelope=_env("request-1"))

    assert result.analysis_directive is None
    assert result.analysis_directive_decision is None
    assert result.analysis_directive_decision_v2 is not None
    assert result.analysis_directive_decision_v2.outcome == "ready"
    assert result.analysis_directive_v2 is not None
    assert result.analysis_directive_v2.time_scope == time_scope


def test_state_projection_contains_only_ref_hash_counts_and_reasons() -> None:
    directive = AnalysisDirective(
        directive_id="analysis-directive-safe",
        analysis_kind="grounded_answer",
        resolved_query="sensitive request text",
        reason_codes=("ANALYSIS_DIRECTIVE_ROUTING_READY",),
    )
    plan = _planned_proceed().plan
    built = AnalysisDirectiveService().build(plan)
    decision = built.decision.model_copy(update={"directive_ref": directive.to_ref()})

    projection = project_analysis_directive_state(decision, directive)
    payload = projection.model_dump_json()

    assert projection.directive_ref == directive.directive_id
    assert projection.directive_hash == directive.directive_hash
    assert "sensitive request text" not in payload
    assert "resolved_query" not in payload


def test_shadow_consumes_formal_routing_policy_and_finds_only_shared_dimensions() -> None:
    subjects = ("subject-a", "subject-b")
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="a-strength",
                subjects=("subject-a",),
                requirement_id="requirement-a",
                metric_id="strength",
                value=10,
                unit="MPa",
            ),
            metric_envelope(
                suffix="b-strength",
                subjects=("subject-b",),
                requirement_id="requirement-b",
                metric_id="strength",
                value=12,
                unit="MPa",
            ),
            metric_envelope(
                suffix="a-only",
                subjects=("subject-a",),
                requirement_id="requirement-a",
                metric_id="subject_a_only",
                value=99,
            ),
        ),
        requirements=(
            requirement("requirement-a", ("subject-a",)),
            requirement("requirement-b", ("subject-b",)),
        ),
        subjects=subjects,
    )
    planned = _planned_proceed()
    comparison_goal = planned.plan.goals[0].model_copy(
        update={
            "goal_type": "business.comparison",
            "entity_refs": subjects,
        }
    )
    route_plan = planned.plan.model_copy(update={"goals": (comparison_goal,)})
    routing = AnalysisDirectiveService().build(route_plan)
    assert routing.directive is not None

    record = AnalysisShadowRunner().run(
        route_plan=route_plan,
        evidence=analysis_input.evidence,
        sufficiency=analysis_input.sufficiency_decision,
        legacy=LegacyCapabilityProjection(
            capability_id="descriptive_analytics",
            result_status="completed",
            dimensions=(),
            item_count=3,
            data_access_count=1,
        ),
        analysis_directive=routing.directive,
        analysis_directive_decision=routing.decision,
        execution_evidence_comparison_id=None,
        observed_at=analysis_input.handoff_at,
    )

    assert record.directive.source == "routing"
    assert record.directive.dimension_selectors == ("shared_available",)
    assert record.shadow.snapshot is not None
    assert record.shadow.snapshot.comparison_matrices[0].dimension_ids == ("strength",)
