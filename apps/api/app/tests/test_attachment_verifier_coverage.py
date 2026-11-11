"""Private prompt metadata and semantic task framing; no live model assertions."""

import json

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.domain.evidence.candidates import AttachmentRetrievedChunkSupportContentV1
from app.tests.test_attachment_semantic_entailment_verifier import QueueCompletion, _claim


def item_like(item, index, **content_updates):
    return item.model_copy(
        update={
            "evidence_id": f"evidence-{index}",
            "candidate": item.candidate.model_copy(
                update={
                    "content": item.candidate.content.model_copy(
                        update={
                            "chunk_id": f"chunk-{index}",
                            "text": f"private-unselected-body-{index}",
                            **content_updates,
                        }
                    )
                }
            ),
        }
    )


def prompt_for(source, claim, items, selected):
    claim = claim.model_copy(update={"evidence_ids": tuple(item.evidence_id for item in selected)})
    completion = QueueCompletion('{"outcome":"unsupported","evidence_ids":[]}')
    decision = AttachmentSemanticEntailmentVerifier(completion).verify(
        claim, source.evidence.model_copy(update={"items": tuple(items)})
    )
    assert decision.outcome == "unsupported"
    assert len(completion.requests) == 1
    prompt = completion.requests[0].prompt
    data = json.loads(
        prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )
    return prompt, data


def test_selected_eight_of_twenty_five_is_explicit_without_unselected_bodies():
    source, claim = _claim()
    base = source.evidence.items[0]
    items = tuple(item_like(base, i, total_chunks=25, processed_chunks=25) for i in range(1, 26))
    selected = (*items[:7], items[24])
    prompt, data = prompt_for(source, claim, items, selected)
    coverage = data["coverage"][0]
    assert (
        coverage["selected_chunks"],
        coverage["available_chunks"],
        coverage["unselected_available_chunks"],
    ) == (8, 25, 17)
    assert ["".join(q["text"] for q in item["quotes"]) for item in data["evidence"]] == [
        item.candidate.content.text for item in selected
    ]
    assert all(item.candidate.content.text not in prompt for item in items[7:24])
    assert "Even selecting all available chunks does not prove complete source parsing" in prompt


def test_coverage_uses_same_file_version_not_global_execution_counts_or_other_versions():
    source, claim = _claim()
    base = source.evidence.items[0]
    first = item_like(base, 1, total_chunks=90, processed_chunks=90)
    same = item_like(base, 2, total_chunks=90, processed_chunks=90)
    other_file = item_like(
        base, 3, attachment_ref="private-other-file", file_name="private-other-name"
    )
    other_version = item_like(base, 4, source_content_hash="f" * 64)
    duplicate = same.model_copy(update={"evidence_id": "duplicate-admission"})
    prompt, data = prompt_for(
        source, claim, (first, same, other_file, other_version, duplicate), (first,)
    )
    assert len(data["coverage"]) == len(data["files"]) == 1
    assert data["coverage"][0]["available_chunks"] == 2
    assert data["coverage"][0]["unselected_available_chunks"] == 1
    assert "total_chunks" not in prompt and "90" not in json.dumps(data["coverage"])
    assert "private-other-" not in prompt
    assert other_version.candidate.content.text not in prompt
    assert "f" * 64 not in prompt


@pytest.mark.parametrize("truncated,status", [(False, "complete"), (True, "limited")])
def test_all_available_selected_retains_truncation_without_claiming_source_completeness(
    truncated, status
):
    source, claim = _claim()
    item = item_like(
        source.evidence.items[0], 1, source_truncated=truncated, coverage_status=status
    )
    prompt, data = prompt_for(source, claim, (item,), (item,))
    coverage = data["coverage"][0]
    assert coverage["selected_chunks"] == coverage["available_chunks"] == 1
    assert coverage["unselected_available_chunks"] == 0
    assert coverage["reported_source_truncated"] is truncated
    assert coverage["reported_execution_coverage"] == [status]
    assert "not the complete original file" in prompt
    assert "possibly spanning several files" in prompt


def test_targeted_hits_do_not_assert_full_source_coverage():
    source, claim = _claim()
    item = source.evidence.items[0]
    content = item.candidate.content
    raw = {
        key: value
        for key, value in content.model_dump().items()
        if key in AttachmentRetrievedChunkSupportContentV1.model_fields and key != "content_kind"
    }
    raw.update(
        retrieval_rank=1,
        match_kind="lexical",
        fused_score=1.0,
        retrieval_universe_hash="b" * 64,
        retrieval_scope_attachment_refs=(content.attachment_ref,),
        index_content_hash="c" * 64,
    )
    hit = item.model_copy(
        update={
            "candidate": item.candidate.model_copy(
                update={"content": AttachmentRetrievedChunkSupportContentV1.model_validate(raw)}
            )
        }
    )
    prompt, data = prompt_for(source, claim, (hit,), (hit,))
    assert data["coverage"][0]["evidence_kinds"] == ["attachment_retrieved_chunk_support"]
    assert data["coverage"][0]["reported_execution_coverage"] == []
    assert "Retrieved hits are not exhaustive coverage" in prompt


@pytest.mark.parametrize("kind", ["fact", "inference", "recommendation"])
def test_statement_kind_task_is_front_loaded_but_does_not_exempt_mixed_original_facts(kind):
    source, claim = _claim(
        text="Proposed weekly practice; original source facts still require support."
    )
    claim = claim.model_copy(
        update={
            "statement_kind": kind,
            "verification_mode": "semantic_entailment"
            if kind == "fact"
            else "premise_bound_interpretation",
        }
    )
    prompt, data = prompt_for(source, claim, source.evidence.items, source.evidence.items)
    if kind == "recommendation":
        assert prompt.index("This candidate is a recommendation") < prompt.index(
            "For structured records"
        )
        assert (
            "Do not reject a proposed method, schedule or threshold solely because it is new"
            in prompt
        )
        assert "Neither reclassifies other original-source cells" in prompt
        assert "actual assigned owner, obligation, policy or guarantee" in prompt
    else:
        assert f"This candidate is {kind}" in prompt
        assert "Do not reject a proposed method" not in prompt
    assert data["claim"]["statement_kind"] == kind
    assert (
        "still requires source support even though the whole claim is statement_kind=recommendation"
        in prompt
    )


def test_coverage_metadata_still_counts_against_original_input_budget():
    source, claim = _claim()
    completion = QueueCompletion()
    result = AttachmentSemanticEntailmentVerifier(completion, max_input_tokens=256).verify(
        claim, source.evidence
    )
    assert result.outcome == "unsupported"
    assert result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_INPUT_BUDGET_EXCEEDED"
    assert completion.requests == []
