"""Literal edit reconstruction and explicit limits, without runtime integration."""

import pytest

from app.domain.analysis import revision_text_diff
from app.domain.analysis.revision_text_diff import (
    MAX_REVISION_DIFF_CHARACTERS,
    compare_revision_text,
)


@pytest.mark.parametrize(
    ("left", "right", "kind"),
    [
        ("", "", None),
        ("原文\r\n保持", "原文\r\n保持", None),
        ("前后", "前新增后", "insert"),
        ("前删除后", "前后", "delete"),
        ("甲😀旧规定\r\n末", "甲😀新规定\r\n末", "replace"),
        ("old one\nunchanged\nold two", "new one\nunchanged\nnew two", "replace"),
        ("", "完整文本", "insert"),
        ("完整文本", "", "delete"),
    ],
)
def test_literal_diff_reconstructs_original_order_and_offsets(left, right, kind):
    result = compare_revision_text(left, right)
    assert (result.left_text, result.right_text) == (left, right)
    assert result.algorithm == "bounded_line.v1"
    if kind is None:
        assert result.outcome == "unchanged" and result.hunks == ()
        return
    assert result.outcome == "changed" and result.hunks
    restored, cursor = [], 0
    for hunk in result.hunks:
        assert hunk.kind == kind
        assert left[hunk.left_start : hunk.left_end] == hunk.left_text
        assert right[hunk.right_start : hunk.right_end] == hunk.right_text
        assert hunk.left_start >= cursor
        restored.extend((left[cursor : hunk.left_start], hunk.right_text))
        cursor = hunk.left_end
    restored.append(left[cursor:])
    assert "".join(restored) == right
    if "😀" in left:
        assert result.hunks[0].left_start == result.hunks[0].right_start == 2
    if "unchanged" in left:
        assert len(result.hunks) == 2
        assert all("unchanged" not in hunk.left_text for hunk in result.hunks)


def test_maximum_input_trims_shared_content_before_matching():
    shared = "a" * (MAX_REVISION_DIFF_CHARACTERS - 1)
    left, right = shared + "x", shared + "y"
    result = compare_revision_text(left, right)
    assert len(result.hunks) == 1
    assert (result.hunks[0].left_text, result.hunks[0].right_text) == ("x", "y")


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("a\n" * 501, "b\n" * 501),
        ("a" * 50_001, "b" * 50_001),
    ],
    ids=["line-product", "work-characters"],
)
def test_work_limits_refuse_before_starting_adversarial_match(monkeypatch, left, right):
    def forbidden(*args, **kwargs):
        pytest.fail("matcher must not run beyond the work limits")

    monkeypatch.setattr(revision_text_diff, "SequenceMatcher", forbidden)
    with pytest.raises(ValueError, match="REVISION_TEXT_DIFF_WORK_LIMIT"):
        compare_revision_text(left, right)


@pytest.mark.parametrize("overlong_side", ["left", "right"])
def test_oversized_side_refused_before_text_matching(overlong_side):
    inputs = {"left_text": "", "right_text": ""}
    inputs[f"{overlong_side}_text"] = "x" * (MAX_REVISION_DIFF_CHARACTERS + 1)
    with pytest.raises(ValueError, match="REVISION_TEXT_DIFF_SIZE_LIMIT"):
        compare_revision_text(**inputs)


def test_non_text_input_refused_without_coercing_source_values():
    with pytest.raises(TypeError, match="REVISION_TEXT_DIFF_INPUT_INVALID"):
        compare_revision_text(b"left", "right")
