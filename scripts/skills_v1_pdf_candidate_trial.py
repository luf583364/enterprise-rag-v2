"""Formal isolated candidate trial delivery; no publication and no new model calls."""
from hashlib import sha256
from io import BytesIO


def check_trial_downloads(rig, trial, version, previous, plan, output, report, actor):
    import fitz
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from openpyxl import load_workbook
    from pytest import MonkeyPatch
    from app.api import managed_skills as api
    from app.infrastructure.office_dsh_executor import DshOfficeRuntime
    from skills_v1_real_agent_probe import check_workbook_download

    original_inputs = {item.source_id: sha256(rig.attachments.read_owned_original(
        item.source_id, actor_id=trial.actor_id, session_id=trial.session_id)[1]).hexdigest()
        for item in plan.inputs}
    selections = []
    original_operations = DshOfficeRuntime.operations

    def observed_operations(runtime, selected):
        operation = original_operations(runtime, selected)
        assert operation.version == selected == version
        selections.append({"pin": selected.skill_pin.model_dump(),
            "resources": runtime.resolved_resources(selected)})
        return operation

    app = FastAPI()
    app.include_router(api.chat_router)
    app.dependency_overrides[api.get_container] = lambda: rig.container
    app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "admin")
    artifact, = trial.artifacts
    path = f"/api/chat/managed-skills/runs/{trial.run_id}/artifacts/{artifact.artifact_id}"
    report["outputs"] = {}
    report["derivative_selector"] = selections
    with MonkeyPatch.context() as patch, TestClient(app) as client:
        patch.setattr(DshOfficeRuntime, "operations", observed_operations)
        for shape, suffix in (("original", "xlsx"), ("pdf", "pdf"), ("png", "png")):
            response = client.get(path, params={"sessionId": trial.session_id, "output": shape})
            report["outputs"][shape] = {"status": response.status_code}
            if response.status_code != 200:
                report["outputs"][shape]["detail"] = response.json().get("detail")
                continue
            data = response.content
            digest = sha256(data).hexdigest()
            if shape == "original":
                assert digest == artifact.sha256
                book = load_workbook(BytesIO(data), data_only=False)
                try:
                    report["trial_workbook_download_checked"] = check_workbook_download(book, plan, report["table_case"])
                finally:
                    book.close()
            elif shape == "pdf":
                with fitz.open(stream=data, filetype="pdf") as document:
                    report["pdf_pages"] = len(document)
                    for page in document:
                        page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).save(str(output / f"pdf-page-{page.number + 1}.png"))
                    (output / "pdf-text.txt").write_text("\n\f\n".join(page.get_text() for page in document), encoding="utf-8")
            else:
                from PIL import Image
                with Image.open(BytesIO(data)) as image:
                    image.verify()
            (output / f"result.{suffix}").write_bytes(data)
            report["outputs"][shape].update(sha256=digest, bytes=len(data), source_artifact_id=artifact.artifact_id,
                source_sha256=artifact.sha256, content_disposition=response.headers.get("content-disposition"))
    assert selections and all(item["resources"] == version.resource_hashes for item in selections)
    current, state = rig.catalog.store.get_version(version.skill_pin.skill_id, version.skill_pin.revision)
    assert current == version and state.trial_run_id == trial.run_id and state.status == "draft"
    assert rig.catalog.store.get_skill(version.skill_pin.skill_id).active_revision is None
    assert rig.catalog.store.get_version(previous.skill_pin.skill_id, previous.skill_pin.revision)[0] == previous
    assert all(sha256(rig.attachments.read_owned_original(ref, actor_id=trial.actor_id,
        session_id=trial.session_id)[1]).hexdigest() == digest for ref, digest in original_inputs.items())
    report.update(status="succeeded" if all(v["status"] == 200 for v in report["outputs"].values()) else "derivative_refused",
        candidate_state=state.model_dump(mode="json"), previous_candidate_unchanged=True, originals_unchanged=True,
        validation_kind="formal_candidate_trial_and_authorized_download", published=False,
        employee_flow_verified=False, visual_review="pending_all_pages")
    return report
