import io
import json
import zipfile

import pytest

from app.domain.skill_runtime.managed import ManagedSkillError
from app.tests.test_managed_instruction_catalog import package
from app.tests.test_managed_skill_api import client_for
from app.tests.test_managed_skill_catalog import setup as setup


def test_http_instruction_install_update_and_disable_lifecycle(setup):
    service, store, actors, *_ = setup
    service._instruction_enabled = lambda: True
    admin = client_for(service, actors["admin"])
    employee = client_for(service, actors["employee"])
    records = []

    def request(label, method, path, **kwargs):
        response = getattr(admin, method)(path, **kwargs)
        records.append(
            {"scenario": label, "method": method, "path": path, "status": response.status_code}
        )
        assert response.status_code == 200, response.text
        return response.json()

    def upload(body):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            for path, data in package(body=body).files:
                archive.writestr(path, data)
        version = request(
            "import",
            "post",
            "/api/admin/managed-skills/import-zip",
            files={"file": ("sample.zip", stream.getvalue(), "application/zip")},
        )
        assert version["adapter_kind"] == "instruction"
        state = request(
            "check",
            "post",
            "/api/admin/managed-skills/check",
            json={
                "skillPin": version["skill_pin"],
                "expectedRevision": 1,
            },
        )
        assert state["compatibility"] == "ready" and state["trial_run_id"] is None
        return version, state

    first, state = upload("Use references/style.md to format supplied text.")
    skill_id = first["skill_pin"]["skill_id"]
    grant = request(
        "grant",
        "put",
        f"/api/admin/managed-skills/{skill_id}/grants",
        json={
            "expectedRevision": 1,
            "subjects": [{"subjectType": "USER", "subjectId": "employee"}],
        },
    )
    installed = request(
        "publish",
        "post",
        "/api/admin/managed-skills/publish",
        json={
            "skillPin": first["skill_pin"],
            "expectedRevision": grant["revision"],
            "expectedStateRevision": state["revision"],
            "modelUseScope": "intranet_only",
        },
    )
    available = employee.get("/api/chat/managed-skills")
    assert available.status_code == 200
    assert available.json()["entries"][0]["skillPin"] == first["skill_pin"]
    assert available.json()["entries"][0]["userInvocable"] is True
    assert available.json()["entries"][0]["modelInvocable"] is True
    records.append({"scenario": "employee_available", "status": 200, "revision": 1})

    second, next_state = upload(
        "Use references/style.md. Format supplied text with concise headings."
    )
    assert second["skill_pin"]["revision"] == 2
    assert second["skill_pin"]["content_hash"] != first["skill_pin"]["content_hash"]
    assert (
        employee.get("/api/chat/managed-skills").json()["entries"][0]["skillPin"]
        == first["skill_pin"]
    )
    updated = request(
        "publish_update",
        "post",
        "/api/admin/managed-skills/publish",
        json={
            "skillPin": second["skill_pin"],
            "expectedRevision": installed["revision"],
            "expectedStateRevision": next_state["revision"],
            "modelUseScope": "intranet_only",
        },
    )
    assert (
        employee.get("/api/chat/managed-skills").json()["entries"][0]["skillPin"]
        == second["skill_pin"]
    )
    old_pin = store.get_version(skill_id, 1)[0].skill_pin
    with pytest.raises(ManagedSkillError, match="not_available"):
        service.authorize_instruction(actors["employee"], old_pin)
    assert (
        service.authorize_instruction(actors["employee"], old_pin, require_active_version=False)[
            0
        ].skill_pin
        == old_pin
    )
    records.append({"scenario": "old_pin_new_request_rejected", "code": "skill_not_available"})
    request(
        "disable",
        "post",
        f"/api/admin/managed-skills/{skill_id}/disable",
        json={
            "expectedRevision": updated["revision"],
        },
    )
    assert employee.get("/api/chat/managed-skills").json()["entries"] == []
    assert store.list_runs() == ()
    print(
        json.dumps(
            {
                "evidence": "isolated FastAPI HTTP + SQLite lifecycle; no model calls",
                "pins": [first["skill_pin"], second["skill_pin"]],
                "checks": records,
            },
            ensure_ascii=False,
        )
    )
