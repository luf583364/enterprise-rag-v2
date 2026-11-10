"""Allowed missing-field text still needs the same actual-file and evidence checks."""

from io import BytesIO

from docx import Document
import pytest

from app.application.orchestration.office_skill_primary import OfficeSkillError
from app.application.orchestration.office_skill_runtime import (
    admit_office_candidate,
    verify_office_evidence,
)
from app.domain.skill_runtime.office import OfficeCandidateBlockV1
from app.infrastructure.storage.office_artifacts import OfficeArtifactStore
from app.tests.test_office_skill_runtime import candidate, request, source


@pytest.mark.parametrize(
    "placeholder,accepted",
    [
        ("日期：未提供", True),
        ("预算：未提供", True),
        ("负责人：未提供", True),
        ("预算：0元", False),
        ("日期：2026-10-31", False),
    ],
)
def test_requested_missing_field_vocabulary_cannot_turn_into_fabricated_numbers(
    tmp_path, placeholder, accepted
):
    invocation = request(kind="source_report", sources=(source("设备检修已安排。"),)).invocation
    original = candidate(invocation)
    blocks = (
        *original.blocks,
        OfficeCandidateBlockV1(block_id="missing", kind="unknown", text=placeholder),
    )
    doc = Document()
    for block in blocks:
        doc.add_paragraph(block.text)
    output = BytesIO()
    doc.save(output)
    artifact = OfficeArtifactStore(tmp_path).stage(
        output.getvalue(), "docx", workspace_id="workspace-1", actor_id="user-1", run_id="run-1"
    )
    changed = original.model_copy(update={"blocks": blocks, "artifacts": (artifact,)})
    if accepted:
        result = verify_office_evidence(invocation, admit_office_candidate(invocation, changed))
        assert result.verification == "verified_extracts"
    else:
        with pytest.raises(OfficeSkillError):
            verify_office_evidence(invocation, admit_office_candidate(invocation, changed))
