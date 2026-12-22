"""Pure retained-material contract checks; no retrieval, model or database calls."""

from copy import deepcopy
import json

import pytest

from app.domain.agent_run.knowledge_coverage_feedback import KnowledgeCoverageFeedbackV1
from app.domain.agent_run.knowledge_evidence_gap import (
    KnowledgeEvidenceGapV1,
    RetainedEvidenceAssessmentV1,
)
from app.domain.evidence.goal_evidence_status import (
    GoalEvidenceStatusBatchV1,
    GoalEvidenceStatusV1,
)
from app.domain.query_routing.analysis_directive import AnalysisDirective
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import GoalSubjectRefV1
from app.tests.test_multi_goal_route_plan_v3 import _proof


def seal(values):
    values = {name: value for name, value in values.items() if name != "content_hash"}
    return {**values, "content_hash": canonical_sha256(values)}


def case(*, subject=False):
    route, grant, envelope, packet, _, _ = _proof()
    if subject:
        route = route.model_copy(
            update={
                "goals": (
                    route.goals[0].model_copy(
                        update={
                            "subjects": (
                                GoalSubjectRefV1(subject_id="subject-a", display_label="甲"),
                                GoalSubjectRefV1(subject_id="subject-b", display_label="乙"),
                            )
                        }
                    ),
                    route.goals[1],
                ),
            }
        )
    goal = route.goals[0]
    subject_id = "subject-a" if subject else None
    directive = AnalysisDirective(
        directive_id="directive:knowledge",
        analysis_kind="grounded_answer",
        resolved_query=goal.standalone_query,
        goal_refs=(goal.goal_id,),
        subject_refs=tuple(item.subject_id for item in goal.subjects),
        dimension_ids=("conditions",),
    )
    evidence = [
        {
            "evidence_id": evidence_id,
            "requirement_id": requirement_id,
            "subject_refs": refs,
            "text": text,
            "file_id": "doc-a",
            "file_name": "synthetic.txt",
            "page": 1,
            "source_span": f"span:{evidence_id}",
            "freshness": {"status": "known", "observed_at": grant.issued_at.isoformat()},
            "temporal_scope": {},
            "source_revision": {"kb_release_id": "synthetic-release"},
            "evidence_hash": canonical_sha256({"id": evidence_id, "text": text}),
        }
        for evidence_id, requirement_id, refs, text in (
            ("e1", goal.requirement_id, ["subject-a"] if subject else [], "已有事实。"),
            ("e2", goal.requirement_id, ["subject-a"] if subject else [], "保留的条件原文。"),
            ("e3", goal.requirement_id, ["subject-b"] if subject else [], "另一片段。"),
            ("e4", route.goals[1].requirement_id, [], "同请求的另一需求。"),
        )
    ]
    status = GoalEvidenceStatusBatchV1.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_hash=canonical_sha256(route),
        grant_hash=grant.grant_hash,
        compilation_hash="a" * 64,
        execution_batch_hash="b" * 64,
        governance_hash="c" * 64,
        evidence_view_hash="d" * 64,
        outcome="ready",
        entries=tuple(
            GoalEvidenceStatusV1(
                ordinal=item.ordinal,
                goal_id=item.goal_id,
                requirement_id=item.requirement_id,
                execution_disposition="scheduled",
                outcome="ready",
                reason_code="GOAL_EVIDENCE_READY",
                result_hash="e" * 64,
                evidence_ids=tuple(
                    row["evidence_id"]
                    for row in evidence
                    if row["requirement_id"] == item.requirement_id
                ),
                citation_ids=tuple(
                    f"cite:{row['evidence_id']}"
                    for row in evidence
                    if row["requirement_id"] == item.requirement_id
                ),
            )
            for item in route.goals
        ),
    )
    snapshot = seal(
        {
            "schema_version": "knowledge-agent-material.v1",
            "planning": {
                "status": "planned",
                "multi_goal_handoff": {
                    "schema_version": "multi-goal-route-handoff.v1",
                    "route": route.model_dump(mode="json"),
                    "grant": grant.model_dump(mode="json"),
                    "envelope": envelope.model_dump(mode="json"),
                    "packet": packet.model_dump(mode="json"),
                },
            },
            "outcome": {"batch": None},
            "material": {
                "tasks": [
                    {
                        "requirement_id": item.requirement_id,
                        "subject_id": selected,
                        "question": item.standalone_query,
                        "subjects": [value.model_dump(mode="json") for value in item.subjects],
                        "dimensions": ["conditions"],
                    }
                    for item in route.goals
                    for selected in (
                        [value.subject_id for value in item.subjects]
                        if subject and item.subjects
                        else [None]
                    )
                ],
                "evidence": evidence,
                "status": status.model_dump(mode="json"),
            },
            "citations": [],
        }
    )
    feedback = KnowledgeCoverageFeedbackV1(
        **seal(
            {
                "schema_version": "knowledge-coverage-feedback.v1",
                "kind": "answer_coverage",
                "request_id": grant.request_id,
                "actor_id": grant.actor_id,
                "release_id": grant.release_id,
                "route_hash": canonical_sha256(route),
                "grant_hash": grant.grant_hash,
                "analysis_request_hash": "f" * 64,
                "goal_id": goal.goal_id,
                "requirement_id": goal.requirement_id,
                "subject_id": subject_id,
                "directive_ref": directive.to_ref().model_dump(mode="json"),
                "missing_dimension_ids": ["conditions"],
                "missing_aspects": [],
                "evidence_ids": ["e1"],
                "verified_claims_hash": canonical_sha256([]),
                "reason_code": "KNOWLEDGE_ANSWER_INCOMPLETE",
            }
        )
    )
    return feedback, snapshot, ("e1", "e2") if subject else ("e1", "e2", "e3")


@pytest.mark.parametrize("assessment", ["supported", "missing_in_retained_material", "unknown"])
@pytest.mark.parametrize("subject", [False, True])
def test_explicit_assessment_binds_original_feedback_and_all_retained_fragments(
    assessment, subject
):
    feedback, snapshot, checked = case(subject=subject)
    retained = RetainedEvidenceAssessmentV1(
        assessment=assessment,
        checked_evidence_ids=checked,
        supporting_evidence_ids=("e2",) if assessment == "supported" else (),
    )
    gap = KnowledgeEvidenceGapV1.build(feedback, snapshot, **retained.model_dump())
    assert gap.classification == assessment
    assert gap.feedback_hash == feedback.content_hash
    assert gap.material_hash == snapshot["content_hash"]
    assert gap.require_current(feedback, json.loads(json.dumps(snapshot))) is gap
    assert KnowledgeEvidenceGapV1.model_validate_json(gap.model_dump_json()) == gap
    assert gap.content_hash == canonical_sha256(
        gap.model_dump(mode="json", exclude={"content_hash"})
    )


def test_answer_omission_never_implicitly_means_missing_evidence():
    feedback, snapshot, checked = case()
    assert feedback.kind == "answer_coverage"
    with pytest.raises(TypeError, match="assessment"):
        KnowledgeEvidenceGapV1.build(feedback, snapshot, checked_evidence_ids=checked)
    with pytest.raises(ValueError):
        RetainedEvidenceAssessmentV1(checked_evidence_ids=checked)
    gap = KnowledgeEvidenceGapV1.build(
        feedback,
        snapshot,
        assessment="unknown",
        checked_evidence_ids=checked,
    )
    assert gap.classification == "unknown"


@pytest.mark.parametrize(
    "assessment,checked,supporting",
    [
        ("automatic", ("e1",), ()),
        (None, ("e1",), ()),
        ("supported", ("e1",), ()),
        ("unknown", ("e1",), ("e1",)),
        ("missing_in_retained_material", ("e1",), ("e1",)),
        ("supported", ("e1",), ("other",)),
        ("supported", ("e1", "e1"), ("e1",)),
        ("supported", ("e1",), ("e1", "e1")),
    ],
)
def test_typed_callback_rejects_invalid_assessments(assessment, checked, supporting):
    with pytest.raises(ValueError):
        RetainedEvidenceAssessmentV1(
            assessment=assessment,
            checked_evidence_ids=checked,
            supporting_evidence_ids=supporting,
        )


@pytest.mark.parametrize(
    "checked,supporting",
    [
        (("e1",), ()),
        (("e1", "e2", "e3", "e4"), ()),
        (("e1", "e2", "foreign"), ()),
        (("e1", "e2", "e3"), ("e4",)),
        (("e1", "e2", "e3", "e3"), ()),
    ],
)
def test_gap_rejects_incomplete_or_cross_goal_inspection(checked, supporting):
    feedback, snapshot, _ = case()
    with pytest.raises(ValueError):
        KnowledgeEvidenceGapV1.build(
            feedback,
            snapshot,
            assessment="supported" if supporting else "unknown",
            checked_evidence_ids=checked,
            supporting_evidence_ids=supporting,
        )


def test_subject_inspection_cannot_borrow_other_subject_fragments():
    feedback, snapshot, checked = case(subject=True)
    with pytest.raises(ValueError, match="EVIDENCE_MISMATCH"):
        KnowledgeEvidenceGapV1.build(
            feedback,
            snapshot,
            assessment="unknown",
            checked_evidence_ids=(*checked, "e3"),
        )
    changed = feedback.model_dump(mode="json")
    changed["subject_id"] = "unrequested-subject"
    with pytest.raises(ValueError, match="GOAL_MISMATCH"):
        KnowledgeEvidenceGapV1.build(
            seal(changed),
            snapshot,
            assessment="unknown",
            checked_evidence_ids=checked,
        )


def test_feedback_cannot_borrow_evidence_from_another_authorized_goal():
    feedback, snapshot, checked = case()
    values = feedback.model_dump(mode="json")
    values["evidence_ids"] = ["e4"]
    with pytest.raises(ValueError, match="EVIDENCE_MISMATCH"):
        KnowledgeEvidenceGapV1.build(
            seal(values),
            snapshot,
            assessment="unknown",
            checked_evidence_ids=checked,
        )


def test_feedback_cannot_move_claim_evidence_to_another_authorized_subject():
    feedback, snapshot, _ = case(subject=True)
    values = feedback.model_dump(mode="json")
    values["subject_id"] = "subject-b"
    with pytest.raises(ValueError, match="EVIDENCE_MISMATCH"):
        KnowledgeEvidenceGapV1.build(
            seal(values),
            snapshot,
            assessment="unknown",
            checked_evidence_ids=("e3",),
        )


@pytest.mark.parametrize("snapshot", [None, {}, {"schema_version": "knowledge-agent-material.v1"}])
def test_missing_snapshot_hash_is_rejected(snapshot):
    feedback, _, checked = case()
    with pytest.raises(ValueError, match="MATERIAL_INVALID"):
        KnowledgeEvidenceGapV1.build(
            feedback,
            snapshot,
            assessment="unknown",
            checked_evidence_ids=checked,
        )


@pytest.mark.parametrize(
    "field",
    [
        "request_id",
        "actor_id",
        "release_id",
        "route_hash",
        "grant_hash",
        "goal_id",
        "requirement_id",
        "subject_id",
        "directive_ref",
        "analysis_request_hash",
    ],
)
def test_current_contract_rejects_replaced_parent_feedback(field):
    feedback, snapshot, checked = case()
    gap = KnowledgeEvidenceGapV1.build(
        feedback,
        snapshot,
        assessment="unknown",
        checked_evidence_ids=checked,
    )
    changed = feedback.model_dump(mode="json")
    changed[field] = (
        {**changed[field], "directive_hash": "0" * 64}
        if field == "directive_ref"
        else "0" * 64
        if field.endswith("hash")
        else "different"
    )
    with pytest.raises(ValueError, match="BINDING_CHANGED"):
        gap.require_current(seal(changed), snapshot)
    with pytest.raises(ValueError, match="FEEDBACK_INVALID"):
        KnowledgeEvidenceGapV1.build(
            feedback.model_copy(update={"actor_id": "different"}),
            snapshot,
            assessment="unknown",
            checked_evidence_ids=checked,
        )


@pytest.mark.parametrize(
    "field",
    [
        "text",
        "source_revision",
        "subject_refs",
        "freshness",
        "temporal_scope",
        "evidence_id",
        "evidence_hash",
        "page",
        "source_span",
    ],
)
def test_complete_snapshot_hash_covers_every_original_fragment_field(field):
    feedback, snapshot, checked = case()
    gap = KnowledgeEvidenceGapV1.build(
        feedback,
        snapshot,
        assessment="unknown",
        checked_evidence_ids=checked,
    )
    changed = deepcopy(snapshot)
    changed["material"]["evidence"][0][field] = "tampered"
    with pytest.raises(ValueError, match="MATERIAL_INVALID"):
        KnowledgeEvidenceGapV1.build(
            feedback,
            changed,
            assessment="unknown",
            checked_evidence_ids=checked,
        )
    with pytest.raises(ValueError, match="BINDING_CHANGED"):
        gap.require_current(feedback, seal(changed))


@pytest.mark.parametrize("section", ["planning", "outcome", "citations"])
def test_snapshot_hash_also_covers_non_material_fields(section):
    feedback, snapshot, checked = case()
    snapshot[section] = {}
    with pytest.raises(ValueError, match="MATERIAL_INVALID"):
        KnowledgeEvidenceGapV1.build(
            feedback,
            snapshot,
            assessment="unknown",
            checked_evidence_ids=checked,
        )


@pytest.mark.parametrize(
    "field", ["actor_id", "release_id", "request_id", "grant_hash", "route_hash"]
)
def test_build_rejects_resigned_feedback_from_another_authority(field):
    feedback, snapshot, checked = case()
    changed = feedback.model_dump(mode="json")
    changed[field] = "0" * 64 if field.endswith("hash") else "other"
    with pytest.raises(ValueError, match="AUTHORITY_MISMATCH"):
        KnowledgeEvidenceGapV1.build(
            seal(changed),
            snapshot,
            assessment="unknown",
            checked_evidence_ids=checked,
        )


@pytest.mark.parametrize(
    "damage",
    [
        "version",
        "cross_goal",
        "missing_fragment",
        "duplicate_fragment",
        "ownership",
        "subject",
        "task",
        "grant",
        "envelope",
        "status",
    ],
)
def test_build_rejects_invalid_material_even_with_recomputed_snapshot_hash(damage):
    feedback, snapshot, checked = case()
    if damage == "version":
        snapshot["schema_version"] = "knowledge-agent-material.v0"
    elif damage == "cross_goal":
        snapshot["material"]["evidence"][0]["requirement_id"] = "g2"
    elif damage == "missing_fragment":
        snapshot["material"]["evidence"].pop(1)
    elif damage == "duplicate_fragment":
        snapshot["material"]["evidence"].append(snapshot["material"]["evidence"][0])
    elif damage == "ownership":
        status = snapshot["material"]["status"]
        status["entries"][1]["evidence_ids"] = ["e1"]
        snapshot["material"]["status"] = seal(status)
    elif damage == "subject":
        values = feedback.model_dump(mode="json")
        values["subject_id"] = "unrequested"
        feedback = seal(values)
    elif damage == "task":
        snapshot["material"]["tasks"][0]["question"] = "another question"
    elif damage == "grant":
        snapshot["planning"]["multi_goal_handoff"]["grant"]["authorization_revision"] += 1
    elif damage == "envelope":
        snapshot["planning"]["multi_goal_handoff"]["envelope"]["actor_context"][
            "identity_version"
        ] = "changed"
    else:
        snapshot["material"]["status"]["actor_id"] = "other"
        snapshot["material"]["status"] = seal(snapshot["material"]["status"])
    with pytest.raises(ValueError):
        KnowledgeEvidenceGapV1.build(
            feedback,
            seal(snapshot),
            assessment="unknown",
            checked_evidence_ids=checked,
        )


def test_gap_rejects_self_hash_tampering_even_via_unvalidated_model_copy():
    feedback, snapshot, checked = case()
    gap = KnowledgeEvidenceGapV1.build(
        feedback,
        snapshot,
        assessment="unknown",
        checked_evidence_ids=checked,
    )
    with pytest.raises(ValueError, match="GAP_INVALID"):
        gap.model_copy(update={"material_hash": "0" * 64}).require_current(feedback, snapshot)
