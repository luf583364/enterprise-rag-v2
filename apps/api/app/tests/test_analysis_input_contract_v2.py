from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_input_v2 import (
    AnalysisInputConflictV2,
    AnalysisInputV2,
    _require_metric_analysis_eligibility,
)
from app.domain.agent_run.evidence_v2 import (
    BoundedEvidenceDeltaV2,
    EvidenceSufficiencyDecisionV2,
)
from app.domain.agent_run.state import NextAction
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.metric_registry import (
    CARRIER_FREIGHT_RAW_V1,
    FULFILLMENT_RATIO_V1,
    LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
    LOCKED_SALES_AMOUNT_TOTAL_V1,
    SALES_ACTUAL_PAYABLE_TOTAL_V1,
    SALES_AMOUNT_TOTAL_V1,
    SALES_QUANTITY_TOTAL_V1,
    SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
)
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveV2,
    DimensionRefV2,
    FilterPolicyRefV2,
    MetricRefV2,
    TimeRoleRefV2,
)
from app.tests.test_evidence_bundle_contract_v2 import _bundle as _base_bundle
from app.tests.test_execution_result_contract_v2 import _directive as _base_directive

HANDOFF_AT = datetime(2026, 8, 21, 9, 2, tzinfo=UTC)


@pytest.mark.parametrize(
    "definition",
    (
        SALES_AMOUNT_TOTAL_V1,
        SALES_ACTUAL_PAYABLE_TOTAL_V1,
        LOCKED_SALES_AMOUNT_TOTAL_V1,
        LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
    ),
)
def test_owner_approved_amount_metric_can_enter_only_limited_analysis(definition) -> None:
    limitations = {SOURCE_CURRENCY_UNCONFIRMED_LIMITATION}

    _require_metric_analysis_eligibility(
        definition,
        handoff_mode="limited",
        sufficiency_outcome="stop_with_limitations",
        upstream_limitations=limitations,
        analysis_limitations=limitations,
    )


@pytest.mark.parametrize(
    "definition",
    (SALES_QUANTITY_TOTAL_V1, CARRIER_FREIGHT_RAW_V1, FULFILLMENT_RATIO_V1),
)
def test_disabled_quantity_freight_and_fulfillment_metrics_stay_rejected(definition) -> None:
    with pytest.raises(ValueError, match="cannot enter Analysis"):
        _require_metric_analysis_eligibility(
            definition,
            handoff_mode="limited",
            sufficiency_outcome="stop_with_limitations",
            upstream_limitations=set(definition.limitation_codes),
            analysis_limitations=set(definition.limitation_codes),
        )


@pytest.mark.parametrize(
    ("handoff_mode", "outcome", "upstream", "limitations"),
    (
        (
            "full",
            "stop_with_limitations",
            {SOURCE_CURRENCY_UNCONFIRMED_LIMITATION},
            {SOURCE_CURRENCY_UNCONFIRMED_LIMITATION},
        ),
        (
            "limited",
            "sufficient",
            {SOURCE_CURRENCY_UNCONFIRMED_LIMITATION},
            {SOURCE_CURRENCY_UNCONFIRMED_LIMITATION},
        ),
        ("limited", "stop_with_limitations", set(), {SOURCE_CURRENCY_UNCONFIRMED_LIMITATION}),
        ("limited", "stop_with_limitations", {SOURCE_CURRENCY_UNCONFIRMED_LIMITATION}, set()),
    ),
)
def test_unconfirmed_amount_metric_rejects_nonlimited_or_missing_limitation_closure(
    handoff_mode: str,
    outcome: str,
    upstream: set[str],
    limitations: set[str],
) -> None:
    with pytest.raises(ValueError, match="owner-approved limited handoff"):
        _require_metric_analysis_eligibility(
            SALES_AMOUNT_TOTAL_V1,
            handoff_mode=handoff_mode,
            sufficiency_outcome=outcome,
            upstream_limitations=upstream,
            analysis_limitations=limitations,
        )


def _legacy_directive(**updates: object) -> AnalysisDirectiveV2:
    values: dict[str, object] = {
        "directive_id": "directive-sales-monthly",
        "analysis_kind": "descriptive_analysis",
        "resolved_query": "按月分析有效销售订单金额",
        "goal_refs": ("business.descriptive_analysis",),
        "subject_refs": ("sales-order",),
        "metric_refs": (
            MetricRefV2(
                metric_id="sales_amount_total",
                definition_version="sales_amount_total.v1",
            ),
        ),
        "dimension_refs": (DimensionRefV2(dimension_id="month", definition_version="month.v1"),),
        "time_scope": "2022-06-01/2022-06-30",
        "time_role_ref": TimeRoleRefV2(
            time_role_id="sales_order_period",
            definition_version="sales_order_period.v1",
        ),
        "filter_policy_refs": (
            FilterPolicyRefV2(
                filter_policy_id="sales_order_metric_validity.v1",
                definition_version="sales_order_metric_validity.v1",
            ),
        ),
        "semantic_registry_version": "sales-logistics-semantics.v1",
        "requested_output_shapes": ("answer", "table", "chart"),
    }
    values.update(updates)
    return AnalysisDirectiveV2.model_validate(values)


def _directive(**updates: object) -> AnalysisDirectiveV2:
    values: dict[str, object] = _base_directive().model_dump()
    values.update(updates)
    return AnalysisDirectiveV2.model_validate(values)


def _bundle(directive: AnalysisDirectiveV2 | None = None):
    directive = directive or _directive()
    base = _base_bundle()
    return type(base).model_validate({**base.model_dump(), "directive_ref": directive.to_ref()})


def _decision(bundle) -> EvidenceSufficiencyDecisionV2:
    return EvidenceSufficiencyDecisionV2.from_bundle(
        decision_id="decision-limited",
        bundle=bundle,
        outcome="stop_with_limitations",
        unresolved_requirement_ids=("sales-total-required",),
        reason_codes=("PARTIAL_EVIDENCE",),
        next_action=NextAction(
            action="continue_to_analysis_limited",
            reason_code="PARTIAL_EVIDENCE",
            target_ref=bundle.bundle_id,
        ),
        assessed_at=datetime(2026, 8, 21, 9, 1, tzinfo=UTC),
    )


def _values(
    *,
    directive: AnalysisDirectiveV2 | None = None,
    bundle=None,
    decision: EvidenceSufficiencyDecisionV2 | None = None,
    **updates: object,
) -> dict[str, object]:
    directive = directive or _directive()
    bundle = bundle or _bundle(directive)
    decision = decision or _decision(bundle)
    values: dict[str, object] = {
        "analysis_input_id": "analysis-input-sales-monthly",
        "request_ref": bundle.request_ref,
        "plan_ref": bundle.plan_ref,
        "scope_grant_ref": bundle.scope_grant_ref,
        "runtime_lineage_ref": bundle.runtime_lineage_ref,
        "directive_ref": directive.to_ref(),
        "directive": directive,
        "evidence_bundle_ref": bundle.to_ref(),
        "evidence": bundle,
        "sufficiency_decision_ref": VersionedArtifactRefV1(
            artifact_id=decision.decision_id,
            artifact_schema_version=decision.schema_version,
            revision=1,
            artifact_hash=decision.decision_hash,
        ),
        "sufficiency_decision": decision,
        "handoff_mode": "limited",
        "limitations": ("PARTIAL_EVIDENCE",),
        "budget": AnalysisBudget(
            max_claims=16,
            max_comparison_cells=128,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        ),
        "handoff_at": HANDOFF_AT,
    }
    values.update(updates)
    return values


def test_analysis_input_v2_round_trip_hash_and_typed_refs_are_closed() -> None:
    analysis_input = AnalysisInputV2.create(**_values())
    restored = AnalysisInputV2.model_validate(analysis_input.model_dump(mode="json"))

    assert restored == analysis_input
    assert restored.to_ref().artifact_schema_version == "analysis-input.v2"
    assert restored.to_ref().artifact_hash == restored.content_hash
    assert restored.analysis_input_hash
    assert restored.directive_ref == restored.directive.to_ref()
    assert restored.evidence_bundle_ref == restored.evidence.to_ref()


@pytest.mark.parametrize("outcome", ["delta_required", "refused"])
def test_delta_or_refused_sufficiency_cannot_enter_analysis(outcome: str) -> None:
    values = _values()
    bundle = values["evidence"]
    if outcome == "delta_required":
        delta = BoundedEvidenceDeltaV2(
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_lineage_ref=bundle.runtime_lineage_ref,
            directive_ref=bundle.directive_ref,
            unresolved_requirement_ids=("sales-total-required",),
            max_calls=1,
            max_elapsed_ms=500,
        )
        decision = EvidenceSufficiencyDecisionV2.from_bundle(
            decision_id="decision-delta",
            bundle=bundle,
            outcome="delta_required",
            unresolved_requirement_ids=("sales-total-required",),
            reason_codes=("BOUNDED_DELTA_REQUIRED",),
            next_action=NextAction(
                action="request_bounded_delta",
                reason_code="BOUNDED_DELTA_REQUIRED",
            ),
            bounded_delta=delta,
            assessed_at=datetime(2026, 8, 21, 9, 1, tzinfo=UTC),
        )
    else:
        decision = EvidenceSufficiencyDecisionV2.from_bundle(
            decision_id="decision-refused",
            bundle=bundle,
            outcome="refused",
            unresolved_requirement_ids=(),
            reason_codes=("EVIDENCE_REFUSED",),
            next_action=NextAction(action="refuse", reason_code="EVIDENCE_REFUSED"),
            assessed_at=datetime(2026, 8, 21, 9, 1, tzinfo=UTC),
        )
    values["sufficiency_decision"] = decision
    values["sufficiency_decision_ref"] = VersionedArtifactRefV1(
        artifact_id=decision.decision_id,
        artifact_schema_version=decision.schema_version,
        revision=1,
        artifact_hash=decision.decision_hash,
    )

    with pytest.raises(ValidationError, match="cannot enter Analysis"):
        AnalysisInputV2.create(**values)


def test_request_plan_scope_and_runtime_must_match_bundle_and_decision() -> None:
    values = _values()
    values["request_ref"] = values["request_ref"].model_copy(update={"actor_id": "other"})

    with pytest.raises(ValidationError, match="request ref mismatch"):
        AnalysisInputV2.create(**values)


@pytest.mark.parametrize(
    ("directive_update", "message"),
    [
        (
            {"metric_refs": (MetricRefV2(metric_id="another_metric", definition_version="v1"),)},
            "metric/version closure",
        ),
        (
            {
                "dimension_refs": (
                    DimensionRefV2(dimension_id="quarter", definition_version="quarter.v1"),
                )
            },
            "dimension closure",
        ),
        (
            {
                "time_role_ref": TimeRoleRefV2(
                    time_role_id="another_time",
                    definition_version="v1",
                )
            },
            "time-role closure",
        ),
        (
            {
                "filter_policy_refs": (
                    FilterPolicyRefV2(
                        filter_policy_id="another_filter",
                        definition_version="v1",
                    ),
                )
            },
            "filter-policy closure",
        ),
    ],
)
def test_semantic_closure_mismatch_fails_closed(
    directive_update: dict[str, object],
    message: str,
) -> None:
    directive = _directive(**directive_update)
    bundle = _bundle()
    decision = _decision(bundle)

    with pytest.raises(ValidationError, match="Directive"):
        AnalysisInputV2.create(**_values(directive=directive, bundle=bundle, decision=decision))


def test_limited_handoff_must_preserve_all_upstream_limitations() -> None:
    with pytest.raises(ValidationError, match="preserve all upstream limitations"):
        AnalysisInputV2.create(**_values(limitations=("SOME_OTHER_LIMIT",)))


def test_conflicts_are_preserved_and_must_resolve_inside_bundle() -> None:
    valid = AnalysisInputConflictV2(
        conflict_id="conflict-currency-semantics",
        requirement_id="sales-total-required",
        evidence_ids=("evidence-sales-total",),
        reason_code="CURRENCY_SEMANTICS_CONFLICT",
    )
    analysis_input = AnalysisInputV2.create(**_values(conflicts=(valid,)))
    assert analysis_input.conflicts == (valid,)

    dangling = valid.model_copy(update={"evidence_ids": ("missing-evidence",)})
    with pytest.raises(ValidationError, match="Evidence refs do not resolve"):
        AnalysisInputV2.create(**_values(conflicts=(dangling,)))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("executor", "oracle"),
        ("tool", "business_query"),
        ("query_spec", {"query_id": "sales"}),
        ("sql", "SELECT TOTALAMOUNT FROM OR_ORDER"),
        ("claim", "sales are good"),
        ("calculation_lineage", {"formula": "x"}),
    ],
)
def test_analysis_input_forbids_execution_and_analysis_output_fields(
    field: str,
    value: object,
) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        AnalysisInputV2.create(**_values(**{field: value}))


def test_content_hash_tampering_is_rejected() -> None:
    analysis_input = AnalysisInputV2.create(**_values())
    payload = analysis_input.model_dump(mode="json")
    payload["content_hash"] = "0" * 64

    with pytest.raises(ValidationError, match="content hash mismatch"):
        AnalysisInputV2.model_validate(payload)
