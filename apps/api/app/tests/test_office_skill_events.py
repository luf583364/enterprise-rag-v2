"""Public office SSE DTOs expose exact pins and verified artifacts only."""

import json

import pytest
from pydantic import ValidationError

from app.schemas.events import OfficeSkillRunEventV1, sse


def event_payload(**overrides):
    return {
        "request_id": "office-request",
        "run_id": "office-run",
        "session_id": "owner-session",
        "status": "queued",
        "skill_pin": {
            "skill_id": "office.meeting-minutes",
            "revision": 2,
            "skill_version": "1.0.0",
            "content_hash": "a" * 64,
        },
        **overrides,
    }


def verified_artifact(**overrides):
    return {
        "artifact_id": "verified-office-artifact",
        "filename": "合成会议纪要.docx",
        "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "size_bytes": 1024,
        "sha256": "b" * 64,
        "verified_content_hash": "c" * 64,
        **overrides,
    }


def serialized_payload(model):
    frame = sse(model)
    assert frame.startswith("event: office_skill_run\ndata: ")
    assert frame.endswith("\n\n")
    return json.loads(frame.split("data: ", 1)[1])


def test_queued_event_serializes_exact_snake_case_identity_without_artifacts():
    payload = serialized_payload(OfficeSkillRunEventV1(**event_payload()))
    assert payload == {
        "type": "office_skill_run",
        "contract_version": "office-skill-run.v1",
        **event_payload(),
        "artifacts": [],
        "workbook_summary": None,
        "error_code": None,
    }


def test_successful_event_serializes_verified_artifact_hashes_and_safe_filename():
    artifact = verified_artifact()
    payload = serialized_payload(
        OfficeSkillRunEventV1(**event_payload(status="succeeded", artifacts=[artifact]))
    )
    assert payload["status"] == "succeeded"
    assert payload["artifacts"] == [artifact]
    assert payload["error_code"] is None


@pytest.mark.parametrize(
    "status", ["queued", "running", "verifying", "failed", "cancelling", "cancelled", "timed_out"]
)
def test_non_successful_states_never_expose_candidate_artifacts(status):
    with pytest.raises(ValidationError, match="unverified office artifacts"):
        OfficeSkillRunEventV1(**event_payload(status=status, artifacts=[verified_artifact()]))
    payload = serialized_payload(OfficeSkillRunEventV1(**event_payload(status=status)))
    assert payload["status"] == status
    assert payload["artifacts"] == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "ready"},
        {"contract_version": "office-skill-run.v2"},
        {"status": "succeeded", "artifacts": []},
        {"status": "succeeded", "artifacts": [verified_artifact()], "error_code": "rejected"},
        {"status": "succeeded", "artifacts": [verified_artifact(sha256="candidate")]},
        {
            "status": "succeeded",
            "artifacts": [verified_artifact(verified_content_hash="candidate")],
        },
        {"status": "succeeded", "artifacts": [verified_artifact(filename="../candidate.docx")]},
        {"status": "succeeded", "artifacts": [verified_artifact(filename="..")]},
        {"status": "succeeded", "artifacts": [verified_artifact(size_bytes=0)]},
        {"status": "succeeded", "artifacts": [verified_artifact(candidate_text="unverified text")]},
    ],
)
def test_invalid_office_event_cannot_be_serialized(overrides):
    with pytest.raises(ValidationError):
        OfficeSkillRunEventV1(**event_payload(**overrides))


@pytest.mark.parametrize(
    "pin_patch",
    [
        {"revision": 0},
        {"skill_id": "unnamespaced"},
        {"skill_version": "latest"},
        {"content_hash": "unverified"},
    ],
)
def test_event_requires_an_exact_immutable_skill_pin(pin_patch):
    pin = {**event_payload()["skill_pin"], **pin_patch}
    with pytest.raises(ValidationError):
        OfficeSkillRunEventV1(**event_payload(skill_pin=pin))


def test_private_execution_fields_are_not_projected_to_the_public_sse_event():
    # A worker result may carry internal fields; only declared public DTO fields are emitted.
    event = OfficeSkillRunEventV1(
        **event_payload(),
        candidate_text="PRIVATE_CANDIDATE_TEXT",
        candidate_artifacts=[{"path": "PRIVATE_STAGING_PATH"}],
        execution_context={"actor_id": "PRIVATE_ACTOR_CONTEXT"},
    )
    payload = serialized_payload(event)
    assert set(payload) == {
        "type",
        "contract_version",
        "request_id",
        "run_id",
        "session_id",
        "status",
        "skill_pin",
        "artifacts",
        "workbook_summary",
        "error_code",
    }
    assert "PRIVATE_" not in json.dumps(payload)


@pytest.mark.parametrize(
    "patch", [{"unresolved_count": -1}, {"matched_count": True}, {"output_rows": "3"}]
)
def test_workbook_summary_rejects_untrusted_counts(patch):
    summary = dict(
        input_rows=7, output_rows=3, matched_count=2, changed_count=2, unresolved_count=1
    )
    with pytest.raises(ValidationError):
        OfficeSkillRunEventV1(
            **event_payload(
                status="succeeded",
                artifacts=[verified_artifact()],
                workbook_summary={**summary, **patch},
            )
        )


def test_workbook_summary_only_after_verification():
    summary = dict(
        input_rows=7, output_rows=3, matched_count=2, changed_count=2, unresolved_count=1
    )
    with pytest.raises(ValidationError, match="unverified workbook"):
        OfficeSkillRunEventV1(**event_payload(workbook_summary=summary))
    event = OfficeSkillRunEventV1(
        **event_payload(
            status="succeeded", artifacts=[verified_artifact()], workbook_summary=summary
        )
    )
    assert serialized_payload(event)["workbook_summary"] == summary
