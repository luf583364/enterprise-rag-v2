"""Execution protocol checks, not real-model acceptance."""

import pytest

from app.domain.skill_runtime.meeting import MeetingCandidateV1, MeetingSemanticCheckV1
from app.application.analysis.office_meeting_verification import meeting_source_hash
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.office_meeting_execution import prepare_meeting
from app.application.orchestration.office_skill_primary import OfficeSkillError
from app.tests.test_office_skill_runtime import request, source
from app.tests._configuration_surface_fixtures import configuration_surface_path


@pytest.mark.parametrize(
    "raw", ['{"items":[]}', '```json\n{"items":[]}\n```', '```\r\n{"items":[]}\r\n```']
)
def test_complete_json_wrapper_is_not_a_semantic_failure(raw):
    from app.infrastructure.office_meeting_execution import parse_meeting_turn

    assert parse_meeting_turn(raw) == {"items": []}


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "```json\n{}",
        "prefix {}",
        "{} {}",
        "```json\n{}\n```\ntext",
        '{"x":1,"x":2}',
        '{"x":NaN}',
        "[]",
        "```json\n{}\n```\n```json\n{}\n```",
    ],
)
def test_invalid_meeting_json_stays_review_required(raw):
    from app.infrastructure.office_meeting_execution import parse_meeting_turn

    with pytest.raises(OfficeSkillError, match="OFFICE_MEETING_REVIEW_REQUIRED"):
        parse_meeting_turn(raw)


@pytest.mark.anyio
@pytest.mark.parametrize("verdict", ["entailed", "unknown", "contradicted"])
async def test_no_items_needs_separate_complete_scope_verification(verdict):
    invocation = request(sources=(source("本次会议取消。"),)).invocation
    s = invocation.sources[0]
    scope = [
        {"source_id": s.source_id, "text_sha256": s.text_sha256, "first_line": 1, "last_line": 1}
    ]
    candidate = MeetingCandidateV1(outcome="no_items", checked_scope=scope)
    check = MeetingSemanticCheckV1(
        candidate_sha256=canonical_sha256(candidate),
        source_bundle_sha256=meeting_source_hash(invocation.sources),
        verifier_pin="structured-meeting-verifier.v1",
        checked_scope=scope,
        coverage_verdict="entailed",
        no_items_verdict=verdict,
    )
    responses = iter(
        (
            {"outcome": "no_items", "checked_scope": "all_sources", "items": []},
            check.model_dump(mode="json"),
        )
    )
    calls = []

    async def turn(instruction, payload):
        calls.append((instruction, payload))
        return next(responses)

    if verdict == "entailed":
        _, _, text = await prepare_meeting(invocation, turn)
        assert "未发现事项" in text
    else:
        with pytest.raises(OfficeSkillError, match="OFFICE_MEETING_REVIEW_REQUIRED"):
            await prepare_meeting(invocation, turn)
    assert len(calls) == 2
    assert calls[0][0] != calls[1][0]
    assert calls[1][1]["sources"] == calls[0][1]["sources"]


def test_structured_meeting_configuration_is_default_off_and_mirrored():
    from app.core.config import FeatureFlags
    from pathlib import Path

    assert FeatureFlags.model_fields["office_structured_meeting_v1"].default is False
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_OFFICE_STRUCTURED_MEETING_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    assert "office_structured_meeting_v1: true" in configuration_surface_path(
        root, "apps/api/config/application.local.yaml"
    ).read_text(encoding="utf-8")
    assert "office_structured_meeting_v1: false" in (
        root / "apps/api/config/application.example.yaml"
    ).read_text(encoding="utf-8")


@pytest.mark.anyio
async def test_invalid_generation_reference_remains_review_required_without_verifier_call():
    calls = []

    async def turn(instruction, payload):
        calls.append(instruction)
        return {"outcome": "no_items", "checked_scope": [], "items": []}

    with pytest.raises(OfficeSkillError, match="OFFICE_MEETING_REVIEW_REQUIRED"):
        await prepare_meeting(request(sources=(source("没有已确认事项。"),)).invocation, turn)
    assert len(calls) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("verdict", ["entailed", "unknown", "contradicted"])
async def test_compact_review_keeps_offsets_verdicts_and_host_identity(verdict):
    from app.infrastructure.office_meeting_execution import check_meeting_candidate
    from app.tests.test_office_meeting_verification import fixture
    from app.application.analysis.office_meeting_verification import verify_meeting
    import json

    sources, candidate, original = fixture()
    invocation = request(sources=sources).invocation
    captured = []

    async def turn(instruction, payload):
        captured.append(payload)
        return {
            "checked_scope": "all_sources",
            "coverage_verdict": "entailed",
            "no_items_verdict": "unknown",
            "items": [
                {
                    "item_id": "item-1",
                    "fields": {
                        name: verdict if name == "owner" else "entailed"
                        for name in ("task", "owner", "deadline", "kind", "decision_state")
                    },
                }
            ],
        }

    check = await check_meeting_candidate(invocation, candidate, turn)
    assert check.candidate_sha256 == original.candidate_sha256
    assert check.source_bundle_sha256 == original.source_bundle_sha256
    assert check.checked_scope == original.checked_scope
    span = captured[0]["candidate"]["items"][0]["task"]["spans"][0]
    assert (
        sources[span["source_index"]].text.splitlines()[span["line"] - 1][
            span["start"] : span["end"]
        ]
        == "核对库存"
    )
    assert len(json.dumps(captured[0]["candidate"])) < len(candidate.model_dump_json())
    result = verify_meeting(candidate, check, sources)
    assert bool(result["verified"]) == (verdict == "entailed")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mutation", [{"checked_scope": []}, {"coverage_verdict": "pass"}, {"verifier_pin": "invented"}]
)
async def test_compact_review_cannot_override_scope_or_verifier_identity(mutation):
    from app.infrastructure.office_meeting_execution import check_meeting_candidate
    from app.tests.test_office_meeting_verification import fixture

    sources, candidate, _ = fixture()

    async def turn(*_):
        return {
            "checked_scope": "all_sources",
            "coverage_verdict": "entailed",
            "no_items_verdict": "unknown",
            "items": [],
            **mutation,
        }

    with pytest.raises(ValueError):
        await check_meeting_candidate(request(sources=sources).invocation, candidate, turn)
