"""Lossless revision input compatibility; no live-model correctness claims."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from pydantic import ValidationError

from app.application.orchestration.bounded_chat_agent import AttachmentDraftRevision
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftClaimV1,
    AttachmentDraftReviewV1,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.query_routing.hashing import canonical_sha256
from app.schemas.events import AnswerDeltaEvent, DoneEvent
from app.tests.test_bounded_chat_agent import run_agent
from app.tests.test_bounded_agent_verified_delivery import View
from app.tests._retained_artifacts import retained_artifact


def actual_41():
    path = (
        Path(__file__).resolve().parents[4]
        / "docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-integrated41-1-model-wire.json"
    )
    wire = json.loads(retained_artifact(path).read_text(encoding="utf-8"))

    def args(index):
        return json.loads(
            wire[index]["response"]["choices"][0]["message"]["tool_calls"][0]["function"][
                "arguments"
            ]
        )

    return args(2)["draft"], args(7)["revisions"]


def test_actual_41_first_revision_preserves_every_word_using_submission_adapter():
    _, revisions = actual_41()
    before = copy.deepcopy(revisions)
    for raw in revisions:
        # The exact old boundary fails; the unverified shared adapter preserves layout text.
        with pytest.raises(ValidationError):
            AttachmentDocumentContentV2.model_validate(raw["document"])
        revised = AttachmentDraftRevision.model_validate(raw)
        submitted = AttachmentDraftClaimV1.model_validate(
            {"source_refs": ["attachment"], "document": raw["document"]}
        )
        assert revised.document == submitted.document
        for key in ("title", "body", "note"):
            if raw["document"].get(key):
                assert raw["document"][key] in revised.document.body
        assert revised.document.slot == raw["document"]["slot"]
        assert revised.document.title == revised.document.note == ""
        assert not revised.document.items
        assert AttachmentDraftRevision.model_validate(revised.model_dump()) == revised
    assert before == revisions


@pytest.mark.parametrize(
    "document",
    [
        {
            "slot": "recommendation",
            "audience": "Reader",
            "body": "Intro",
            "title": "Heading",
            "items": [
                {"title": "Step", "text": "Write", "children": ["One example"], "note": "Step note"}
            ],
            "note": "Qualification",
        },
        {
            "slot": "conclusion",
            "title": "Heading",
            "body": "Line 1\nLine 2",
            "items": [{"text": "Detail", "children": ["Child"]}],
            "note": "Qualification",
        },
    ],
)
def test_single_candidate_normalization_matches_submit_for_all_layout_text(document):
    revised = AttachmentDraftRevision.model_validate({"candidate_index": 0, "document": document})
    submitted = AttachmentDraftClaimV1.model_validate(
        {"source_refs": ["attachment"], "document": document}
    )
    assert revised.document == submitted.document
    assert "Qualification" in revised.document.body and "Heading" in revised.document.body
    assert "\n" not in revised.document.body


@pytest.mark.parametrize(
    "document",
    [
        {"slot": "recommendation", "body": "Write", "title": "Heading"},  # Missing audience.
        {"slot": "recommendation", "audience": "Reader", "body": "Intro", "items": ["A", "B"]},
        {"slot": "conclusion", "body": "A", "audience": "Reader"},
        {"slot": "conclusion", "body": "A", "invented": "cannot disappear"},
        {"slot": "conclusion", "title": "T" * 121, "body": "A"},
        {"slot": "conclusion", "body": "B" * 1200, "note": "N"},  # Combined output still bounded.
    ],
)
def test_normalization_cannot_hide_invalid_or_ambiguous_input(document):
    with pytest.raises(ValidationError):
        AttachmentDraftRevision.model_validate({"candidate_index": 0, "document": document})


def test_finding_without_title_keeps_the_exact_body():
    revision = AttachmentDraftRevision.model_validate(
        {
            "candidate_index": 0,
            "document": {"slot": "finding", "body": "Retain the observed condition."},
        }
    )
    assert revision.document.title == ""
    assert revision.document.body == "Retain the observed condition."


@pytest.mark.anyio
async def test_actual_41_revision_reaches_same_graph_verification_once_without_touching_accepted(
    tmp_path,
):
    raw_proposal, revisions = actual_41()
    # Only source identity is localized to the existing offline fixture; all raw document values are actual41.
    for claim in raw_proposal["claims"]:
        claim["source_refs"] = ["attachment"]
    proposal = AttachmentAnalysisDraftV1.model_validate(raw_proposal)
    received = []

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        received.append(candidate)
        if len(received) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[
                        {
                            "candidate_index": i,
                            "slot": candidate.claims[i].document.slot,
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                        }
                        for i in (0, 3)
                    ],
                )
            )
        else:
            for i in (1, 2):
                assert candidate.claims[i].model_dump(mode="json") == received[0].claims[
                    i
                ].model_dump(mode="json")
            for i in (0, 3):
                assert candidate.claims[i].source_refs == received[0].claims[i].source_refs
                assert (
                    candidate.claims[i].source_chunk_ids == received[0].claims[i].source_chunk_ids
                )
            for raw in revisions:
                assert (
                    candidate.claims[raw["candidate_index"]].document
                    == AttachmentDraftRevision.model_validate(raw).document
                )
        kwargs["delivery_view_consumer"](
            View(
                view_model_id="checked",
                status="partial" if len(received) == 1 else "ready",
                blocks=[],
            )
        )
        yield AnswerDeltaEvent(
            content="first partial" if len(received) == 1 else "fake verified result"
        )
        yield DoneEvent(request_id="test-request", latency_ms=1)

    source = NS(
        source_id="attachment",
        text="Fixture text; semantic verifier is replaced explicitly.",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": proposal.model_dump(mode="json")}),
            ("revise_attachment_analysis", {"revisions": revisions}),
        ],
        read=lambda: [source],
        delegate=legacy,
    )
    assert len(inputs) == state["model_calls"] == 3
    assert len(received) == 2
    assert [entry["name"] for entry in state["tool_calls"]] == [
        "read_attachment",
        "submit_attachment_analysis",
        "revise_attachment_analysis",
    ]
    assert not any(event.type == "error" for event in events)
    assert [event.content for event in events if event.type == "answer_delta"] == [
        "fake verified result"
    ]
    assert state["execution_progress"]["status"] == "completed"
