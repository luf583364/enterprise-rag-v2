import pytest

from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    DocumentExcerpt,
    DocumentExcerptsPayload,
    Freshness,
)
from app.domain.evidence.conflicts import detect_evidence_conflicts
from app.domain.evidence.coverage import calculate_requirement_coverage, coverage_from_admitted_ids
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.evidence.deduplication import deduplicate_evidence
from app.tests._evidence_bundle_fixtures import admit
from app.tests._evidence_ingress_fixtures import result


def _metric(
    *, call: str, node: str, value: int, requirement_id="sales-required", subject="company-1"
):
    return result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="sales_total", value=value, unit="CNY"),),
            row_count=1,
        ),
        tool_call_id=call,
        node_id=node,
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id="snapshot-sales",
        requirement_id=requirement_id,
        evidence_kind="metric_observation",
        subject_refs=(subject,),
    )


def test_duplicate_items_do_not_satisfy_a_two_item_requirement() -> None:
    admission = admit(
        _metric(call="call-1", node="node-1", value=100),
        _metric(call="call-2", node="node-2", value=100),
    )
    retained = deduplicate_evidence(admission.items).retained_items
    requirement = EvidenceRequirementSpec(
        requirement_id="sales-required",
        evidence_kind="metric_observation",
        subject_refs=("company-1",),
        minimum_distinct_items=2,
    )

    coverage = calculate_requirement_coverage((requirement,), retained, ())

    assert coverage.coverage[0].status == "insufficient"
    assert len(coverage.coverage[0].qualified_item_ids) == 1


def test_conflict_and_missing_requirement_are_never_reported_covered() -> None:
    admission = admit(
        _metric(call="call-1", node="node-1", value=100),
        _metric(call="call-2", node="node-2", value=120),
    )
    retained = deduplicate_evidence(admission.items).retained_items
    conflicts = detect_evidence_conflicts(retained).conflicts
    requirements = (
        EvidenceRequirementSpec(
            requirement_id="sales-required",
            evidence_kind="metric_observation",
            subject_refs=("company-1",),
            minimum_distinct_items=1,
        ),
        EvidenceRequirementSpec(
            requirement_id="not-returned",
            evidence_kind="business_record",
            minimum_distinct_items=1,
        ),
    )

    coverage = calculate_requirement_coverage(requirements, retained, conflicts)
    by_id = {item.requirement_id: item for item in coverage.coverage}

    assert by_id["sales-required"].status == "conflicted"
    assert by_id["sales-required"].conflict_ids
    assert by_id["not-returned"].status == "missing"


def test_unknown_document_freshness_is_limited_not_covered() -> None:
    envelope = result(
        payload=DocumentExcerptsPayload(
            excerpts=(
                DocumentExcerpt(
                    excerpt_id="excerpt-1",
                    source_type="chunk",
                    text="source date is unavailable",
                    knowledge_base_id="kb-default",
                    file_id="file-1",
                ),
            ),
        ),
        tool_call_id="call-rag",
        node_id="node-rag",
        capability_id="knowledge_search",
        source_kind="knowledge_document",
        source_id="kb-default",
        requirement_id="document-required",
        evidence_kind="document_support",
        freshness=Freshness(status="unknown", reason_code="DOCUMENT_DATE_UNKNOWN"),
    )
    admission = admit(envelope)
    requirement = EvidenceRequirementSpec(
        requirement_id="document-required",
        evidence_kind="document_support",
        minimum_distinct_items=1,
    )

    coverage = calculate_requirement_coverage((requirement,), admission.items, ())

    assert coverage.coverage[0].status == "limited"
    assert coverage.coverage[0].qualified_item_ids == ()
    assert coverage.coverage[0].limited_item_ids


def test_subject_mismatch_is_recorded_but_does_not_cover_requirement() -> None:
    admission = admit(_metric(call="call-1", node="node-1", value=100))
    requirement = EvidenceRequirementSpec(
        requirement_id="sales-required",
        evidence_kind="metric_observation",
        subject_refs=("company-2",),
        minimum_distinct_items=1,
    )

    coverage = calculate_requirement_coverage((requirement,), admission.items, ())

    assert coverage.coverage[0].status == "missing"
    assert coverage.coverage[0].matching_item_ids == ()
    assert coverage.coverage[0].mismatched_item_ids


@pytest.mark.parametrize(
    "status,qualified,limited,conflicts,reason",
    [
        ("covered", ("e2", "e1"), (), (), "REQUIREMENT_COVERED"),
        ("insufficient", ("e1",), (), (), "REQUIREMENT_DISTINCT_ITEM_COUNT_NOT_MET"),
        ("limited", ("e1",), ("e2",), (), "REQUIREMENT_ONLY_PARTIALLY_USABLE"),
        ("conflicted", ("e1", "e2"), (), ("conflict1",), "REQUIREMENT_HAS_UNRESOLVED_CONFLICT"),
        ("missing", (), (), (), "REQUIREMENT_HAS_NO_MATCHING_ADMITTED_EVIDENCE"),
    ],
)
def test_shared_counting_preserves_existing_status_reason_and_fingerprint(
    status, qualified, limited, conflicts, reason
):
    req = EvidenceRequirementSpec(
        requirement_id="req", evidence_kind="document_support", minimum_distinct_items=2
    )
    matching = qualified + limited
    result = coverage_from_admitted_ids(
        req,
        matching=matching,
        qualified=qualified,
        limited=limited,
        mismatched=("wrong-subject",),
        conflicts=conflicts,
    )
    fingerprint = canonical_sha256(
        {
            "requirement": req.model_dump(mode="json"),
            "matching": tuple(sorted(matching)),
            "qualified": tuple(sorted(qualified)),
            "limited": tuple(sorted(limited)),
            "mismatched": ("wrong-subject",),
            "conflicts": conflicts,
            "status": status,
        }
    )
    assert result.status == status and result.reason_codes == (reason,)
    assert result.coverage_id == f"coverage-{fingerprint[:24]}"
    assert result.matching_item_ids == tuple(sorted(matching))


@pytest.mark.parametrize(
    "change",
    [
        {"qualified": ("e1", "e1")},
        {"limited": ("e1",)},
        {"matching": ()},
        {"qualified": ()},
        {"mismatched": ("e1",)},
        {"conflicts": ("c1", "c1")},
    ],
)
def test_shared_counting_rejects_duplicate_or_unclosed_partitions(change):
    req = EvidenceRequirementSpec(
        requirement_id="req", evidence_kind="document_support", minimum_distinct_items=2
    )
    args = dict(matching=("e1",), qualified=("e1",), limited=(), mismatched=(), conflicts=())
    with pytest.raises(ValueError, match="EVIDENCE_COVERAGE_PARTITION_INVALID"):
        coverage_from_admitted_ids(req, **{**args, **change})


@pytest.mark.parametrize("count", [8, 10])
def test_many_same_kind_requirements_cannot_borrow_another_subjects_evidence(count):
    admission = admit(
        *(
            _metric(
                call=f"call-{i}",
                node=f"node-{i}",
                value=100,
                requirement_id=f"req-{i}",
                subject=f"company-{i}",
            )
            for i in range(count - 1)
        )
    )
    retained = deduplicate_evidence(admission.items).retained_items
    requirements = tuple(
        EvidenceRequirementSpec(
            requirement_id=f"req-{i}",
            evidence_kind="metric_observation",
            subject_refs=(f"company-{i}",),
            minimum_distinct_items=1,
        )
        for i in range(count)
    )
    output = calculate_requirement_coverage(requirements, retained, ())
    by_req = {c.requirement_id: c for c in output.coverage}
    assert by_req[f"req-{count - 1}"].status == "missing"
    for i in range(count - 1):
        assert by_req[f"req-{i}"].status == "covered"
        assert len(by_req[f"req-{i}"].qualified_item_ids) == 1
    assert len({ref for c in output.coverage for ref in c.qualified_item_ids}) == count - 1
