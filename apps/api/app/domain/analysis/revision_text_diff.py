"""Bounded literal text comparison, with no source or authorization claims.

The line matcher preserves non-equal opcodes, not a shortest edit script.
Offsets count Python Unicode characters in the unmodified input strings.
"""

from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import accumulate
from typing import Literal

MAX_REVISION_DIFF_CHARACTERS = 200_000
# Hard bounds on the trimmed region are checked before SequenceMatcher. With
# autojunk disabled, repeated lines can require quadratic pair matching.
MAX_REVISION_DIFF_LINE_PRODUCT = 250_000
MAX_REVISION_DIFF_WORK_CHARACTERS = 100_000


@dataclass(frozen=True, slots=True)
class RevisionTextDiffHunk:
    kind: Literal["insert", "delete", "replace"]
    left_start: int
    left_end: int
    right_start: int
    right_end: int
    left_text: str
    right_text: str


@dataclass(frozen=True, slots=True)
class RevisionTextDiff:
    left_text: str
    right_text: str
    outcome: Literal["unchanged", "changed"]
    hunks: tuple[RevisionTextDiffHunk, ...]
    algorithm: Literal["bounded_line.v1"] = "bounded_line.v1"


def compare_revision_text(left_text: str, right_text: str) -> RevisionTextDiff:
    """Compare explicit left/right inputs without normalization or reordering.

    Each side is limited before disjoint prefix/suffix scans. The trimmed line
    count product and total characters cap matching work before it starts; an
    oversized difference is refused, never replaced by a coarse success.
    Empty strings are valid inputs to this literal primitive; source completeness
    and business-date admission belong to later contracts.
    """
    if not isinstance(left_text, str) or not isinstance(right_text, str):
        raise TypeError("REVISION_TEXT_DIFF_INPUT_INVALID")
    if max(len(left_text), len(right_text)) > MAX_REVISION_DIFF_CHARACTERS:
        raise ValueError("REVISION_TEXT_DIFF_SIZE_LIMIT")
    shared_length = min(len(left_text), len(right_text))
    prefix = 0
    while prefix < shared_length and left_text[prefix] == right_text[prefix]:
        prefix += 1
    if prefix == len(left_text) == len(right_text):
        return RevisionTextDiff(left_text, right_text, "unchanged", ())
    suffix = 0
    while (
        suffix < shared_length - prefix
        and left_text[len(left_text) - suffix - 1] == right_text[len(right_text) - suffix - 1]
    ):
        suffix += 1
    left_end, right_end = len(left_text) - suffix, len(right_text) - suffix
    removed, inserted = left_text[prefix:left_end], right_text[prefix:right_end]
    if len(removed) + len(inserted) > MAX_REVISION_DIFF_WORK_CHARACTERS:
        raise ValueError("REVISION_TEXT_DIFF_WORK_LIMIT")
    left_lines, right_lines = removed.splitlines(keepends=True), inserted.splitlines(keepends=True)
    if len(left_lines) * len(right_lines) > MAX_REVISION_DIFF_LINE_PRODUCT:
        raise ValueError("REVISION_TEXT_DIFF_WORK_LIMIT")
    left_offsets = (0, *accumulate(map(len, left_lines)))
    right_offsets = (0, *accumulate(map(len, right_lines)))
    hunks = []
    for kind, left_from, left_to, right_from, right_to in SequenceMatcher(
        None,
        left_lines,
        right_lines,
        autojunk=False,
    ).get_opcodes():
        if kind == "equal":
            continue
        left_start, left_stop = prefix + left_offsets[left_from], prefix + left_offsets[left_to]
        right_start, right_stop = (
            prefix + right_offsets[right_from],
            prefix + right_offsets[right_to],
        )
        hunks.append(
            RevisionTextDiffHunk(
                kind,
                left_start,
                left_stop,
                right_start,
                right_stop,
                left_text[left_start:left_stop],
                right_text[right_start:right_stop],
            )
        )
    return RevisionTextDiff(left_text, right_text, "changed", tuple(hunks))
