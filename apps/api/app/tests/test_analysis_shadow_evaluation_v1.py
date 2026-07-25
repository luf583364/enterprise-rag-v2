from __future__ import annotations

import pytest

from app.application.analysis_shadow_evaluation_service import (
    AnalysisShadowEvaluationEngine,
)
from app.application.analysis_shadow_runner import AnalysisShadowRunner
from app.application.legacy_capability_projector import LegacyCapabilityProjection
from app.domain.observability.analysis_shadow import (
    AnalysisShadowDirectiveProjection,
)
from app.tests._analysis_v2_fixtures import (
    comparison_input,
    metric_envelope,
    requirement,
)
from app.tests.test_route_plan_cutover import _planned_proceed


def _record():
    subjects = ("subject-a", "subject-b")
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="a",
                subjects=("subject-a",),
                requirement_id="requirement-metric",
                metric_id="strength",
                value=10,
                unit="MPa",
            ),
            metric_envelope(
                suffix="b",
                subjects=("subject-b",),
                requirement_id="requirement-metric",
                metric_id="strength",
                value=12,
                unit="MPa",
            ),
        ),
        requirements=(requirement("requirement-metric", subjects),),
        subjects=subjects,
        dimensions=("strength",),
    )
    planned = _planned_proceed()
    comparison_goal = planned.plan.goals[0].model_copy(
        update={"goal_type": "business.comparison"}
    )
    route_plan = planned.plan.model_copy(update={"goals": (comparison_goal,)})
    return AnalysisShadowRunner().run(
        route_plan=route_plan,
        evidence=analysis_input.evidence,
        sufficiency=analysis_input.sufficiency_decision,
        legacy=LegacyCapabilityProjection(
            capability_id="descriptive_analytics",
            result_status="completed",
            dimensions=(),
            item_count=2,
            data_access_count=1,
        ),
        execution_evidence_comparison_id=None,
        observed_at=analysis_input.handoff_at,
    )


def test_evaluation_is_deterministic_and_never_claims_delivery_quality() -> None:
    source = _record()
    engine = AnalysisShadowEvaluationEngine()

    first = engine.evaluate(source)
    second = engine.evaluate(source)

    assert first == second
    assert first.evaluation_hash == second.evaluation_hash
    assert first.assessments[-1].layer == "delivery"
    assert first.assessments[-1].status == "not_evaluated"
    assert "ANALYSIS_DELIVERY_REQUIRES_HUMAN_REVIEW" in first.reason_codes


def test_routing_fallback_is_visible_but_does_not_redefine_evidence() -> None:
    source = _record().model_copy(
        update={
            "directive": AnalysisShadowDirectiveProjection(
                source="legacy_fallback",
                directive_id="analysis-directive-fallback",
                directive_hash="a" * 64,
                analysis_kind="comparison",
                subject_refs=("subject-a", "subject-b"),
                dimension_ids=("strength",),
                dimension_selectors=("explicit",),
                requested_output_shapes=("answer", "table"),
                reason_codes=("ANALYSIS_DIRECTIVE_LEGACY_FALLBACK",),
            )
        }
    )

    result = AnalysisShadowEvaluationEngine().evaluate(source)

    routing = result.assessments[0]
    assert routing.status == "limited"
    assert routing.reason_codes == ("ANALYSIS_ROUTING_LEGACY_FALLBACK",)
    assert result.metrics.requested_subject_coverage.status == "complete"


def test_missing_requested_subject_is_a_routing_failure() -> None:
    source = _record()
    source = source.model_copy(
        update={
            "directive": source.directive.model_copy(
                update={"subject_refs": ("subject-a", "subject-b", "subject-c")}
            )
        }
    )

    result = AnalysisShadowEvaluationEngine().evaluate(source)

    assert result.automatic_outcome == "blocked"
    assert "routing" in result.automatic_fault_layers
    assert result.metrics.requested_subject_coverage.status == "partial"


def test_evaluation_rejects_inconsistent_fraction() -> None:
    from app.domain.observability.analysis_shadow_evaluation import (
        AnalysisCoverageFraction,
    )

    with pytest.raises(ValueError, match="coverage status"):
        AnalysisCoverageFraction(
            numerator=1,
            denominator=2,
            status="complete",
        )
