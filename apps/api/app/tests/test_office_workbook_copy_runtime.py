"""Actual file bytes with fake isolated operation; separate from real Agent evidence."""

from hashlib import sha256
from types import SimpleNamespace
import os
import json
from pathlib import Path

import pytest

from app.application.orchestration.office_skill_primary import OfficeSkillPrimary
from app.domain.skill_runtime.office import (
    OfficeSkillInvocationV1,
    OfficeWorkbookCandidatePayloadV1,
    OfficeCandidateSourceRefV1,
)
from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
from app.infrastructure.storage.office_artifacts import OfficeArtifactStore
from app.infrastructure.office_workbook_execution import bind_workbook, inspect_workbook_candidate
from app.infrastructure.office_workbook_copy_execution import apply_verified_copy
from app.infrastructure.office_workbook_copy_check import apply_workbook_copy, CopyCellChange
from app.tests.test_office_workbook_execution import xlsx, selection, sources_for, run
from app.tests.test_office_skill_runtime import request


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mode",
    [
        "normal",
        "no_changes",
        "drift",
        "revoked",
        "proof_tamper",
        "selected_alias",
        "cancelled",
        "timeout",
    ],
)
async def test_copy_uses_bounded_delta_and_keeps_selected_and_full_files_separate(tmp_path, mode):
    inputs = (selection("base", 2, 1, "baseline"), selection("source", 2, 1))
    originals = (
        xlsx(["id", "value"], [("001", 1)], {(2, 2): "000"}),
        xlsx(["id", "value"], [("001", 1 if mode == "no_changes" else 12)], {(2, 2): "0.00"}),
    )
    sources = sources_for(inputs, originals)
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        output_mode="baseline_copy",
        write_mode="overwrite",
        inputs=inputs,
        keys=({"baseline_column": "id", "source_id": "source", "source_column": "id"},),
        columns=({"source_id": "source", "source_column": "value", "output_column": "value"},),
    )
    base = request(sources=sources)
    invocation = OfficeSkillInvocationV1(
        pin=base.invocation.pin,
        publication_revision=1,
        kind="table_processing",
        title="copy",
        output_format="xlsx",
        sources=sources,
        workbook_plan=plan,
        workbook_binding=bind_workbook(plan, sources),
    )
    task = base.model_copy(update={"invocation": invocation})
    if mode == "timeout":
        task = task.model_copy(update={"max_elapsed_ms": 300})
    artifacts = OfficeArtifactStore(tmp_path / "artifacts")
    calls = []
    image = os.environ.get("OFFICE_COPY_ISOLATED_TEST_IMAGE")

    class Executor:
        def __init__(self):
            self.artifacts, self.version = artifacts, None
            self.runtime = SimpleNamespace(operations=lambda _: self)
            if image:
                from app.infrastructure.office_dsh_executor import DshOfficeRuntime

                self.runtime = DshOfficeRuntime(image)
                self.version = SimpleNamespace(
                    resource_hashes=self.runtime.manifest()["resource_hashes"]
                )
            self.require_access = lambda: None
            self.copy_source_reader = lambda _: originals[0] if mode != "drift" else b"changed"

        async def execute(self, invocation, *, binding, cancellation):
            calls.append("agent")
            _, _, data, _ = run(plan, sources)
            artifact = artifacts.stage(
                data,
                "xlsx",
                workspace_id=binding.workspace_id,
                actor_id=binding.actor_id,
                run_id=binding.run_id,
            )
            return OfficeWorkbookCandidatePayloadV1(
                invocation_hash=invocation.content_hash,
                plan_sha256=plan.content_hash,
                pin=invocation.pin,
                publication_revision=1,
                artifacts=(artifact,),
                inspection=inspect_workbook_candidate(data, invocation),
                source_refs=tuple(
                    OfficeCandidateSourceRefV1(
                        **s.model_dump(
                            include={
                                "source_id",
                                "source_kind",
                                "source_version",
                                "content_sha256",
                                "text_sha256",
                            }
                        )
                    )
                    for s in sources
                ),
            )

        async def execute_copy(self, invocation, requirement, selected, **kwargs):
            calls.append("copy")
            if mode == "revoked":
                raise ValueError("COPY_ACCESS_REVOKED")
            if mode == "timeout":
                import asyncio

                await asyncio.sleep(2)
            if mode == "cancelled":
                kwargs["cancellation"].cancel("OWNER_CANCELLED")
            result = await apply_verified_copy(self, invocation, requirement, selected, **kwargs)
            if mode == "proof_tamper":
                result = result.model_copy(
                    update={
                        "copy_check": result.copy_check.model_copy(
                            update={"original_sha256": "f" * 64}
                        )
                    }
                )
            if mode == "selected_alias":
                result = result.model_copy(
                    update={
                        "artifacts": (result.artifacts[0], result.artifacts[0]),
                        "selected_artifact": result.artifacts[0],
                    }
                )
            return result

        async def apply_copy(self, raw, wire, **kwargs):
            changes = tuple(CopyCellChange(**c) for c in wire["changes"])
            output, check = apply_workbook_copy(
                raw, original_sha256=wire["original_sha256"], changes=changes
            )
            return SimpleNamespace(
                source_sha256=sha256(raw).hexdigest(),
                files=(
                    SimpleNamespace(
                        data=output,
                        sha256=sha256(output).hexdigest(),
                        format="xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    ),
                ),
            ), check

    result = await OfficeSkillPrimary(
        Executor(), require_access=lambda *args: None, enabled=lambda: True
    ).run(task)
    assert calls == ["agent", "copy"], result.state.model_dump()
    assert result.state.control_state.bounded_replans_used == 1
    if mode in {"drift", "revoked", "proof_tamper", "selected_alias", "cancelled", "timeout"}:
        assert result.delivery is None
    else:
        assert result.delivery is not None, result.state.model_dump()
        assert "OFFICE_WORKBOOK_COPY_UNRECALCULATED" in result.delivery.limitation_codes
        assert result.state.budget_state.used_calls == 2
        from io import BytesIO
        from openpyxl import load_workbook

        a = result.delivery.artifacts[0]
        final = artifacts.read(
            a.artifact_id,
            expected_sha256=a.sha256,
            workspace_id=task.workspace_id,
            actor_id=task.request_ref.actor_id,
            run_id=task.request_ref.agent_run_id,
        )
        book = load_workbook(BytesIO(final))
        assert book.active["B2"].number_format == "000"
        book.close()
        if mode == "no_changes":
            assert result.delivery.artifacts[0].sha256 == sha256(originals[0]).hexdigest()
    if image:
        evidence_dir = os.environ.get("OFFICE_COPY_TEST_EVIDENCE_DIR", "copy-r2-five-layer")
        root = (
            Path(__file__).resolve().parents[4] / "docs/reports/skills-v1-synthetic" / evidence_dir
        )
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{mode}.json").write_text(
            json.dumps(
                {
                    "image": image,
                    "model_calls": 0,
                    "agent_generation": "deterministic_test_fixture_not_agent_acceptance",
                    "copy_execution": "real_isolated_fixed_worker",
                    "mode": mode,
                    "calls": calls,
                    "state": result.state.model_dump(mode="json"),
                    "delivery": result.delivery.model_dump(mode="json")
                    if result.delivery
                    else None,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
