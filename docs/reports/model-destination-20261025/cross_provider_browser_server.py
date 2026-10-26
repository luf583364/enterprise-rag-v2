"""Loopback-only synthetic fixture using production session/model routes, no provider calls."""
from dataclasses import replace
from pathlib import Path
import sys

import pytest
import uvicorn

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps/api"))
from app.tests.test_network_session_api import harness, configured, routed, _publish_second_provider

state = ROOT / "artifacts/test-tmp/cross-provider-browser"
state.mkdir(parents=True, exist_ok=False)
fixture = harness.__wrapped__(state)
h = next(fixture)
patch = pytest.MonkeyPatch()
h = routed.__wrapped__(configured.__wrapped__(h), patch)
admin = h.actor
employee = replace(admin, capability_keys=frozenset({"network.external_model.use"}))
h.actor = h.current = employee

@h.client.app.post("/fixture/publish")
def publish():
    h.actor = h.current = admin
    try:
        alternate = _publish_second_provider(h)
        return {"model_entry_id": alternate["model_entry_id"], "real_model_calls": 0}
    finally:
        h.actor = h.current = employee

try:
    uvicorn.run(h.client.app, host="127.0.0.1", port=5290, log_level="warning")
finally:
    patch.undo()
    fixture.close()
