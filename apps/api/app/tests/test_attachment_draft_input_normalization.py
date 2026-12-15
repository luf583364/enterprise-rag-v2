from copy import deepcopy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1


def proposal():
    return {
        "claims": [
            {
                "source_refs": ["source"],
                "document": {"slot": "conclusion", "body": "材料有两个主题。"},
            },
            {
                "source_refs": ["source"],
                "document": {"slot": "overview", "body": "分别讨论两项内容。"},
                "items": [{"text": "主题甲"}, {"text": "主题乙"}],
            },
            {
                "source_refs": ["source"],
                "document": {"slot": "finding", "title": "发现", "body": "保留原文限定。"},
            },
        ]
    }


def test_misnested_outline_preserves_canonical_text_and_does_not_mutate_input():
    raw = proposal()
    before = deepcopy(raw)
    canonical = deepcopy(raw)
    canonical["claims"][1]["document"]["items"] = canonical["claims"][1].pop("items")
    assert (
        AttachmentAnalysisDraftV1.model_validate(raw).model_dump()
        == AttachmentAnalysisDraftV1.model_validate(canonical).model_dump()
    )
    assert raw == before


@pytest.mark.parametrize("change", ["ambiguous", "unknown"])
def test_ambiguous_or_unknown_input_is_still_rejected(change):
    raw = proposal()
    if change == "ambiguous":
        raw["claims"][1]["document"]["items"] = [{"text": "another location"}]
    else:
        raw["claims"][1]["source_chunk_ids_note"] = "not a declared field"
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate(raw)


def test_misnested_recommendations_still_expand_without_losing_items():
    raw = proposal()
    raw["claims"].append(
        {
            "source_refs": ["source"],
            "document": {"slot": "recommendation", "audience": "读者"},
            "items": [{"text": "建议甲"}, {"text": "建议乙"}],
        }
    )
    result = AttachmentAnalysisDraftV1.model_validate(raw)
    assert [
        item.document.body for item in result.claims if item.document.slot == "recommendation"
    ] == ["建议甲", "建议乙"]


def mixed_table(**changes):
    return {
        "source_refs": ["source"],
        "statement_kind": "fact",
        "source_type_column": 1,
        "record_set": {
            "title": "行动表",
            "columns": ["行动", "来源类型"],
            "rows": [["原方法甲", "原文明确"], ["新建议甲", "补充建议"], ["原方法乙", "原文明确"]],
        },
        **changes,
    }


def test_mixed_source_rows_split_without_rewriting_reordering_or_mutating():
    raw = {"claims": [mixed_table()]}
    before = deepcopy(raw)
    result = AttachmentAnalysisDraftV1.model_validate(raw)
    assert [claim.statement_kind for claim in result.claims] == ["fact", "recommendation", "fact"]
    assert [list(row) for claim in result.claims for row in claim.record_set.rows] == before[
        "claims"
    ][0]["record_set"]["rows"]
    assert all(
        claim.source_refs == ("source",) and claim.source_type_column == 1
        for claim in result.claims
    )
    assert raw == before


def test_conflicting_single_kind_or_unknown_source_label_is_not_reclassified():
    raw = mixed_table(statement_kind="recommendation")
    raw["record_set"]["rows"] = [["原方法", "原文明确"]]
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    raw["record_set"]["rows"].append(["另一项", "未知"])
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})


def test_invalid_source_label_reports_editable_row_and_allowed_values():
    raw = mixed_table()
    raw["record_set"]["rows"] = [["条件未确认", "原文未说明"]]
    with pytest.raises(ValidationError) as error:
        AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    message = str(error.value)
    assert "source_type_column=1" in message and "[0]" in message
    assert "allowed_labels=['原文明确']" in message
    raw["record_set"]["rows"][0][1] = "原文明确"
    result = AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    assert result.claims[0].record_set.rows[0][0] == "条件未确认"


def test_source_column_diagnostic_points_to_existing_classification_without_changing_data():
    raw = mixed_table(source_type_column=0)
    raw["record_set"]["rows"] = [["已登记事项", "原文明确"]]
    with pytest.raises(ValidationError, match="existing classification column is at index 1"):
        AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    assert raw["record_set"]["rows"] == [["已登记事项", "原文明确"]]


def test_mixed_expansion_does_not_raise_group_budget():
    raw = mixed_table()
    raw["record_set"]["rows"] = [
        ["action", "原文明确" if i % 2 == 0 else "补充建议"] for i in range(23)
    ]
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})


def test_combined_narrative_and_table_feedback_preserves_both_for_explicit_resubmission():
    raw = mixed_table(source_chunk_ids=["read-1"])
    raw["record_set"]["rows"] = [["先断电再检修", "原文明确"]]
    raw["document"] = {"slot": "finding", "title": "条件", "body": "仅限停机后检修，不能带电操作。"}
    original = deepcopy(raw)
    with pytest.raises(ValidationError) as caught:
        AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    assert "non-null fields: ['document', 'record_set']" in str(caught.value)
    assert "split them into two claims" in str(caught.value)
    assert raw == original
    narrative = {k: raw[k] for k in ("source_refs", "source_chunk_ids", "document")}
    table = {k: v for k, v in raw.items() if k != "document"}
    corrected = AttachmentAnalysisDraftV1.model_validate({"claims": [narrative, table]})
    assert corrected.claims[0].document.body == original["document"]["body"]
    assert corrected.claims[1].record_set.rows == (tuple(original["record_set"]["rows"][0]),)
    assert all(c.source_chunk_ids == ("read-1",) for c in corrected.claims)


@pytest.mark.parametrize("index", [0, 1])
def test_actual29_misplaced_source_column_recovers_without_changing_any_cell(index):
    raw = json.loads(
        (
            Path(__file__).parent / "fixtures" / "attachment_draft_integrated29_records.json"
        ).read_text(encoding="utf-8")
    )[index]
    before = deepcopy(raw)
    result = AttachmentAnalysisDraftV1.model_validate(raw)
    assert raw == before
    assert [claim.statement_kind for claim in result.claims] == ["fact", "recommendation"]
    assert [list(row) for claim in result.claims for row in claim.record_set.rows] == raw["claims"][
        0
    ]["record_set"]["rows"]
    assert all(
        claim.source_type_column == 3
        and not claim.record_set.supplementary_columns
        and list(claim.source_refs) == raw["claims"][0]["source_refs"]
        for claim in result.claims
    )
    assert all(
        list(claim.record_set.columns) == raw["claims"][0]["record_set"]["columns"]
        and claim.record_set.title == raw["claims"][0]["record_set"]["title"]
        for claim in result.claims
    )


def test_actual31_missing_source_column_preserves_every_row_and_explicit_kind_groups():
    raw = json.loads(
        (
            Path(__file__).parent / "fixtures" / "attachment_draft_integrated31_records.json"
        ).read_text(encoding="utf-8")
    )
    before = deepcopy(raw)
    result = AttachmentAnalysisDraftV1.model_validate(raw)
    assert raw == before
    assert [list(row) for claim in result.claims for row in claim.record_set.rows] == raw["claims"][
        0
    ]["record_set"]["rows"]
    assert [claim.statement_kind for claim in result.claims] == [
        "fact",
        "recommendation",
        "fact",
        "recommendation",
        "fact",
        "recommendation",
    ]
    assert all(
        claim.source_type_column == 3
        and list(claim.source_refs) == raw["claims"][0]["source_refs"]
        and list(claim.record_set.columns) == raw["claims"][0]["record_set"]["columns"]
        and claim.record_set.title == raw["claims"][0]["record_set"]["title"]
        for claim in result.claims
    )


@pytest.mark.parametrize("kind", [None, "fact", "recommendation"])
def test_unique_source_role_without_supplementary_metadata_uses_existing_grouping(kind):
    claim = mixed_table(
        statement_kind=kind, source_type_column=None, source_chunk_ids=["already-read"]
    )
    result = AttachmentAnalysisDraftV1.model_validate({"claims": [claim]})
    assert [item.statement_kind for item in result.claims] == ["fact", "recommendation", "fact"]
    assert all(
        item.source_type_column == 1 and item.source_chunk_ids == ("already-read",)
        for item in result.claims
    )


@pytest.mark.parametrize(
    "change", ["kind_conflict", "explicit_column", "ambiguous", "unknown", "ragged"]
)
def test_source_role_recovery_without_metadata_never_overrides_conflicts(change):
    claim = mixed_table(source_type_column=None)
    if change == "kind_conflict":
        claim["statement_kind"] = "recommendation"
        claim["record_set"]["rows"] = [["action", "原文明确"]]
    elif change == "explicit_column":
        claim["source_type_column"] = 0
    elif change == "ambiguous":
        for row in claim["record_set"]["rows"]:
            row[0] = row[1]
    elif change == "unknown":
        claim["record_set"]["rows"][0][1] = "unknown"
    else:
        claim["record_set"]["rows"][0].pop()
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate({"claims": [claim]})


def misplaced_table():
    claim = mixed_table(source_chunk_ids=["selected-chunk"])
    claim.pop("statement_kind")
    claim.pop("source_type_column")
    claim["record_set"]["supplementary_columns"] = [1]
    return claim


@pytest.mark.parametrize(
    "change",
    [
        "declared_kind",
        "declared_source",
        "ambiguous",
        "unknown",
        "bool",
        "outside",
        "ragged",
        "empty",
        "multiple",
    ],
)
def test_misplaced_source_column_never_overrides_declarations_or_guesses(change):
    claim = misplaced_table()
    if change == "declared_kind":
        claim["statement_kind"] = "recommendation"
    elif change == "declared_source":
        claim["source_type_column"] = 0
    elif change == "ambiguous":
        for row in claim["record_set"]["rows"]:
            row[0] = row[1]
    elif change == "unknown":
        claim["record_set"]["rows"][0][1] = "unknown"
    elif change == "bool":
        claim["record_set"]["supplementary_columns"] = [True]
    elif change == "outside":
        claim["record_set"]["supplementary_columns"] = [2]
    elif change == "ragged":
        claim["record_set"]["rows"][0].pop()
    elif change == "empty":
        claim["record_set"]["rows"] = []
    elif change == "multiple":
        claim["record_set"]["supplementary_columns"] = [0, 1]
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate({"claims": [claim]})


def test_misplaced_source_column_preserves_existing_group_budget():
    claim = misplaced_table()
    claim["record_set"]["rows"] = [
        ["action", "原文明确" if i % 2 == 0 else "补充建议"] for i in range(23)
    ]
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate({"claims": [claim]})


def test_mixed_label_normalization_keeps_each_rows_original_selection():
    claim = misplaced_table()
    claim["record_set"]["rows"] = [["甲", "原文明确"], ["乙", "补充建议"], ["丙", "原文明确"]]
    claim["row_source_chunk_ids"] = [["a"], ["b"], ["c"]]
    grouped = AttachmentAnalysisDraftV1.model_validate({"claims": [claim]}).claims
    assert [c.chunks_for_row(0) for c in grouped] == [("a",), ("b",), ("c",)]


def test_misplaced_source_column_single_kind_and_explicit_null_preserve_read_binding():
    claim = misplaced_table()
    claim.update(statement_kind=None, source_type_column=None)
    claim["record_set"]["rows"] = [["action", "原文明确"]] * 35
    result = AttachmentAnalysisDraftV1.model_validate({"claims": [claim]})
    assert len(result.claims) == 1 and len(result.claims[0].record_set.rows) == 35
    assert result.claims[0].statement_kind == "fact"
    assert result.claims[0].source_chunk_ids == ("selected-chunk",)


@pytest.mark.parametrize("misplaced", [False, True])
def test_recovered_source_metadata_does_not_bypass_independent_verification(misplaced):
    from datetime import timedelta
    from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
    from app.application.analysis.attachment_full_text_analysis import (
        AttachmentFullTextAnalysisCoordinator,
    )
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
    from app.tests.test_attachment_full_text_analysis import (
        _request,
        _SemanticAttachmentVerifier,
        NOW,
    )
    from app.tests.test_attachment_draft_strategy import REF

    claim = misplaced_table()
    if not misplaced:
        claim["record_set"].pop("supplementary_columns")
        claim["statement_kind"] = "fact"
    claim["source_refs"] = [REF]
    claim.pop("source_chunk_ids")
    candidate = AttachmentAnalysisDraftV1.model_validate({"claims": [claim]})
    verifier = _SemanticAttachmentVerifier(supported=False)
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=verifier)
    ).analyze(
        _request(),
        produced_at=NOW + timedelta(seconds=3),
        strategy=AttachmentDraftStrategy(candidate),
    )
    assert len(verifier.calls) == 3
    assert len(result.artifact.snapshot_result.snapshot.rejected_claims) == 3
    delivered = AttachmentFullTextDeliveryCoordinator().deliver(
        _request().evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivered.answer_view is not None
    assert not any(block.kind == "data_table" for block in delivered.answer_view.blocks)
