"""Approved content purpose is separate from business dates, never from source proof."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.evidence.goal_revision_full_text_evidence import (
    build_goal_revision_full_text_evidence,
)
from app.domain.evidence.document_content_policy import allows_undated_full_revision
from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED
from app.domain.evidence.goal_revision_full_text import (
    GoalRevisionBlobProofV1,
    GoalRevisionBlobProofV3,
    GoalRevisionFullTextEvidenceBatchV1,
)
from app.domain.knowledge_base.business_date_review import DocumentBusinessDateReviewV1
from app.domain.query_routing.route_plan import GoalConstraintRefV1
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_knowledge_revision_full_text import _case
from app.tests.test_semantic_task_context import proposal
from app.domain.query_routing.semantic_task_context import adapt_task_candidate, task_prompt


def _build(handoff, outcome, source, *, enabled=True, review_first=False):
    def date_review(identity, _ref):
        if not review_first or identity.document_id != "doc-a":
            return None
        return DocumentBusinessDateReviewV1(
            document_id=identity.document_id,
            revision_id=identity.revision_id,
            content_hash=identity.content_hash,
            effective_date=NOW.date(),
            reviewed_by="test",
            reviewed_at=NOW,
        ), "d" * 64

    return build_goal_revision_full_text_evidence(
        handoff,
        outcome,
        AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW + timedelta(seconds=3)),
        SimpleNamespace(active_date_review_for_identity=date_review),
        NOW + timedelta(seconds=4),
        undated_content_enabled=enabled,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("intent", ["summary", "comparison"])
@pytest.mark.parametrize("review_first", [False, True])
async def test_exact_revision_with_numeric_filename_content_only_and_mixed_dates(
    intent, review_first
):
    h, runtime, _, source, _, _ = _case(
        name="20251222制度.md",
        output_intent=intent,
        extra_documents=(("doc-b", "标准V2026.md", b"complete guide"),)
        if intent == "comparison"
        else (),
        document_answer_purpose="document_content",
        derive_scope=True,
        synthesis_enabled=True,
        real_resolution=True,
    )
    outcome = await runtime.execute_goal_handoff(h, max_calls=1, max_elapsed_ms=20_000)
    evidence = _build(h, outcome, source, review_first=review_first)
    assert evidence.entries[0].outcome == "ready"
    assert {i.content.file_id for i in evidence.items} == (
        {"doc-a", "doc-b"} if intent == "comparison" else {"doc-a"}
    )
    assert (
        GoalRevisionFullTextEvidenceBatchV1.model_validate_json(evidence.model_dump_json())
        == evidence
    )
    for item in evidence.items:
        proof = item.revision_blob_proof
        if item.content.file_id == "doc-a" and review_first:
            assert type(proof) is GoalRevisionBlobProofV1
            assert item.freshness.status == "known"
        else:
            assert type(proof) is GoalRevisionBlobProofV3
            assert proof.business_date_review is None and proof.business_date_review_hash is None
            assert item.freshness.data_as_of is None
            assert item.freshness.reason_code == DOCUMENT_CONTENT_DATE_UNREVIEWED
            data = item.model_dump(mode="json")
            data["revision_blob_proof"]["date_basis"] = "reviewed_business_date"
            with pytest.raises(ValueError):
                type(item).model_validate(data)
            data = proof.model_dump()
            data.pop("schema_version")
            data.pop("date_basis")
            data.pop("unit_count")
            data.pop("location")
            with pytest.raises(ValueError):
                GoalRevisionBlobProofV1.model_validate(data)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "purpose,enabled", [(None, True), ("business_validity", True), ("document_content", False)]
)
async def test_unknown_or_validity_purpose_and_flag_off_retain_original_date_gate(purpose, enabled):
    h, runtime, _, source, _, _ = _case(document_answer_purpose=purpose)
    outcome = await runtime.execute_goal_handoff(h, max_calls=1, max_elapsed_ms=20_000)
    evidence = _build(h, outcome, source, enabled=enabled)
    assert evidence.entries[0].reason_codes == ("DOCUMENT_BUSINESS_DATE_UNKNOWN",)
    assert evidence.items == ()


@pytest.mark.parametrize("kind", ["time", "version", "business_identifier", "comparison_basis"])
def test_content_purpose_cannot_override_deterministic_conditions(kind):
    h, *_ = _case(document_answer_purpose="document_content")
    goal = h.route.goals[0]
    constrained = goal.model_copy(
        update={
            "constraint_refs": (
                GoalConstraintRefV1(
                    kind=kind,
                    resolved_ref="resolved-condition",
                    origin_requirement_id=goal.requirement_id,
                ),
            )
        }
    )
    assert not allows_undated_full_revision(constrained, enabled=True)


@pytest.mark.parametrize(
    "query,purpose",
    [
        ("归纳《20251222制度.docx》写了什么，不判断当前有效性。", "document_content"),
        ("比较两份标准文本的表述差异，不评价现行适用性。", "document_content"),
        ("这份制度现在仍然有效吗？", "business_validity"),
        ("按当前标准汇总本月数据。", "business_validity"),
        ("看看这份资料能否使用。", None),
    ],
)
def test_semantic_purpose_is_typed_preserved_and_source_bound(query, purpose):
    import json

    payload = proposal(query, "knowledge.question_answer", output="summary")
    payload["requirements"][0]["document_answer_purpose"] = purpose
    from app.domain.query_routing.intent_taxonomy import NAMED_FILE_REFERENCE_RE

    payload["requirements"][0]["subjects"] = [
        {
            "subject_id": f"source-{i}",
            "label": match.group("name"),
            "span": {"start": match.start("name"), "end": match.end("name")},
        }
        for i, match in enumerate(NAMED_FILE_REFERENCE_RE.finditer(query))
    ]
    candidate = adapt_task_candidate(json.dumps(payload), query, ("knowledge.question_answer",))
    goal = candidate.goal_candidates[0]
    assert goal.document_answer_purpose == purpose
    assert goal.standalone_query == query
    assert "document_answer_purpose" in task_prompt(query, "", ("knowledge.question_answer",))
    if purpose is None:
        assert "document_answer_purpose" not in goal.model_dump()


@pytest.mark.parametrize("title", ["20251222宣传页.docx", "2026年新版标准.pdf", "同比资料.md"])
@pytest.mark.parametrize("condition", ["", "，查询2026年内容", "，按最新版本判断"])
def test_real_resolver_distinguishes_named_source_from_external_conditions(title, condition):
    from app.domain.agent_run.resolver import DeterministicResolver
    from app.tests.test_multi_goal_scope_issuance import _query_context
    from app.tests.test_knowledge_revision_full_text import GOALS
    from app.domain.agent_run.understanding import parse_understanding_candidate_v2

    query = f"归纳《{title}》写了什么{condition}"
    candidate, _, packet = _query_context(((query, "knowledge.question_answer"),))
    goal = candidate.goal_candidates[0].model_copy(
        update={
            "output_intent": "summary",
            "document_answer_purpose": "document_content",
        }
    )
    candidate = parse_understanding_candidate_v2(
        candidate.model_copy(
            update={
                "goal_candidates": (goal,),
            }
        ).model_dump_json(),
        effective_query=query,
    )
    result = DeterministicResolver(reference_date=NOW.date()).resolve_goals(
        candidate,
        packet,
        goal_registry=GOALS,
    )
    local = result.goal_resolutions[0]
    assert (local.time_scope is not None) == ("2026年内容" in condition)
    assert (local.version_intent is not None) == ("最新" in condition)
    assert not any(ref.startswith("slot:comparison_basis:") for ref in local.resolved_slot_refs)
    assert result.candidate.goal_candidates[0].standalone_query == query
    if not condition:
        data = candidate.model_dump()
        data["goal_candidates"][0]["subject_mentions"][0]["span"]["text_sha256"] = "0" * 64
        with pytest.raises(ValueError, match="REQUIREMENT_SPAN_MISMATCH"):
            DeterministicResolver(reference_date=NOW.date()).resolve_goals(
                type(candidate).model_validate(data),
                packet,
                goal_registry=GOALS,
            )


@pytest.mark.parametrize("field", ["time_scope", "freshness_requirement", "granularity"])
def test_formal_evidence_conditions_still_require_business_dates(field):
    h, *_ = _case(document_answer_purpose="document_content")
    goal = h.route.goals[0]
    constrained = goal.model_copy(
        update={
            "evidence_requirements": (
                goal.evidence_requirements[0].model_copy(
                    update={field: "explicit-business-condition"}
                ),
            )
        }
    )
    assert not allows_undated_full_revision(constrained, enabled=True)


def test_business_validity_purpose_cannot_enter_ordinary_undated_content_either():
    from app.domain.evidence.document_content_policy import allows_undated_content

    h, *_ = _case(document_answer_purpose="business_validity")
    goal = h.route.goals[0].model_copy(update={"output_intent": "answer"})
    assert not allows_undated_content(goal, query="资料可以用于决策吗", enabled=True)
