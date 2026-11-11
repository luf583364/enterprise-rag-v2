"""Isolated browser check of the original report HTTP/UI chain, with synthetic data.

Uses the reviewed test fixture and original app; never starts the production
container, contacts Oracle/models, changes runtime flags, or installs a browser.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))


def main() -> None:
    from app.application.conversation.chat_service import _project_primary_citation
    from app.application.delivery.goal_composite_delivery_projection import GoalCompositeDeliveryProjectionV1
    from app.tests.test_p6_report_artifact_http_auth import PASSWORD, http_case

    output = (ROOT / "artifacts" / "p6-report-browser" / uuid4().hex[:12]).resolve()
    output.relative_to(ROOT)
    output.mkdir(parents=True)
    fixture = http_case.__wrapped__(output)
    state = next(fixture)
    server = uvicorn.Server(uvicorn.Config(state.client.app, host="127.0.0.1", port=0,
                                          log_level="error", access_log=False))
    thread = Thread(target=server.run, daemon=True)
    try:
        thread.start()
        deadline = monotonic() + 10
        while not server.started:
            if not thread.is_alive() or monotonic() >= deadline:
                raise RuntimeError("isolated report HTTP startup unavailable")
            Event().wait(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        principal = state.identities.authenticate(state.client.cookies.get(state.settings.auth_cookie_name))
        actor = state.identities.authorization.resolve(principal)
        result = state.service.create_goal_report_html(state.request, actor)
        assert result.outcome == "ready"
        original = state.request.composite
        composite = GoalCompositeDeliveryProjectionV1.build(
            route_plan=original.route_plan, grant=original.grant, status=original.status,
            knowledge_request=original.knowledge_request, catalog=original.catalog, business=original.business,
            report_enabled=True, report_artifacts=(result,), projected_at=original.projected_at,
        )
        stored = state.service.read_goal_report_html(result.artifact.report_snapshot_id, actor)
        input_path = output / "synthetic-browser-input.json"
        input_path.write_text(json.dumps({
            "api_origin": f"http://127.0.0.1:{port}", "content": composite.text,
            "citations": [_project_primary_citation(item).model_dump(mode="json")
                          for item in composite.citation_catalog],
            "expected_html_sha256": hashlib.sha256(stored.canonical_html).hexdigest(),
            "artifact_id": result.artifact.report_snapshot_id,
            "username": "owner", "password": PASSWORD,
            "other_username": "other", "other_password": PASSWORD,
            "expected_order_numbers": ["RD0792504250068", "RD87654321"],
            "output_dir": str(output),
        }, ensure_ascii=False), encoding="utf-8")
        completed = subprocess.run(
            ["node", str(ROOT / "scripts" / "verify_p6_report_browser.mjs"), str(input_path)],
            cwd=ROOT, check=True, timeout=90, capture_output=True, text=True, encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        verdict = next(json.loads(line) for line in completed.stdout.splitlines() if line.startswith('{"outcome"'))
        assert verdict["outcome"] == "PASS" and verdict["checks"] == 6
    finally:
        server.should_exit = True
        try:
            thread.join(timeout=5)
            if thread.is_alive():
                raise RuntimeError("isolated report HTTP shutdown unavailable")
        finally:
            fixture.close()
    (output / "browser-validation.json").write_text(json.dumps(verdict, ensure_ascii=False, indent=2),
                                                    encoding="utf-8")
    print(json.dumps({"outcome": "passed", "data": "synthetic", "model_calls": 0,
                      "oracle_calls": 0, "runtime_flags_changed": False,
                      "output_dir": str(output), "browser": verdict}, ensure_ascii=False))


if __name__ == "__main__":
    main()
