from pydantic import ValidationError

from app.application.evidence_assembler import EvidenceIngressError
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import AggregateMetric, AggregateMetricsPayload
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests._evidence_ingress_fixtures import NOW, result


def _admission():
    envelope = result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="sales_total", value=100, unit="CNY"),),
            row_count=1,
        ),
        tool_call_id="call-1",
        node_id="node-1",
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id="snapshot-1",
        requirement_id="sales-required",
        evidence_kind="metric_observation",
    )
    return admit(envelope)


def test_new_revision_references_but_never_mutates_previous_bundle() -> None:
    admission = _admission()
    requirements = (
        EvidenceRequirementSpec(
            requirement_id="sales-required",
            evidence_kind="metric_observation",
            minimum_distinct_items=1,
        ),
    )
    service = assembler()
    revision_one = service.assemble_bundle(
        admission, requirements, built_at=NOW
    )
    original_dump = revision_one.model_dump()
    original_hash = revision_one.bundle_hash

    revision_two = service.assemble_bundle(
        admission,
        requirements,
        built_at=NOW,
        previous_bundle=revision_one,
    )

    assert revision_one.revision == 1
    assert revision_one.model_dump() == original_dump
    assert revision_one.bundle_hash == original_hash
    assert revision_two.revision == 2
    assert revision_two.bundle_id == revision_one.bundle_id
    assert revision_two.parent_bundle_ref is not None
    assert revision_two.parent_bundle_ref.artifact_hash == original_hash


def test_bundle_contract_is_frozen_and_coverage_is_closed() -> None:
    admission = _admission()
    requirement = EvidenceRequirementSpec(
        requirement_id="sales-required",
        evidence_kind="metric_observation",
        minimum_distinct_items=1,
    )
    bundle = assembler().assemble_bundle(
        admission, (requirement,), built_at=NOW
    )

    assert bundle.requirement_coverage[0].status == "covered"
    try:
        bundle.revision = 3  # type: ignore[misc]
    except (ValidationError, TypeError):
        pass
    else:  # pragma: no cover - makes immutability failure explicit
        raise AssertionError("Evidence bundle must be immutable")


def test_revision_cannot_silently_change_evidence_requirements() -> None:
    admission = _admission()
    requirement = EvidenceRequirementSpec(
        requirement_id="sales-required",
        evidence_kind="metric_observation",
        minimum_distinct_items=1,
    )
    service = assembler()
    previous = service.assemble_bundle(admission, (requirement,), built_at=NOW)
    expanded = (
        requirement,
        EvidenceRequirementSpec(
            requirement_id="orders-required",
            evidence_kind="business_record",
            minimum_distinct_items=1,
        ),
    )

    try:
        service.assemble_bundle(
            admission,
            expanded,
            built_at=NOW,
            previous_bundle=previous,
        )
    except EvidenceIngressError as exc:
        assert exc.code == "EVIDENCE_BUNDLE_CONTEXT_MISMATCH"
    else:  # pragma: no cover - makes immutable requirement scope explicit
        raise AssertionError("Bundle revision must not expand requirement scope")
