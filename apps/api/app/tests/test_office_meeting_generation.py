"""Compact generation never supplies source identity or weakens the public candidate."""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))
from skills_v1_meeting_cases import build_cases, synthetic_text
from app.tests.test_office_skill_runtime import source
from app.domain.skill_runtime.meeting import MeetingCandidateV1
from app.infrastructure.office_meeting_execution import expand_generation, generation_schema


def compact_case():
    sources = (source(synthetic_text),)
    candidate, _ = build_cases(sources)

    def disambiguate(value):
        if isinstance(value, list):
            for item in value:
                disambiguate(item)
        elif isinstance(value, dict):
            if (
                "quote" in value
                and value["quote"].count(value["quote"][value["start"] : value["end"]]) > 1
            ):
                value["start"], value["end"] = 0, len(value["quote"])
            for item in value.values():
                disambiguate(item)

    data = candidate.model_dump(mode="json")
    disambiguate(data)
    candidate = MeetingCandidateV1.model_validate(data)

    def compact(value):
        if isinstance(value, list):
            return [compact(v) for v in value]
        if isinstance(value, dict):
            if "quote" in value:
                return {
                    "source_index": 0,
                    "line": int(value["locator"].rsplit("#line=", 1)[1]),
                    "text": value["quote"][value["start"] : value["end"]],
                }
            if "first_line" in value:
                return {"source_index": 0}
            return {
                k: "all_sources" if k == "checked_scope" else compact(v) for k, v in value.items()
            }
        return value

    return compact(candidate.model_dump(mode="json")), sources, candidate


def test_resolved_candidate_keeps_all_fields_spans_null_reasons_and_public_schema():
    before = MeetingCandidateV1.model_json_schema()
    wire, sources, candidate = compact_case()
    assert expand_generation(wire, sources) == candidate
    private = generation_schema()
    assert "source_index" in private["$defs"]["MeetingSpanV1"]["properties"]
    assert before == MeetingCandidateV1.model_json_schema()


@pytest.mark.parametrize(
    "changes",
    [
        {"source_index": 1},
        {"source_index": -1},
        {"source_index": True},
        {"line": 100},
        {"line": 0},
        {"text": "invented"},
        {"text": ""},
        {"start": 9, "end": 1},
        {"quote": "invented"},
        {"text_sha256": "a" * 64},
    ],
)
def test_out_of_scope_and_model_metadata_are_rejected(changes):
    wire, sources, _ = compact_case()
    wire["items"][0]["task"]["spans"][0].update(changes)
    with pytest.raises(ValueError):
        expand_generation(wire, sources)


@pytest.mark.parametrize("scope", [[], [{"source_index": 0}, {"source_index": 0}]])
def test_missing_or_repeated_whole_source_coverage_is_rejected(scope):
    wire, sources, _ = compact_case()
    wire["checked_scope"] = scope
    with pytest.raises(ValueError):
        expand_generation(wire, sources)


def test_nullable_coverage_cannot_hide_other_authorized_input():
    wire, sources, _ = compact_case()
    sources += (source("Additional authorized input", source_id="second"),)
    wire["items"][0]["owner"]["checked_scope"] = [{"source_index": 0}]
    with pytest.raises(ValueError, match="SCOPE_INCOMPLETE"):
        expand_generation(copy.deepcopy(wire), sources)


def test_repeated_literal_fragment_never_selects_first_occurrence():
    wire, _, _ = compact_case()
    sources = (source("库存，库存"),)
    wire["items"][0]["task"]["spans"] = [{"source_index": 0, "line": 1, "text": "库存"}]
    with pytest.raises(ValueError, match="SPAN_NOT_UNIQUE"):
        expand_generation(wire, sources)


def test_crlf_and_unicode_offsets_keep_frozen_quote_and_hash():
    wire, _, _ = compact_case()
    sources = (source("🙂核对 café。\r\n但尚未决定。"),)
    wire["items"] = wire["items"][:1]
    item = wire["items"][0]
    fragment = {"source_index": 0, "line": 1, "text": "café"}
    item["task"].update(value="café", spans=[fragment])
    for name in ("owner", "deadline"):
        item[name].update(value=None, reason="not_stated", reason_spans=[])
    item["kind"].update(value="discussion", spans=[fragment])
    item["decision_state"].update(
        value="not_decided", spans=[{"source_index": 0, "line": 2, "text": "但尚未决定"}]
    )
    candidate = expand_generation(wire, sources)
    span = candidate.items[0].task.spans[0]
    assert span.quote == "🙂核对 café。"
    assert span.quote[span.start : span.end] == "café"
    assert span.text_sha256 == sources[0].text_sha256
    assert candidate.items[0].decision_state.spans[0].quote == "但尚未决定。"
    assert candidate.checked_scope[0].last_line == 2
    wire["items"][0]["task"]["spans"][0]["text"] = "cafe\u0301"
    with pytest.raises(ValueError, match="SPAN_NOT_UNIQUE"):
        expand_generation(wire, sources)


def test_all_sources_binding_is_not_semantic_coverage_proof():
    from app.application.analysis.office_meeting_verification import verify_meeting
    from app.tests.test_office_meeting_verification import semantic

    wire, sources, _ = compact_case()
    candidate = expand_generation(wire, sources)
    result = verify_meeting(candidate, semantic(candidate, sources, coverage="unknown"), sources)
    assert result["verified"] == ()
    assert len(result["pending"]) == len(candidate.items)
    assert result["no_items"] is False
