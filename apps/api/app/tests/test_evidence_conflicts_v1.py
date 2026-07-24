from app.domain.agent_run.execution_result import AggregateMetric, AggregateMetricsPayload
from app.domain.evidence.conflicts import detect_evidence_conflicts
from app.domain.evidence.deduplication import deduplicate_evidence
from app.tests._evidence_bundle_fixtures import admit
from app.tests._evidence_ingress_fixtures import result


def _metric_envelope(
    *,
    call: str,
    node: str,
    value: int,
    unit: str = "CNY",
    source_id: str = "snapshot-sales",
):
    return result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="sales_total", value=value, unit=unit),),
            row_count=10,
        ),
        tool_call_id=call,
        node_id=node,
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id=source_id,
        requirement_id="sales-required",
        evidence_kind="metric_observation",
        subject_refs=("company-1",),
    )


def test_comparable_metric_disagreement_is_an_explicit_conflict() -> None:
    admission = admit(
        _metric_envelope(call="call-1", node="node-1", value=100),
        _metric_envelope(call="call-2", node="node-2", value=120),
    )
    retained = deduplicate_evidence(admission.items).retained_items

    result_value = detect_evidence_conflicts(retained)

    assert len(result_value.conflicts) == 1
    assert result_value.conflicts[0].comparison_kind == "metric_observation"
    assert set(result_value.conflicts[0].item_ids) == {
        item.evidence_id for item in retained
    }


def test_different_units_are_incomparable_not_a_false_conflict() -> None:
    admission = admit(
        _metric_envelope(call="call-1", node="node-1", value=100, unit="CNY"),
        _metric_envelope(call="call-2", node="node-2", value=120, unit="order"),
    )

    result_value = detect_evidence_conflicts(admission.items)

    assert result_value.conflicts == ()


def test_different_source_versions_are_incomparable_not_a_false_conflict() -> None:
    admission = admit(
        _metric_envelope(
            call="call-1",
            node="node-1",
            value=100,
            source_id="snapshot-primary",
        ),
        _metric_envelope(
            call="call-2",
            node="node-2",
            value=120,
            source_id="snapshot-secondary",
        ),
    )

    result_value = detect_evidence_conflicts(admission.items)

    assert result_value.conflicts == ()
