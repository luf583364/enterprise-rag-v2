"""Zero-model history checks with random passwords confined to a synthetic clone."""
import argparse
from pathlib import Path
import json
import os
import secrets
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[6]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT / "scripts")]

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=("current", "partial"), required=True)
    args = parser.parse_args()
    relative = ("r3-20261025/meeting/real-configured/verification.json" if args.case == "current"
                else "r2-targeted-20261024/meeting-downloads-v2/verification.json")
    evidence_path = ROOT / "docs/reports/skills-v1-synthetic" / relative
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["synthetic_only"] and evidence["employee"]["status"] == "succeeded"
    state = ROOT / f"artifacts/r3-meeting-browser-{args.case}"
    sys.argv = [sys.argv[0], "--workspace", str(state), "--port", "5197", "--history-owner", "employee",
                "--prepare-only"]
    if not (state / "application.db").exists():
        sys.argv += ["--seed-synthetic-evidence", str(evidence_path)]
    import skills_v1_employee_server
    skills_v1_employee_server.main()
    from app.core.config import get_settings
    from app.application.container import get_container
    from app.api.auth import get_identity_service
    from app.main import create_app
    settings = get_settings()
    container = get_container()
    identity = get_identity_service(settings)
    employee = identity.store.get_user_by_username("employee")
    assert employee.user_id == evidence["employee"]["actor_id"]
    # Fixture setup is confined to the clone; real HTTP login still checks credentials.
    admin_user = identity.store.get_user_by_username("synthetic-admin")
    admin = identity.authorization.resolve_actor(admin_user.user_id)
    passwords = {}
    for user in (admin_user, employee):
        initial, final = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        identity.reset_password(actor=admin, user_id=user.user_id, new_password=initial)
        principal = identity.login(user.username, initial).principal
        identity.change_password(actor=principal, current_password=initial, new_password=final)
        passwords[user.username] = final
    admin = identity.authorization.resolve(identity.login(admin_user.username, passwords[admin_user.username]).principal)
    catalog = container.managed_skill_catalog_service
    skill = catalog.store.get_skill(evidence["employee"]["skill_pin"]["skill_id"])
    before = [g.model_dump(mode="json") for g in catalog.store.list_grants(skill.skill_id)]
    if before:
        assert len(before) == 1 and before[0]["subject_type"] == "USER" and before[0]["subject_id"] == employee.user_id and before[0]["active"], "do not replace unexpected grants"
    else:
        catalog.replace_grants(admin, skill.skill_id, ({"subject_type": "USER", "subject_id": employee.user_id,
            "active": True},), expected_revision=skill.revision)
    (state / "history-grant-restored.json").write_text(json.dumps({"synthetic_only": True,
        "actor_id": employee.user_id, "skill_id": skill.skill_id, "before": before,
        "after": [g.model_dump(mode="json") for g in catalog.store.list_grants(skill.skill_id)],
        "source_database_modified": False, "owner_source_task_changed": False, "model_calls": 0,
        "credentials": "random passwords set via existing IdentityService in clone; memory/env only"}, indent=2), encoding="utf-8")
    (state / "history-case.json").write_text(json.dumps({"case": args.case, "source": str(evidence_path),
        "employee": evidence["employee"], "validation_workspace": str(state)}, indent=2), encoding="utf-8")
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(create_app(start_background_workers=False), host="127.0.0.1", port=5197, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 60
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError("independent server did not become ready")
            time.sleep(.1)
        child_env = dict(os.environ, R3_EMPLOYEE_PASSWORD=passwords["employee"],
                         R3_ADMIN_PASSWORD=passwords["synthetic-admin"])
        result = subprocess.run(["node", str(Path(__file__).with_name("verify_history.mjs")),
                                 "--case", args.case], cwd=ROOT, env=child_env, check=False)
        if result.returncode:
            raise RuntimeError("history browser failed; retained evidence")
    finally:
        server.should_exit = True
        thread.join(30)
        if thread.is_alive():
            raise RuntimeError("independent server shutdown incomplete")
