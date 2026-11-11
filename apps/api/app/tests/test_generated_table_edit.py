from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.application.orchestration.bounded_agent_table_edit import (
    apply_generated_table_edit,
    build_generated_table_base,
)
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.domain.agent_run.generated_table_edit import GeneratedTableEditV1


def original():
    columns = ("主题", "行动建议", "具体做法", "来源类型")
    claims = []
    for kind, rows in (
        (
            "fact",
            [
                ("原主题甲", "原行动甲", "原样保留：引文与标点。", "原文明确"),
                ("原主题乙", "原行动乙", "不可重写的第二行", "原文明确"),
            ],
        ),
        (
            "recommendation",
            [("建议主题", "建议合并行动", "同一行有两项做法，不应拆开", "补充建议")],
        ),
    ):
        claims.append(
            {
                "source_refs": ["att_current"],
                "source_chunk_ids": ["chunk_current"],
                "statement_kind": kind,
                "source_type_column": 3,
                "record_set": {"title": kind, "columns": columns, "rows": rows},
            }
        )
    return AttachmentAnalysisDraftV1.model_validate({"claims": claims})


def base(draft=None):
    draft = draft or original()
    return build_generated_table_base(
        base_ref="base-current",
        sheet_name="原工作表",
        columns=draft.claims[0].record_set.columns,
        rows=[row for claim in draft.claims for row in claim.record_set.rows],
        analysis_draft=draft,
    )


def edit(**changes):
    return GeneratedTableEditV1.model_validate(
        {
            "base_ref": "base-current",
            "row_numbers": [3, 1],
            "new_columns": ["完成标准"],
            "new_values": [["建议标准"], ["原文未给标准"]],
            **changes,
        }
    )


def test_projection_preserves_old_cells_labels_sources_and_order_without_mutating_base():
    before = base()
    saved = before.model_dump()
    result = apply_generated_table_edit(before, edit())
    assert before.model_dump() == saved
    assert before.sheet_name == "原工作表"
    assert [claim.record_set.rows[0] for claim in result.claims] == [
        (*before.rows[0].values, "原文未给标准"),
        (*before.rows[2].values, "建议标准"),
    ]
    for claim, old in zip(result.claims, (before.rows[0], before.rows[2]), strict=True):
        assert claim.record_set.columns == (*before.columns, "完成标准")
        assert claim.record_set.title == old.record_title
        assert (
            claim.source_refs,
            claim.source_chunk_ids,
            claim.statement_kind,
            claim.source_type_column,
        ) == (old.source_refs, old.source_chunk_ids, old.statement_kind, old.source_type_column)


def test_filter_preserves_distinct_row_sources_without_creating_new_claim_groups():
    raw = original().model_dump()
    raw["claims"][0]["row_source_chunk_ids"] = [["header", "first"], ["header", "second"]]
    retained = base(AttachmentAnalysisDraftV1.model_validate(raw))
    projected = apply_generated_table_edit(
        retained, GeneratedTableEditV1(base_ref=retained.base_ref, row_numbers=[2, 1])
    )
    (claim,) = projected.claims
    assert claim.row_source_chunk_ids == (("header", "first"), ("header", "second"))
    assert tuple(row.values for row in retained.rows[:2]) == claim.record_set.rows


@pytest.mark.parametrize(
    "fields",
    [{}, {"new_columns": [], "new_values": []}, {"new_columns": [], "new_values": [[], []]}],
)
def test_pure_filter_preserves_original_cells_order_and_source_metadata(fields):
    before = base()
    saved = before.model_dump()
    selection = GeneratedTableEditV1.model_validate(
        {"base_ref": before.base_ref, "row_numbers": [3, 1], **fields}
    )
    result = apply_generated_table_edit(before, selection)
    assert before.model_dump() == saved
    assert [claim.record_set.rows[0] for claim in result.claims] == [
        before.rows[0].values,
        before.rows[2].values,
    ]
    for claim, old in zip(result.claims, (before.rows[0], before.rows[2]), strict=True):
        assert claim.record_set.columns == before.columns
        assert claim.record_set.title == old.record_title
        assert claim.record_set.supplementary_columns == old.supplementary_columns
        assert (
            claim.source_refs,
            claim.source_chunk_ids,
            claim.statement_kind,
            claim.source_type_column,
        ) == (old.source_refs, old.source_chunk_ids, old.statement_kind, old.source_type_column)
    assert not hasattr(result, "verified_claims")


@pytest.mark.parametrize(
    "fields",
    [
        {"row_numbers": []},
        {"row_numbers": [1, 1]},
        {"new_values": [["invented"]]},
        {"new_values": [[]]},
        {"new_column_kinds": ["supplementary"]},
        {"new_columns": ["missing-values"]},
        {"sort_order": "descending"},
    ],
)
def test_pure_filter_rejects_empty_selection_values_kinds_or_unsupported_sort(fields):
    with pytest.raises(ValidationError):
        GeneratedTableEditV1.model_validate(
            {"base_ref": "base-current", "row_numbers": [1, 3], **fields}
        )


def test_pure_filter_retains_existing_supplementary_columns_and_duplicate_occurrences():
    raw = original().model_dump(mode="json")
    raw["claims"][0]["record_set"]["rows"].insert(
        0, deepcopy(raw["claims"][0]["record_set"]["rows"][0])
    )
    first = apply_generated_table_edit(
        base(AttachmentAnalysisDraftV1.model_validate(raw)),
        edit(
            row_numbers=[1, 2],
            new_values=[["same criterion"], ["same criterion"]],
            new_column_kinds=["supplementary"],
        ),
    )
    retained = base(first)
    result = apply_generated_table_edit(
        retained, GeneratedTableEditV1(base_ref=retained.base_ref, row_numbers=[2, 1])
    )
    assert result == first


def test_additions_are_untrusted_and_do_not_reclassify_fact_rows_as_recommendations():
    result = apply_generated_table_edit(
        base(), edit(row_numbers=[1], new_values=[["必须每周完成100次"]])
    )
    assert result.claims[0].statement_kind == "fact"
    assert result.claims[0].record_set.rows[0][3:] == ("原文明确", "必须每周完成100次")
    assert not hasattr(result, "verified_claims")


@pytest.mark.parametrize(
    "change",
    [
        {"row_numbers": [1, 1]},
        {"row_numbers": [0, 1]},
        {"row_numbers": [True, 1]},
        {"new_values": [["missing second row"]]},
        {"new_values": [["one", "two"], ["one", "two"]]},
        {"new_columns": ["same", "same"]},
        {"old_cells": [["rewrite"]]},
        {"sheet_name": "renamed"},
    ],
)
def test_edit_contract_rejects_ambiguous_shapes_or_old_cell_writes(change):
    with pytest.raises(ValidationError):
        edit(**change)


@pytest.mark.parametrize(
    "values,widths", [([["a", "b"]], "[2]"), ([["old", "a"], ["old", "b"]], "[2, 2]")]
)
def test_shape_feedback_explains_only_appended_cells(values, widths):
    with pytest.raises(ValidationError) as caught:
        edit(new_values=values)
    message = caught.value.errors(include_input=False)[0]["msg"]
    assert "expected 2 rows with 1 new values each" in message
    assert f"widths {widths}" in message
    assert "not original cells or row labels" in message
    assert (
        "only the new_columns values"
        in GeneratedTableEditV1.model_json_schema()["properties"]["new_values"]["description"]
    )


def test_integrated26_row_kinds_replay_is_rejected_with_column_semantics():
    # Actual second main-call arguments, integrated26-3; no provider call or repair.
    raw = {
        "base_ref": "generated-fbca5e333db0384cca72e7b94641577b30b790cea4c2e0a2dd947fa00ccdd285",
        "row_numbers": [4, 5, 9, 10],
        "new_columns": ["完成标准"],
        "new_values": [
            ["能够用第三视角把一段经历讲述得生动、有身临其境之感，而不是生涩无感"],
            ["做到定期写信、把自己的想法表达出来，让别人知道自己的真实想法"],
            ["遇事能先用概率视角判断，而不是仅凭个人经历对某一群体下普遍结论"],
            ["将复述经历与写信固化为定期进行的日常练习，做到持续输出"],
        ],
        "new_column_kinds": ["source_bound", "source_bound", "supplementary", "supplementary"],
    }
    saved = deepcopy(raw)
    with pytest.raises(ValidationError) as caught:
        GeneratedTableEditV1.model_validate(raw)
    assert raw == saved
    message = caught.value.errors(include_input=False)[0]["msg"]
    assert "expected 1 kinds" in message and "received 4" in message
    for text in (
        "not per selected row",
        "every new cell",
        "explicitly choose supplementary",
        "Do not take the first row's kind",
        "original cells still require verification",
    ):
        assert text in message
        assert (
            text
            in GeneratedTableEditV1.model_json_schema()["properties"]["new_column_kinds"][
                "description"
            ]
        )


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"base_ref": "forged-base"}, "BASE_MISMATCH"),
        ({"row_numbers": [1, 4]}, "ROW_OUT_OF_RANGE"),
        ({"new_columns": ["主题"]}, "COLUMNS_CONFLICT"),
        (
            {"new_columns": ["a", "b", "c", "d", "e"], "new_values": [["x"] * 5] * 2},
            "COLUMNS_CONFLICT",
        ),
    ],
)
def test_projection_rejects_forged_base_out_of_range_or_column_changes(change, reason):
    with pytest.raises(ValueError, match=reason):
        apply_generated_table_edit(base(), edit(**change))


def test_base_binds_only_actual_delivered_ordered_rows_and_retains_duplicate_occurrences():
    draft = original()
    rows = [draft.claims[0].record_set.rows[0], draft.claims[1].record_set.rows[0]]
    value = build_generated_table_base(
        base_ref="b",
        sheet_name="sheet",
        columns=draft.claims[0].record_set.columns,
        rows=rows,
        analysis_draft=draft,
    )
    assert len(value.rows) == 2
    for bad_rows in ([rows[1], rows[0]], [(*rows[0][:-1], "补充建议")], [rows[0], rows[0]]):
        with pytest.raises(ValueError, match="BASE_ROW_UNBOUND"):
            build_generated_table_base(
                base_ref="b",
                sheet_name="sheet",
                columns=draft.claims[0].record_set.columns,
                rows=bad_rows,
                analysis_draft=draft,
            )
    raw = draft.model_dump(mode="json")
    raw["claims"][0]["record_set"]["rows"].insert(
        0, deepcopy(raw["claims"][0]["record_set"]["rows"][0])
    )
    duplicate = base(AttachmentAnalysisDraftV1.model_validate(raw))
    result = apply_generated_table_edit(
        duplicate, edit(row_numbers=[1, 2], new_values=[["first"], ["second"]])
    )
    assert len(result.claims) == 1 and len(result.claims[0].record_set.rows) == 2
    assert result.claims[0].record_set.rows[0][:-1] == result.claims[0].record_set.rows[1][:-1]


def test_base_rejects_equal_cells_with_ambiguous_source_bindings():
    raw = original().model_dump(mode="json")
    other = deepcopy(raw["claims"][0])
    other["source_refs"] = ["att_different"]
    raw["claims"].append(other)
    with pytest.raises(ValueError, match="BASE_ROW_UNBOUND"):
        base(AttachmentAnalysisDraftV1.model_validate(raw))


def test_projection_reuses_existing_row_and_claim_budgets():
    raw = original().model_dump(mode="json")
    raw["claims"][0]["record_set"]["rows"] *= 18
    raw["claims"] = raw["claims"][:1]
    large = base(AttachmentAnalysisDraftV1.model_validate(raw))
    result = apply_generated_table_edit(
        large,
        edit(row_numbers=list(range(36, 0, -1)), new_values=[[str(i)] for i in range(36, 0, -1)]),
    )
    assert len(result.claims) == 1 and len(result.claims[0].record_set.rows) == 36
    assert [row[-1] for row in result.claims[0].record_set.rows] == [str(i) for i in range(1, 37)]


def test_projection_does_not_expand_existing_claim_group_or_text_limits():
    from app.domain.agent_run.generated_table_edit import GeneratedTableBaseV1

    single = base()
    rows = [
        single.rows[0].model_copy(update={"record_title": f"group-{index}"}) for index in range(23)
    ]
    many_groups = GeneratedTableBaseV1(
        base_ref=single.base_ref, sheet_name=single.sheet_name, columns=single.columns, rows=rows
    )
    with pytest.raises(ValidationError):
        apply_generated_table_edit(
            many_groups, edit(row_numbers=list(range(1, 24)), new_values=[["x"]] * 23)
        )
    with pytest.raises(ValidationError, match="text budget"):
        apply_generated_table_edit(single, edit(row_numbers=[1], new_values=[["x" * 16000]]))


def test_supplementary_additions_preserve_fact_and_recommendation_cells_and_prefix_once():
    before = base()
    result = apply_generated_table_edit(
        before,
        edit(
            new_column_kinds=["supplementary"],
            new_values=[["补充建议：每周一次"], ["连续完成四周"]],
        ),
    )
    for claim, original_row in zip(result.claims, (before.rows[0], before.rows[2]), strict=True):
        record = claim.record_set
        assert record.rows[0][:-1] == original_row.values
        assert record.supplementary_columns == (4,)
        assert claim.statement_kind == "recommendation"
        assert claim.source_type_column == 3
        assert record.rows[0][-1].startswith("补充建议：")
        assert record.rows[0][-1].count("补充建议：") == 1
    assert result.claims[0].record_set.rows[0][3] == "原文明确"
    assert result.claims[1].record_set.rows[0][3] == "补充建议"


def test_second_append_retains_prior_mixed_metadata_and_every_existing_cell():
    first = apply_generated_table_edit(base(), edit(new_column_kinds=["supplementary"]))
    retained = build_generated_table_base(
        base_ref="revision-two",
        sheet_name="原工作表",
        columns=first.claims[0].record_set.columns,
        rows=[row for claim in first.claims for row in claim.record_set.rows],
        analysis_draft=first,
    )
    second = apply_generated_table_edit(
        retained,
        edit(
            base_ref=retained.base_ref,
            row_numbers=[2, 1],
            new_columns=["复查方式"],
            new_column_kinds=["supplementary"],
            new_values=[["保留练习记录"], ["自查一次"]],
        ),
    )
    assert all(claim.record_set.supplementary_columns == (4, 5) for claim in second.claims)
    assert [claim.record_set.rows[0][:-1] for claim in second.claims] == [
        row.values for row in retained.rows
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"supplementary_columns": [0]},
        {"supplementary_columns": [3]},
        {"new_column_kinds": ["supplementary", "supplementary"]},
    ],
)
def test_edit_cannot_mark_old_cells_or_source_column_as_supplementary(change):
    with pytest.raises(ValidationError):
        edit(**change)


@pytest.mark.parametrize("value", ["补充建议：", "补充建议：   "])
def test_supplementary_prefix_without_content_is_not_a_proposal(value):
    with pytest.raises(ValidationError, match="nonempty content"):
        apply_generated_table_edit(
            base(), edit(row_numbers=[1], new_column_kinds=["supplementary"], new_values=[[value]])
        )


def test_mixed_record_contract_rejects_wrong_kind_source_column_or_missing_prefix():
    raw = apply_generated_table_edit(base(), edit(new_column_kinds=["supplementary"])).model_dump(
        mode="json"
    )
    for change in ("source_column", "no_prefix", "fact_kind", "duplicate_column", "out_of_range"):
        changed = deepcopy(raw)
        claim = changed["claims"][0]
        if change == "source_column":
            claim["record_set"]["supplementary_columns"] = [3]
            claim["record_set"]["rows"][0][3] = "补充建议：原文明确"
        elif change == "no_prefix":
            claim["record_set"]["rows"][0][4] = "完成四周"
        elif change == "fact_kind":
            claim["statement_kind"] = "fact"
        elif change == "duplicate_column":
            claim["record_set"]["supplementary_columns"] = [4, 4]
        else:
            claim["record_set"]["supplementary_columns"] = [7]
        with pytest.raises(ValidationError):
            AttachmentAnalysisDraftV1.model_validate(changed)


def test_empty_supplementary_metadata_keeps_original_canonical_claim_text():
    import json

    record = original().claims[0].record_set
    expected = json.dumps(
        {"title": record.title, "columns": record.columns, "rows": record.rows},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    assert record.claim_text == expected
    assert type(record).model_validate_json(expected).claim_text == expected


@pytest.mark.parametrize("pure_filter", [False, True])
def test_mixed_rows_still_pass_independent_verifier_and_rejected_facts_never_reach_delivery(
    pure_filter,
):
    import json
    from datetime import timedelta
    from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
    from app.application.analysis.attachment_full_text_analysis import (
        AttachmentFullTextAnalysisCoordinator,
    )
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.application.analysis.attachment_semantic_entailment_verifier import (
        AttachmentSemanticEntailmentVerifier,
    )
    from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
    from app.tests.test_attachment_full_text_analysis import _request
    from app.tests._evidence_ingress_fixtures import NOW
    from app.tests.test_attachment_semantic_entailment_verifier import checklist_response

    raw = original().model_dump(mode="json")
    for claim in raw["claims"]:
        claim["source_refs"] = ["att_" + "a" * 32]
        claim["source_chunk_ids"] = None
    before = base(AttachmentAnalysisDraftV1.model_validate(raw))
    proposed = apply_generated_table_edit(
        before,
        edit(
            row_numbers=[1, 2, 3],
            new_column_kinds=["supplementary"],
            new_values=[
                ["连续练习四周"],
                ["原文已强制每日100次，HR负责审批"],
                ["每周保留一次记录"],
            ],
        ),
    )
    if pure_filter:
        # Controlled synthetic base: filtering must not confer verification on
        # the source assertions or existing supplementary cells.
        retained = base(proposed)
        proposed = apply_generated_table_edit(
            retained, GeneratedTableEditV1(base_ref=retained.base_ref, row_numbers=[3, 2, 1])
        )

    class Verdicts:
        prompts = []

        def complete(self, request):
            self.prompts.append(request.prompt)
            payload = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            if payload.get("task") == "request_coverage":
                from app.tests.test_attachment_full_text_analysis import _covered_response

                return _covered_response(payload)
            record = payload["claim"]["content"]
            assert record["supplementary_columns"] == [4]
            assert "原文明确 content still requires source support" in request.prompt
            # Controlled verdicts exercise the real verifier/Delivery boundary;
            # this is not a live-model truth assessment of the synthetic rows.
            rejected = "原文已强制" in record["rows"][0][-1]
            result = json.loads(
                checklist_response(
                    '{"outcome":"supported","evidence_scope":"supplied_group"}', request
                )
            )
            if rejected:
                unit = next(u for u in payload["review_units"] if "原文已强制" in u["text"])
                decision = next(d for d in result["units"] if d["id"] == unit["id"])
                decision.update(
                    verdict="unsupported",
                    reason="insufficient",
                    evidence=[],
                    gap="The source does not impose this duty.",
                    fact_fragment=unit["text"],
                )
                result["outcome"] = "unsupported"
            return json.dumps(result)

    completion = Verdicts()
    request = _request()
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(
            semantic_verifier=AttachmentSemanticEntailmentVerifier(
                completion, max_output_tokens=4096
            )
        )
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(proposed)
    )
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert len(completion.prompts) == 4
    assert delivery.answer_view is not None and delivery.answer_view.status == "partial"
    rows = [
        tuple(cell.value for cell in row.cells)
        for block in delivery.answer_view.blocks
        if block.kind == "data_table"
        for row in block.rows
    ]
    assert rows == [
        (*before.rows[0].values, "补充建议：连续练习四周"),
        (*before.rows[2].values, "补充建议：每周保留一次记录"),
    ]
    assert len(result.artifact.snapshot_result.snapshot.rejected_claims) == 1
