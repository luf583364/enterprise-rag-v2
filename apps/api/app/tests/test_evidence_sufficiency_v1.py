from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import AggregateMetric, AggregateMetricsPayload
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
    calculate_evidence_gain,
)
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests._evidence_ingress_fixtures import NOW, result


def _bundle(*, include_missing: bool = False):
    envelope = result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="sales_total", value=100, unit="CNY"),),
            row_count=1,
        ),
        tool_call_id="call-sales",
        node_id="analytics",
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id="snapshot-sales",
        requirement_id="sales-required",
        evidence_kind="metric_observation",
    )
    requirements = [
        EvidenceRequirementSpec(
            requirement_id="sales-required",
            evidence_kind="metric_observation",
            minimum_distinct_items=1,
        )
    ]
    if include_missing:
        requirements.append(
            EvidenceRequirementSpec(
                requirement_id="orders-required",
                evidence_kind="business_record",
                minimum_distinct_items=1,
            )
        )
    service = assembler()
    admission = admit(envelope)
    return service, admission, service.assemble_bundle(admission, tuple(requirements), built_at=NOW)


def _context(bundle, **updates):
    values = {
        "expected_bundle_ref": {
            "artifact_id": bundle.bundle_id,
            "revision": bundle.revision,
            "artifact_hash": bundle.bundle_hash,
        },
        "request_ref": bundle.request_ref,
        "plan_ref": bundle.plan_ref,
        "scope_grant_ref": bundle.scope_grant_ref,
        "runtime_ref": bundle.runtime_ref,
        "assessed_at": NOW,
        "delta_attempts_used": 0,
        "remaining_calls": 1,
        "remaining_elapsed_ms": 500,
    }
    values.update(updates)
    return SufficiencyEvaluationContext(**values)


def test_sufficient_bundle_continues_to_analysis() -> None:
    _, _, bundle = _bundle()

    decision = EvidenceSufficiencyJudge().judge(bundle, _context(bundle))

    assert decision.outcome == "sufficient"
    assert decision.next_action.action == "continue_to_analysis"
    assert decision.unresolved_requirement_ids == ()


def test_missing_evidence_requests_one_bounded_delta() -> None:
    _, _, bundle = _bundle(include_missing=True)

    decision = EvidenceSufficiencyJudge().judge(bundle, _context(bundle))

    assert decision.outcome == "delta_required"
    assert decision.next_action.action == "request_bounded_delta"
    assert decision.unresolved_requirement_ids == ("orders-required",)


def test_scope_or_bundle_mismatch_is_refused_not_replanned() -> None:
    _, _, bundle = _bundle(include_missing=True)
    mismatched_request = bundle.request_ref.model_copy(update={"actor_id": "other-user"})

    decision = EvidenceSufficiencyJudge().judge(
        bundle,
        _context(bundle, request_ref=mismatched_request),
    )

    assert decision.outcome == "refused"
    assert decision.next_action.action == "refuse"
    assert "EVIDENCE_REQUEST_SCOPE_MISMATCH" in decision.reason_codes


def test_delta_without_material_evidence_gain_stops_with_limitations() -> None:
    service, admission, previous = _bundle(include_missing=True)
    current = service.assemble_bundle(
        admission,
        previous.requirements,
        built_at=NOW,
        previous_bundle=previous,
    )
    gain = calculate_evidence_gain(previous, current)

    decision = EvidenceSufficiencyJudge().judge(
        current,
        _context(
            current,
            delta_attempts_used=1,
            remaining_calls=0,
            remaining_elapsed_ms=0,
            evidence_gain=gain,
        ),
    )

    assert gain.has_gain is False
    assert decision.outcome == "stop_with_limitations"
    assert decision.reason_codes == ("DELTA_PRODUCED_NO_EVIDENCE_GAIN",)
    assert decision.next_action.action == "continue_to_analysis_limited"


def test_new_call_identity_for_the_same_fact_is_not_evidence_gain() -> None:
    service, _, previous = _bundle(include_missing=True)
    repeated = result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="sales_total", value=100, unit="CNY"),),
            row_count=1,
        ),
        tool_call_id="call-sales-repeated",
        node_id="analytics",
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id="snapshot-sales",
        requirement_id="sales-required",
        evidence_kind="metric_observation",
    )
    admission = admit(repeated)
    assert admission.items[0].evidence_id != previous.items[0].evidence_id
    current = service.assemble_bundle(
        admission,
        previous.requirements,
        built_at=NOW,
        previous_bundle=previous,
    )
    gain = calculate_evidence_gain(previous, current)
    decision = EvidenceSufficiencyJudge().judge(
        current,
        _context(
            current,
            delta_attempts_used=1,
            remaining_calls=1,
            remaining_elapsed_ms=500,
            evidence_gain=gain,
        ),
    )
    assert current.items == previous.items
    assert not gain.has_gain
    assert decision.reason_codes == ("DELTA_PRODUCED_NO_EVIDENCE_GAIN",)
