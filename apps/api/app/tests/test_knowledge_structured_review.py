"""Structured relevance and mixed-Evidence faults, outside frozen evaluation data."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
    _close_table_citations,
    _require_spreadsheet_section_scope,
    _spreadsheet_sections,
    _Failure,
)
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.agent_run.execution_result import (
    BusinessRecord,
    BusinessRecordsPayload,
)
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.evidence.candidates import DocumentSupportContent
from app.tests._evidence_ingress_fixtures import result
from app.tests.test_knowledge_semantic_analysis import (
    Completion,
    answer,
    knowledge_input,
    supported,
)


def _real_case(query=None):
    data = json.loads(
        (Path(__file__).parent / "fixtures/knowledge_policy_scope_diagnostic.json").read_text(
            encoding="utf-8"
        )
    )
    return knowledge_input(*data["evidence"].values(), query=query or data["question"])


def test_true_foreign_case_with_off_topic_classification_never_reaches_snapshot():
    value = _real_case()
    foreign = next(x for x in value.evidence.items if "300新币/天" in x.candidate.content.text)
    ids = [foreign.evidence_id]
    completion = Completion(
        answer(value, "新加坡出差若宿舍满房，酒店费用不超过300新币/天。", ids=ids),
        supported(ids, relevance="off_topic", checks=["rule", "rule"]),
    )
    proposed = KnowledgeQuestionAnswerStrategy(completion).propose(value)
    verified = ClaimVerifierV2(
        semantic_verifier=KnowledgeSemanticEntailmentVerifier(completion)
    ).verify(value, proposed)
    assert verified.rejected_claims[0].reason_code == "KNOWLEDGE_SEMANTIC_IRRELEVANT"
    assert VerifiedSnapshotBuilderV2().build(value, verified).snapshot is None


@pytest.mark.parametrize("specific", [False, True])
def test_real_table_conditions_produce_verified_clarification_or_selected_answer(specific):
    value = _real_case("普通员工去北京出差住宿标准是多少？" if specific else None)
    ids = [x.evidence_id for x in value.evidence.items if "table_title" in x.candidate.content.text]
    text = (
        "北京其他级别员工住宿费标准为500元。"
        if specific
        else "住宿标准按出差地区和员工级别区分，请告知地区和员工级别以确定适用标准。"
    )
    completion = Completion(
        answer(
            value,
            text,
            ids=ids,
            answer_kind="direct_answer" if specific else "clarification",
            missing_conditions=() if specific else ("出差地区", "员工级别"),
        ),
        supported(
            ids,
            relevance="answers_question" if specific else "necessary_clarification",
            checks=() if specific else ("rule", "supported"),
        ),
    )
    proposed = KnowledgeQuestionAnswerStrategy(completion).propose(value)
    verified = ClaimVerifierV2(
        semantic_verifier=KnowledgeSemanticEntailmentVerifier(completion)
    ).verify(value, proposed)
    snapshot = VerifiedSnapshotBuilderV2().build(value, verified).snapshot
    assert snapshot is not None and snapshot.verified_claims[0].text == text
    assert "Judge factual support and relevance separately" in completion.requests[1].prompt


@pytest.mark.parametrize(
    "kind,conditions,claims_count",
    [
        ("clarification", [], 1),
        ("clarification", ["region"], 0),
        ("direct_answer", ["region"], 1),
        ("insufficient", [], 1),
    ],
)
def test_inconsistent_answer_kind_is_refused_before_verification(kind, conditions, claims_count):
    value = knowledge_input()
    raw = json.loads(answer(value))
    raw.update(answer_kind=kind, missing_conditions=conditions, claims=raw["claims"] * claims_count)
    proposed = KnowledgeQuestionAnswerStrategy(Completion(json.dumps(raw))).propose(value)
    assert proposed.reason_codes == ("KNOWLEDGE_SEMANTIC_RESPONSE_INVALID",)


@pytest.mark.parametrize("allow_business", [False, True])
def test_mixed_bundle_explicit_option_never_sends_database_values_to_knowledge_model(
    allow_business,
):
    business = result(
        payload=BusinessRecordsPayload(
            columns=("customer",),
            records=(
                BusinessRecord(record_id="order-1", values={"customer": "PRIVATE_DATABASE_VALUE"}),
            ),
        ),
        tool_call_id="db-call",
        node_id="db-node",
        capability_id="business_lookup",
        source_kind="governed_database",
        source_id="sales_db",
        requirement_id="db-requirement",
        evidence_kind="business_record",
    )
    value = knowledge_input(extra_envelopes=(business,))
    ids = [
        x.evidence_id
        for x in value.evidence.items
        if isinstance(x.candidate.content, DocumentSupportContent)
    ]
    completion = Completion(answer(value, ids=ids), supported(ids, checks=["rule", "rule"]))
    proposed = KnowledgeQuestionAnswerStrategy(
        completion, allow_business_records=allow_business
    ).propose(value)
    if not allow_business:
        assert proposed.reason_codes == ("KNOWLEDGE_SEMANTIC_EVIDENCE_UNSUPPORTED",)
        assert completion.requests == []
        return
    verified = ClaimVerifierV2(
        semantic_verifier=KnowledgeSemanticEntailmentVerifier(
            completion, allow_business_records=True
        )
    ).verify(value, proposed)
    assert verified.verified_claims
    assert all("PRIVATE_DATABASE_VALUE" not in req.prompt for req in completion.requests)
    assert all(
        len(json.loads(req.prompt.split("\n", 1)[1])["EVIDENCE"]) == 1
        for req in completion.requests
    )


def _table_items(identities):
    items = {}
    for i, (file_id, table_id, revision, has_lineage) in enumerate(identities):
        content = DocumentSupportContent(
            excerpt_id=f"table-row-{i}",
            source_type="chunk",
            text=f"approved table row {i}",
            knowledge_base_id="policy",
            file_id=file_id,
            table_id=table_id,
            row_id=f"r{i}",
            knowledge_base_lineage=KnowledgeBaseEvidenceLineageV1(
                source_kind="chunk",
                kb_id="policy",
                kb_release_id=f"release-{revision}",
                content_version_id="content-v1",
                document_index_version_id=f"index-{revision}",
                document_id=file_id,
                document_revision_id=revision,
                chunk_id=f"chunk-{i}",
                content_hash="a" * 64,
            )
            if has_lineage
            else None,
        )
        items[f"evidence-{i}"] = SimpleNamespace(candidate=SimpleNamespace(content=content))
    return items


def test_table_citation_closure_uses_typed_document_table_and_release_identity_only():
    items = _table_items(
        [
            ("doc-1", "table-1", "v1", True),
            ("doc-1", "table-1", "v1", True),
            ("doc-1", "table-2", "v1", True),
            ("doc-1", "table-1", "v2", True),
            ("doc-2", "table-1", "v1", True),
            ("doc-1", "table-1", "v1", False),
            ("doc-1", None, "v1", True),
        ]
    )
    assert _close_table_citations(("evidence-0",), items) == ("evidence-0", "evidence-1")
    for item_id in ["evidence-5", "evidence-6"]:
        assert _close_table_citations((item_id,), items) == (item_id,)


def test_table_citation_closure_refuses_instead_of_exceeding_reference_budget():
    items = _table_items([("doc-1", "table-1", "v1", True)] * 33)
    with pytest.raises(_Failure, match="KNOWLEDGE_SEMANTIC_CITATION_BUDGET_EXCEEDED"):
        _close_table_citations(("evidence-0",), items)


def test_independently_supported_rows_do_not_cite_neighbouring_values():
    items = _table_items([("doc-1", "table-1", "v1", True)] * 2)
    for i, (code, strength) in enumerate((("A12X", "3"), ("B16X", "4"))):
        candidate = items[f"evidence-{i}"].candidate
        candidate.content = candidate.content.model_copy(
            update={
                "text": f"table_title: Data\nheaders: Model / Strength\nrow: Model={code}; Strength={strength}"
            }
        )
    assert _close_table_citations(("evidence-0",), items, row_claim=True) == ("evidence-0",)
    assert _close_table_citations(("evidence-0",), items) == ("evidence-0", "evidence-1")


def test_prose_identifying_one_complete_model_and_spec_row_keeps_its_sources():
    items = _table_items([("doc", "t", "v1", True)] * 3)
    for i, (model, spec, force) in enumerate(
        (("A19", "4K", "125"), ("A19", "14K", "115"), ("A19B", "4K", "110"))
    ):
        candidate = items[f"evidence-{i}"].candidate
        candidate.content = candidate.content.model_copy(
            update={
                "sheet_name": "材料",
                "row_id": f"r{i + 1}",
                "text": "table_title: 材料\nheaders: 型号 / 规格 / 载荷 N\n"
                f"row: 型号={model}; 规格={spec}; 载荷 N={force}",
            }
        )
    claim = "### 材料工作表 A19（4K）\n\n- 载荷：125 N"

    def close(text, ids=("evidence-0",)):
        return _close_table_citations(ids, items, claim_text=text)

    assert close(claim) == ("evidence-0",)
    assert close(claim.replace("A19", "A19B")) == tuple(items)
    assert close(claim.replace("4K", "14K")) == tuple(items)
    assert close(claim.replace("4K", "")) == tuple(items)
    assert close(claim, ("evidence-0", "evidence-1")) == tuple(items)
    other = items["evidence-1"].candidate
    other.content = other.content.model_copy(
        update={"text": other.content.text.replace("14K", "4K")}
    )
    assert close(claim) == tuple(items)


def test_spreadsheet_section_citations_keep_the_data_row_and_its_own_heading():
    items = _table_items([("doc-1", "materials", "v1", True)] * 4)
    prefix = "table_title: Materials\nheaders: Type / Spec / Strength / Modulus\nrow: "
    for index, text in enumerate(
        (
            "Type=First grade; Spec=; Strength=; Modulus=",
            "Type=Fiber; Spec=12K; Strength=5490; Modulus=290",
            "Type=Second grade; Spec=; Strength=; Modulus=",
            "Type=Fiber; Spec=25K; Strength=4000; Modulus=240",
        )
    ):
        candidate = items[f"evidence-{index}"].candidate
        candidate.content = candidate.content.model_copy(
            update={
                "text": prefix + text,
                "sheet_name": "Sheet",
                "source_span": f"Sheet:r{index}",
            }
        )
    assert _close_table_citations(("evidence-1",), items) == ("evidence-0", "evidence-1")
    assert _close_table_citations(("evidence-2",), items) == ("evidence-2",)
    sections = _spreadsheet_sections(items)
    with pytest.raises(_Failure, match="KNOWLEDGE_SPREADSHEET_SECTION_SCOPE_MISSING"):
        _require_spreadsheet_section_scope("Strength: 5490 MPa", ("evidence-1",), sections)
    with pytest.raises(_Failure, match="KNOWLEDGE_SPREADSHEET_SECTION_SCOPE_MISSING"):
        _require_spreadsheet_section_scope(
            "Strength: 5490 MPa。\n\nSource: First grade.", ("evidence-1",), sections
        )
    with pytest.raises(_Failure, match="KNOWLEDGE_SPREADSHEET_SECTION_SCOPE_MISSING"):
        _require_spreadsheet_section_scope(
            "First grade strength: 5490 MPa", ("evidence-1",), sections
        )
    _require_spreadsheet_section_scope(
        "First grade 12K strength: 5490 MPa", ("evidence-1",), sections
    )
