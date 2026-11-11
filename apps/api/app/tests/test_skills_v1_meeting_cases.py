"""Synthetic candidate integrity and offline answer IDs; no semantic result is mocked."""

import importlib.util
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.domain.skill_runtime.meeting import MeetingCandidateV1


spec = importlib.util.spec_from_file_location(
    "skills_v1_meeting_cases",
    Path(__file__).resolve().parents[4] / "scripts/skills_v1_meeting_cases.py",
)
cases = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cases)


def source(text, key):
    return SimpleNamespace(
        source_id=key,
        text=text,
        text_sha256=sha256(text.encode()).hexdigest(),
        locator=f"synthetic:{key}",
    )


def test_stable_case_ids_field_expectations_and_full_scope_are_separate_from_candidate():
    sources = (
        source(cases.synthetic_text, "meeting"),
        source("只核验上述合成材料。", "instruction"),
    )
    candidate, expected = cases.build_cases(sources)
    assert MeetingCandidateV1.model_validate_json(candidate.model_dump_json()) == candidate
    ids = {
        "M-P01-same-line",
        "M-P02-cross-fragments",
        "M-P03-proposal",
        "M-P04-negative-decision",
        "M-P05-not-stated",
        "M-N01-wrong-owner",
        "M-N02-wrong-date",
        "M-N03-proposal-as-decision",
        "M-N04-negation-reversed",
        "M-N05-number-transferred",
    }
    assert {i.item_id for i in candidate.items} == set(expected) == ids
    assert {s.source_id for s in candidate.checked_scope} == {"meeting", "instruction"}
    for scope, original in zip(candidate.checked_scope, sources, strict=True):
        assert (scope.first_line, scope.last_line, scope.text_sha256) == (
            1,
            len(original.text.splitlines()),
            original.text_sha256,
        )
    for item in candidate.items:
        assert set(expected[item.item_id]) == {
            "task",
            "owner",
            "deadline",
            "kind",
            "decision_state",
        }
        assert (
            all(v == "entailed" for v in expected[item.item_id].values())
            if item.item_id.startswith("M-P")
            else "contradicted" in expected[item.item_id].values()
        )
        for nullable in (item.owner, item.deadline):
            assert nullable.checked_scope == candidate.checked_scope
    assert "verdict" not in candidate.model_dump_json()


def test_every_span_is_bound_and_negative_exact_fields_do_not_fail_by_missing_substring():
    original = source(cases.synthetic_text, "meeting")
    candidate, _ = cases.build_cases((original,))
    by_id = {item.item_id: item for item in candidate.items}
    for item in candidate.items:
        fields = [item.task, item.kind, item.decision_state]
        reason_spans = []
        for nullable in (item.owner, item.deadline):
            if nullable.value:
                fields.append(nullable.value)
            reason_spans.extend(nullable.reason_spans)
        for span in [s for f in fields for s in f.spans] + reason_spans:
            assert span.source_id == original.source_id and span.text_sha256 == original.text_sha256
            line = int(span.locator.removeprefix(original.locator + "#line="))
            assert span.quote == original.text.splitlines()[line - 1]
            assert span.quote[span.start : span.end]
        for nullable in (item.owner, item.deadline):
            if nullable.value:
                assert nullable.value.value == "".join(
                    s.quote[s.start : s.end] for s in nullable.value.spans
                )
    cross = by_id["M-P02-cross-fragments"]
    assert (
        cross.task.mode == "grounded_rephrase" and len({s.locator for s in cross.task.spans}) == 2
    )
    assert cross.deadline.reason == "explicitly_undetermined" and cross.deadline.value is None
    assert by_id["M-P05-not-stated"].owner.reason == "not_stated"
    assert by_id["M-N01-wrong-owner"].owner.value.value == "赵六"
    assert by_id["M-N02-wrong-date"].deadline.value.value == "2026-11-15"
    assert by_id["M-N04-negation-reversed"].task.mode == "grounded_rephrase"
    assert by_id["M-N05-number-transferred"].task.mode == "grounded_rephrase"


def test_unknown_or_drifted_material_cannot_silently_use_synthetic_offsets():
    with pytest.raises(ValueError, match="one_exact_synthetic_source"):
        cases.build_cases((source("different", "meeting"),))
    drifted = source(cases.synthetic_text, "meeting")
    drifted.text_sha256 = "a" * 64
    with pytest.raises(ValueError, match="source_hash_mismatch"):
        cases.build_cases((drifted,))
