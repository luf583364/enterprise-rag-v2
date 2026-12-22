"""Evidence refusal is a valid diagnostic result, even without a coverage row."""

import pytest

from app.domain.agent_run.evidence import RequirementCoverage
from app.domain.evidence.goal_governance import (
    GoalDocumentGovernanceV1,
    GoalDocumentGovernanceV2,
    GoalGovernedDocumentRefV1,
    GoalSubjectCoverageV2,
    _subject_requirement_id,
)
from app.domain.observability.operation_result_projection import goal_evidence
from app.domain.observability.operation_snapshot import OperationStageV1
from app.domain.observability.sink import observation_scope, observe_result
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.tests.test_required_conversation_recording import observer


def subject(name, covered):
    ids = ("item",) if covered else ()
    return GoalSubjectCoverageV2(
        goal_id="goal",
        subject_id=name,
        requirement_id="private-parent",
        coverage=RequirementCoverage(
            coverage_id=f"coverage-{name}",
            requirement_id=_subject_requirement_id("private-parent", name),
            status="covered" if covered else "missing",
            required_distinct_items=1,
            matching_item_ids=ids,
            qualified_item_ids=ids,
            reason_codes=("REQUIREMENT_COVERED" if covered else "REQUIREMENT_MISSING",),
        ),
    )


@pytest.mark.parametrize(
    "subjects,unresolved,expected",
    [
        ((), ("unmapped",), (1, 0)),
        ((subject("a", False),), ("private-parent",), (1, 0)),
        ((subject("a", True), subject("b", False)), ("private-parent", "unmapped"), (2, 0)),
        ((subject("a", True), subject("b", True)), (), (1, 1)),
    ],
)
def test_required_recording_counts_distinct_parent_requirements(
    tmp_path, subjects, unresolved, expected
):
    model = GoalDocumentGovernanceV2 if subjects else GoalDocumentGovernanceV1
    covered = any(item.coverage.status == "covered" for item in subjects)
    ref = GoalGovernedDocumentRefV1(
        evidence_id="item",
        candidate_id="candidate",
        goal_id="goal",
        requirement_id="private-parent",
        admission_decision_hash="a" * 64,
    )
    result = model.build(
        processing_hash="a" * 64,
        admission_hash="b" * 64,
        context_hash="c" * 64,
        admitted_evidence=(ref,) if covered else (),
        retained_evidence_ids=("item",) if covered else (),
        duplicate_groups=(),
        conflicts=(),
        requirement_coverage=(),
        unresolved_requirement_ids=unresolved,
        sufficiency="refused" if unresolved else "sufficient",
        reason_codes=("GOAL_EVIDENCE_INSUFFICIENT" if unresolved else "GOAL_EVIDENCE_SUFFICIENT",),
        **({"subject_coverage": subjects} if subjects else {}),
    )

    @observe_result("chat.goal_evidence_governance", goal_evidence)
    def govern():
        return result

    sink = JsonlSink(tmp_path, durable=True)
    log = observer(sink)
    with observation_scope(log, "request-1", "test"):
        assert govern() is result
        log.check_persistence()
    span = sink.read_request_spans("request-1")[-1]
    stage = OperationStageV1.model_validate_json(span.attributes["operation_stage"])
    assert stage.status == ("rejected" if unresolved else "succeeded")
    metrics = {metric.name: metric.value for metric in stage.metrics}
    assert (
        metrics["evidence.requirement_count"],
        metrics["evidence.covered_requirement_count"],
    ) == expected
    assert "private-parent" not in span.model_dump_json()
