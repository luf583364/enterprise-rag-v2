from __future__ import annotations

from app.application.analysis_directive_service import AnalysisDirectiveService
from app.application.analysis_directive_state_projector import (
    project_analysis_directive_state,
)
from app.application.analysis_shadow_runner import AnalysisShadowRunner
from app.application.legacy_capability_projector import LegacyCapabilityProjection
from app.application.route_plan_service import RoutePlanService
from app.domain.query_routing.analysis_directive import AnalysisDirective
from app.tests._analysis_v2_fixtures import (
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

    assert enabled.plan == disabled.plan
    assert enabled.analysis_directive is not None
    assert enabled.analysis_directive_decision is not None
    assert disabled.analysis_directive is None
    assert disabled.analysis_directive_decision is None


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
