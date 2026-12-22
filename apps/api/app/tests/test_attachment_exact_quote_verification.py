"""Whole admitted quotation fidelity, not semantic truth or substring extraction."""

import json

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
    BatchAttachmentSemanticEntailmentVerifier,
)
from app.domain.agent_run.attachment_document_template import (
    ATTACHMENT_EXACT_OVERVIEW_TITLE,
    ATTACHMENT_EXACT_QUOTE_TITLE,
    AttachmentDocumentContentV2,
    document_content,
)
from app.tests.test_attachment_semantic_entailment_verifier import _claim


SOURCE = "甲与乙都很重要。它们涉及价值与归属。线上交流往往作用有限。"


class Completion:
    def __init__(self, limits_available=True, *, max_output_tokens=8192):
        self.limits_available = limits_available
        self.max_output_tokens = max_output_tokens
        self.limit_calls = self.model_calls = 0

    def verification_limits(self):
        self.limit_calls += 1
        if not self.limits_available:
            raise ValueError("not configured")
        return (8000, self.max_output_tokens, 30000)

    def complete(self, request):
        self.model_calls += 1
        raise RuntimeError("MODEL_PROVIDER_REJECTED")


def quote(**changes):
    values = dict(slot="finding", title=ATTACHMENT_EXACT_QUOTE_TITLE, body=SOURCE)
    values.update(changes)
    return AttachmentDocumentContentV2(**values).claim_text


def invoke(cls, completion, claim, evidence, **kwargs):
    verifier = cls(completion, max_input_tokens=None, max_output_tokens=None, max_duration_ms=None)
    if cls is BatchAttachmentSemanticEntailmentVerifier:
        return verifier.verify_many((claim,), evidence, **kwargs)[0]
    return verifier.verify(claim, evidence, **kwargs)


@pytest.mark.parametrize(
    "cls", [AttachmentSemanticEntailmentVerifier, BatchAttachmentSemanticEntailmentVerifier]
)
def test_exact_canonical_whole_admitted_quote_needs_neither_model_nor_capacity(cls):
    source, claim = _claim(text=quote(), evidence_text=SOURCE)
    before = (claim.model_dump(), source.evidence.model_dump())
    completion = Completion(limits_available=False)
    result = invoke(cls, completion, claim, source.evidence)
    assert result.outcome == "supported"
    assert result.reason_code == "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
    assert result.evidence_ids == claim.evidence_ids
    assert result.verifier_id == cls.verifier_id and result.verifier_version == cls.verifier_version
    assert completion.limit_calls == completion.model_calls == 0
    assert before == (claim.model_dump(), source.evidence.model_dump())


@pytest.mark.parametrize(
    "cls", [AttachmentSemanticEntailmentVerifier, BatchAttachmentSemanticEntailmentVerifier]
)
@pytest.mark.parametrize(
    "text,kind",
    [
        (quote(body="甲与乙都很重要。"), "fact"),  # strict substring
        (quote(body="甲与乙分别涉及价值与归属。线上交流往往作用有限。"), "fact"),
        (quote(body=SOURCE.replace("往往", "")), "fact"),
        (quote(body=SOURCE + "因此没有例外。"), "fact"),
        (quote(body=" " + SOURCE), "fact"),
        (quote(body=SOURCE.replace("。", "；")), "fact"),
        (quote(title="已证明的结论"), "fact"),
        (quote(note="另有一个结论"), "fact"),
        (quote(items=({"text": "额外发现"},)), "fact"),
        (quote(), "inference"),
        (quote(), "recommendation"),
        (quote(slot="overview"), "fact"),
        (quote(slot="conclusion", title=""), "fact"),
        (quote(slot="recommendation", title="", audience="读者"), "recommendation"),
        (SOURCE, "fact"),  # untyped text
        (json.dumps(json.loads(quote()), ensure_ascii=False, indent=2), "fact"),
    ],
)
def test_literal_markers_reject_changes_and_unmarked_content_still_requires_model(cls, text, kind):
    source, claim = _claim(text=text, evidence_text=SOURCE)
    claim = claim.model_copy(update={"statement_kind": kind})
    completion = Completion()
    result = invoke(cls, completion, claim, source.evidence)
    assert result.outcome == "unsupported"
    content = document_content(text)
    if content is not None and content.title == ATTACHMENT_EXACT_QUOTE_TITLE:
        assert completion.limit_calls == completion.model_calls == 0
        assert result.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        assert result.unsupported_summary
    else:
        assert completion.limit_calls == 1 and completion.model_calls == 1
        assert result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED"


@pytest.mark.parametrize(
    "cls", [AttachmentSemanticEntailmentVerifier, BatchAttachmentSemanticEntailmentVerifier]
)
@pytest.mark.parametrize("invalid", ["unknown_evidence", "changed_scope", "expired", "wrong_mode"])
def test_local_quote_never_bypasses_scope_or_expired_budget(cls, invalid):
    source, claim = _claim(text=quote(), evidence_text=SOURCE)
    kwargs = {}
    if invalid == "unknown_evidence":
        claim = claim.model_copy(update={"evidence_ids": ("not-admitted",)})
    elif invalid == "changed_scope":
        claim = claim.model_copy(
            update={"scope": claim.scope.model_copy(update={"subject_refs": ("other-source",)})}
        )
    elif invalid == "wrong_mode":
        claim = claim.model_copy(update={"verification_mode": "exact_scalar"})
    else:
        kwargs["timeout_ms"] = 0
    completion = Completion(limits_available=False)
    result = invoke(cls, completion, claim, source.evidence, **kwargs)
    assert result.outcome == "unsupported" and result.evidence_ids == ()
    assert completion.limit_calls == completion.model_calls == 0


@pytest.mark.parametrize(
    "cls", [AttachmentSemanticEntailmentVerifier, BatchAttachmentSemanticEntailmentVerifier]
)
def test_two_selected_items_are_not_a_single_whole_quote(cls):
    source, claim = _claim(text=quote(), evidence_text=SOURCE)
    extra = source.evidence.items[0].model_copy(update={"evidence_id": "other-admitted-evidence"})
    bundle = source.evidence.model_copy(update={"items": (*source.evidence.items, extra)})
    claim = claim.model_copy(update={"evidence_ids": (*claim.evidence_ids, extra.evidence_id)})
    completion = Completion()
    result = invoke(cls, completion, claim, bundle)
    assert result.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
    assert completion.limit_calls == completion.model_calls == 0


def test_mixed_batch_preserves_exact_quote_when_residual_model_binding_unavailable():
    source, claim = _claim(text=quote(), evidence_text=SOURCE)
    inference = claim.model_copy(
        update={"claim_id": "inference", "statement_kind": "inference", "text": quote(title="解释")}
    )
    completion = Completion(limits_available=False)
    verifier = BatchAttachmentSemanticEntailmentVerifier(
        completion, max_input_tokens=None, max_output_tokens=None, max_duration_ms=None
    )
    results = verifier.verify_many((inference, claim), source.evidence)
    assert results[0].reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_CONFIG_INVALID"
    assert results[1].reason_code == "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
    assert completion.limit_calls == 1 and completion.model_calls == 0


def overview_fixture():
    source, claim = _claim(text=quote(), evidence_text=SOURCE)
    base = source.evidence.items[0]
    texts = ("主题甲：关注当前经历。", "主题乙：一种训练方法。", "主题丙：一次对话。")
    items = tuple(
        base.model_copy(
            update={
                "evidence_id": f"admitted-{index}",
                "candidate": base.candidate.model_copy(
                    update={
                        "content": base.candidate.content.model_copy(
                            update={"text": text, "chunk_id": f"chunk-{index}"}
                        )
                    }
                ),
            }
        )
        for index, text in enumerate(texts)
    )
    bundle = source.evidence.model_copy(update={"items": items})
    document = AttachmentDocumentContentV2(
        slot="overview",
        title=ATTACHMENT_EXACT_OVERVIEW_TITLE,
        items=tuple({"text": text} for text in texts),
    )
    claim = claim.model_copy(
        update={
            "statement_kind": "inference",
            "text": document.claim_text,
            "evidence_ids": tuple(item.evidence_id for item in items),
        }
    )
    return claim, bundle, document


@pytest.mark.parametrize(
    "cls", [AttachmentSemanticEntailmentVerifier, BatchAttachmentSemanticEntailmentVerifier]
)
def test_literal_overview_is_exact_complete_selected_items_without_model(cls):
    claim, bundle, document = overview_fixture()
    completion = Completion(limits_available=False)
    before = (claim.model_dump(), bundle.model_dump())
    result = invoke(cls, completion, claim, bundle)
    assert result.outcome == "supported" and result.evidence_ids == claim.evidence_ids
    assert completion.limit_calls == completion.model_calls == 0
    assert before == (claim.model_dump(), bundle.model_dump())
    # Listing order is not interpreted as a new factual sequence.
    reordered = document.model_copy(update={"items": tuple(reversed(document.items))})
    assert (
        invoke(
            cls, completion, claim.model_copy(update={"text": reordered.claim_text}), bundle
        ).outcome
        == "supported"
    )


@pytest.mark.parametrize(
    "change",
    [
        "word",
        "missing",
        "extra",
        "duplicate",
        "body",
        "note",
        "children",
        "wrong_kind",
        "missing_selected",
        "unknown_selected",
    ],
)
def test_explicit_literal_overview_cannot_escape_exact_contract_through_model(change):
    claim, bundle, document = overview_fixture()
    values = document.model_dump(mode="json")
    if change == "word":
        values["items"][0]["text"] += "均为设问。"
    elif change == "missing":
        values["items"].pop()
    elif change == "extra":
        values["items"].append({"text": "未选材料。"})
    elif change == "duplicate":
        values["items"][1] = values["items"][0]
    elif change in ("body", "note"):
        values[change] = "全部包含某种统一结构。"
    elif change == "children":
        values["items"][0]["children"] = ["额外解释"]
    elif change == "wrong_kind":
        claim = claim.model_copy(update={"statement_kind": "fact"})
    elif change == "missing_selected":
        claim = claim.model_copy(update={"evidence_ids": claim.evidence_ids[:-1]})
    elif change == "unknown_selected":
        claim = claim.model_copy(update={"evidence_ids": ("unknown",)})
    claim = claim.model_copy(
        update={"text": AttachmentDocumentContentV2.model_validate(values).claim_text}
    )
    completion = Completion(limits_available=False)
    result = invoke(BatchAttachmentSemanticEntailmentVerifier, completion, claim, bundle)
    expected = (
        "ATTACHMENT_SEMANTIC_VERIFICATION_SCOPE_MISMATCH"
        if change == "unknown_selected"
        else "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
    )
    assert result.reason_code == expected and result.evidence_ids == ()
    assert completion.limit_calls == completion.model_calls == 0
    if change != "unknown_selected":
        assert result.unsupported_summary


@pytest.mark.parametrize(
    "max_output_tokens,model_calls,reason",
    [
        (8192, 1, "ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED"),
        (512, 0, "ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED"),
    ],
)
def test_unmarked_approximate_relationship_and_frequency_still_require_independent_verification(
    max_output_tokens, model_calls, reason
):
    source, claim = _claim(
        text=quote(title="观点", body=SOURCE.replace("往往", "")), evidence_text=SOURCE
    )
    completion = Completion(max_output_tokens=max_output_tokens)
    result = invoke(AttachmentSemanticEntailmentVerifier, completion, claim, source.evidence)
    assert result.outcome == "unsupported" and result.evidence_ids == ()
    assert result.reason_code == reason
    assert completion.limit_calls == 1 and completion.model_calls == model_calls
