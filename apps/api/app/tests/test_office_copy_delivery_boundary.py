"""A full copy cannot acquire preview permission through a filename or artifact alias."""

from hashlib import sha256
from types import MethodType, SimpleNamespace

import pytest

from app.application.skills.managed_skill_run_service import ManagedSkillRunService
from app.domain.skill_runtime.managed import ManagedSkillError
from app.infrastructure.storage.office_artifacts import OfficeArtifactStore
from app.tests.test_office_workbook_execution import xlsx


@pytest.mark.parametrize("case", ["renamed_full", "alias_full", "selected", "ordinary"])
def test_frozen_plan_and_content_identity_govern_derivatives(tmp_path, case):
    store = OfficeArtifactStore(tmp_path / "artifacts")
    full = store.stage(
        xlsx(["id", "formula"], [("001", "=999+888")]),
        "xlsx",
        workspace_id="w",
        actor_id="a",
        run_id="r",
    )
    selected = store.stage(
        xlsx(["id", "value"], [("001", 12)]), "xlsx", workspace_id="w", actor_id="a", run_id="r"
    )

    def metadata(artifact, filename):
        return SimpleNamespace(
            artifact_id=artifact.artifact_id,
            filename=filename,
            sha256=artifact.sha256,
            size_bytes=artifact.byte_size,
            media_type=artifact.media_type,
        )

    primary = metadata(full, "renamed.xlsx")
    target = metadata(selected, "result-selection.xlsx")
    if case == "renamed_full":
        target = primary
    elif case == "alias_full":
        target = SimpleNamespace(
            **{**vars(primary), "artifact_id": "alias", "filename": "result-selection.xlsx"}
        )
    run = SimpleNamespace(
        status="succeeded", artifacts=(primary, target), workspace_id="w", actor_id="a", run_id="r"
    )
    snapshot = {
        "invocation": {
            "workbook_plan": {
                "output_mode": "new_values" if case == "ordinary" else "baseline_copy"
            }
        }
    }
    checked = []
    service = SimpleNamespace(
        _enabled=lambda: True,
        artifacts=store,
        catalog=SimpleNamespace(owned_run=lambda *a, **k: run),
        _snapshot=lambda _: snapshot,
        _require_inputs=lambda *a: checked.append("source_authority"),
    )
    service._read_artifact = MethodType(ManagedSkillRunService._read_artifact, service)

    def call():
        return ManagedSkillRunService.download(
            service, "a", "r", "s", target.artifact_id, derivative=True
        )

    if case in {"renamed_full", "alias_full"}:
        with pytest.raises(ManagedSkillError, match="skill_copy_preview_unavailable"):
            call()
        assert checked == ["source_authority"]
    else:
        actual, content = call()
        assert actual is target and sha256(content).hexdigest() == target.sha256
        assert checked == ["source_authority", "source_authority"]
