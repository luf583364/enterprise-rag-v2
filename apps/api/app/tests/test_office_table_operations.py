"""Deterministic transformation checks only; these do not establish file or Agent acceptance."""

from copy import deepcopy
from datetime import date

import pytest

from app.infrastructure.office_table_operations import (
    SourceRow,
    Table,
    concat_tables,
    left_enrich,
    reconcile_tables,
)


def table(columns, rows, ref="input"):
    return Table(
        tuple(columns),
        tuple(
            SourceRow(dict(zip(columns, values)), ref, "Sheet1", i + 2)
            for i, values in enumerate(rows)
        ),
    )


def test_concat_preserves_records_types_column_union_and_origin():
    a = table(["编号", "金额"], [["001", 0], ["001", False]], "a")
    b = table(["ID", "日期"], [[1, date(2026, 10, 23)]], "b")
    before = deepcopy((a, b))
    result = concat_tables([a, b], mappings=[{}, {"ID": "编号"}])
    assert result.verification_state == "unverified"
    assert result.table.columns == ("编号", "金额", "日期")
    assert len(result.table.rows) == 3
    assert result.table.rows[0].values == {"编号": "001", "金额": 0, "日期": None}
    assert result.table.rows[1].values["金额"] is False
    assert result.table.rows[2].values == {"编号": 1, "金额": None, "日期": date(2026, 10, 23)}
    assert (
        result.table.rows[2].source_ref,
        result.table.rows[2].sheet,
        result.table.rows[2].row_number,
    ) == ("b", "Sheet1", 2)
    assert (a, b) == before


def test_concat_never_infers_renames_and_supports_empty_tables():
    result = concat_tables([table(["id"], []), table(["编号"], [["a"]])])
    assert result.table.columns == ("id", "编号")
    assert result.table.rows[0].values == {"id": None, "编号": "a"}
    assert concat_tables([]).table == Table((), ())


def test_left_enrich_keeps_base_duplicates_order_and_all_source_conflicts():
    base = table(["id", "keep"], [["a", 1], ["b", 2], ["a", 3], ["missing", 4], ["", 5]], "base")
    source = table(["key", "value"], [["a", 10], ["b", 20], ["b", 30], [None, 90]], "source")
    result = left_enrich(base, source, keys={"id": "key"}, mapping={"value": "added"})
    assert [r.values["added"] for r in result.table.rows] == [10, None, 10, None, None]
    assert [r.row_number for r in result.table.rows] == [2, 3, 4, 5, 6]
    assert [r.values["keep"] for r in result.table.rows] == [1, 2, 3, 4, 5]
    conflict = next(i for i in result.issues if i.code == "source_conflict")
    assert [r.values["id"] for r in conflict.rows] == ["b"]
    shared_conflict = result.issues[conflict.related_issue_index]
    assert shared_conflict.code == "duplicate_key" and shared_conflict.side == "source"
    assert [r.values.get("value") for r in shared_conflict.rows] == [20, 30]
    assert {i.side for i in result.issues if i.code == "duplicate_key"} == {"base", "source"}
    assert len(result.changes) == 2
    assert [(a.row_number, b.row_number) for a, b in result.matches] == [(2, 2), (4, 2)]
    assert result.changes[0].source.source_ref == "source"
    assert result.changes[0].base.values == base.rows[0].values


def test_composite_keys_are_exact_and_type_sensitive():
    values = [True, 1, 1.0, "1", "001", " a", "a", "A", 0, False]
    base = table(["key", "part"], [[v, "x"] for v in values] + [[1, "y"]])
    source = table(["k", "p", "data"], [[v, "x", i] for i, v in enumerate(values)] + [[1, "y", 99]])
    result = left_enrich(base, source, keys={"key": "k", "part": "p"}, mapping={"data": "result"})
    assert [r.values["result"] for r in result.table.rows] == [*range(10), 99]
    assert not result.issues
    assert len(result.matches) == 11


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("append", [None, "", 0, False, "old"]),
        ("fill_empty", [7, 7, 0, False, "old"]),
        ("overwrite", [7, 7, 7, 7, 7]),
    ],
)
def test_existing_values_require_explicit_write_mode(mode, expected):
    base = table(["id", "value"], [[i, v] for i, v in enumerate([None, "", 0, False, "old"])])
    source = table(["key", "data", "extra"], [[i, 7, "new"] for i in range(5)], "source")
    before = deepcopy((base, source))
    result = left_enrich(
        base, source, keys={"id": "key"}, mapping={"data": "value", "extra": "added"}, mode=mode
    )
    assert [r.values["value"] for r in result.table.rows] == expected
    assert [r.values["added"] for r in result.table.rows] == ["new"] * 5
    if mode == "append":
        conflicts = [i for i in result.issues if i.code == "existing_column_preserved"]
        assert len(conflicts) == 5 and conflicts[0].rows[1].values["data"] == 7
        assert (
            result.table.rows[2].values["value"] == 0
            and result.table.rows[3].values["value"] is False
        )
    assert (base, source) == before
    assert len(result.matches) == 5


def test_reconcile_retains_left_and_traces_differences_without_pairing_duplicates():
    left = table(
        ["id", "v"],
        [["same", 3], ["diff", 4], ["type", 1], ["dup", 2], ["dup", 3], ["L", 0], [None, 9]],
        "left",
    )
    right = table(
        ["key", "value"],
        [["same", 3], ["diff", 5], ["type", True], ["dup", 7], ["R", 0], ["", 9]],
        "right",
    )
    result = reconcile_tables(left, right, keys={"id": "key"}, mapping={"v": "value"})
    assert result.table == left and result.table is not left
    assert {i.code for i in result.issues} == {
        "duplicate_key",
        "empty_key",
        "left_only",
        "right_only",
        "value_difference",
        "type_mismatch",
    }
    differences = [i for i in result.issues if i.code in ("type_mismatch", "value_difference")]
    assert len(differences) == 2
    assert all(i.fields == ("v", "value") for i in differences)
    assert all([r.source_ref for r in i.rows] == ["left", "right"] for i in differences)
    assert result.verification_state == "unverified"
    assert [a.values["id"] for a, _ in result.matches] == ["same", "diff", "type"]
    assert all(a.source_ref == "left" and b.source_ref == "right" for a, b in result.matches)


def test_reconcile_key_type_mismatch_does_not_coerce_or_invent_matches():
    left = table(["id", "v"], [["001", 1]])
    right = table(["id", "v"], [[1, 1]])
    result = reconcile_tables(left, right, keys={"id": "id"}, mapping={"v": "v"})
    assert [i.code for i in result.issues] == [
        "left_only",
        "key_type_mismatch",
        "right_only",
        "key_type_mismatch",
    ]
    assert not result.matches


def test_enrich_type_mismatch_has_no_inferred_entity_match():
    left = table(["id"], [["001"], [True]], "left")
    right = table(["key", "v"], [[1, "one"]], "right")
    result = left_enrich(left, right, keys={"id": "key"}, mapping={"v": "extra"})
    assert [i.code for i in result.issues] == ["unmatched_key", "key_type_mismatch"] * 2
    assert not result.matches
    assert [r.values["id"] for r in result.table.rows] == ["001", True]
    assert all(r.values["extra"] is None for r in result.table.rows)


def test_unchanged_unique_matches_are_retained_without_fabricated_changes():
    left = table(["id", "v"], [["a", 3], ["a", 3]], "left")
    right = table(["key", "value"], [["a", 3]], "right")
    result = left_enrich(left, right, keys={"id": "key"}, mapping={"value": "v"}, mode="overwrite")
    assert len(result.matches) == 2
    assert not result.changes
    assert [pair[0].row_number for pair in result.matches] == [2, 3]
    assert [i.code for i in result.issues] == ["duplicate_key"]


def test_invalid_mapping_and_colliding_renames_fail_before_transform():
    a = table(["id", "v"], [[1, 2]])
    with pytest.raises(ValueError, match="mapping"):
        left_enrich(a, a, keys={"missing": "id"}, mapping={"v": "extra"})
    with pytest.raises(ValueError, match="mapping"):
        left_enrich(a, a, keys={"id": "id"}, mapping={"id": "same", "v": "same"})
    with pytest.raises(ValueError, match="collision"):
        concat_tables([a], mappings=[{"id": "v"}])


def test_empty_inputs_and_invalid_keys_do_not_discard_base_rows():
    base = table(["id"], [[None], [float("nan")], [[1, 2]]])
    empty = table(["key", "v"], [])
    result = left_enrich(base, empty, keys={"id": "key"}, mapping={"v": "added"})
    assert len(result.table.rows) == 3
    assert [i.code for i in result.issues] == ["empty_key", "invalid_key_type", "invalid_key_type"]
    assert all(r.values["added"] is None for r in result.table.rows)


def test_many_duplicate_keys_keep_linear_evidence_and_all_original_sources():
    base = table(["id", "value"], [["a", i] for i in range(1000)], "base")
    source = table(["key", "value"], [["a", i] for i in range(1000)], "source")
    result = left_enrich(base, source, keys={"id": "key"}, mapping={"value": "added"})
    assert len(result.table.rows) == 1000
    assert all(r.values["added"] is None for r in result.table.rows)
    assert not result.matches and not result.changes
    conflicts = [i for i in result.issues if i.code == "source_conflict"]
    assert len(conflicts) == 1000
    assert sum(len(i.rows) for i in result.issues) <= 2 * (len(base.rows) + len(source.rows))
    assert [i.rows[0].row_number for i in conflicts] == list(range(2, 1002))
    references = {i.related_issue_index for i in conflicts}
    assert len(references) == 1 and None not in references
    shared = result.issues[references.pop()]
    assert shared.code == "duplicate_key" and shared.side == "source"
    assert [r.values["value"] for r in shared.rows] == list(range(1000))
    assert all(r.source_ref == "source" and r.sheet == "Sheet1" for r in shared.rows)


def test_frozen_key_baseline_requires_same_rows_in_same_order():
    baseline = table(["id"], [["a"], ["b"]], "base")
    reordered = Table(baseline.columns, tuple(reversed(baseline.rows)))
    source = table(["id", "value"], [["a", 1]], "source")
    with pytest.raises(ValueError, match="key_baseline_identity_mismatch"):
        left_enrich(
            reordered, source, keys={"id": "id"}, mapping={"value": "added"}, key_baseline=baseline
        )
