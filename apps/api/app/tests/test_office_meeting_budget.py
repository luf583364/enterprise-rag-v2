"""Generation, verifier and official worker consume one unchanged host call budget."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.application.orchestration.office_skill_primary import (
    compile_office_request,
    OfficeSkillError,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.infrastructure import office_dsh_executor as host
from app.infrastructure import office_meeting_execution
from app.tests.test_office_dsh_executor import pinned_package
from app.tests.test_office_skill_runtime import request
from app.tests.test_office_model_broker import request as model_request


@pytest.mark.anyio
async def test_generation_verifier_and_worker_share_sixteen_calls(monkeypatch):
    packet = compile_office_request(request(), now=datetime.now(UTC))
    invocation = packet.invocation.model_copy(
        update={"parameters": {"verification": "structured_meeting.v1"}}
    )
    binding = packet.binding.model_copy(update={"invocation_hash": invocation.content_hash})
    version, package, manifest = pinned_package()
    sent, calls, removed = [], [], []

    class Input:
        def write(self, value):
            sent.append(json.loads(value))

        async def drain(self):
            pass

    class Output:
        async def readline(self):
            return json.dumps(
                {"type": "model_request", "id": "step", "request": model_request()}
            ).encode()

    class Process:
        stdin, stdout, returncode = Input(), Output(), None

        def kill(self):
            self.returncode = 0

        async def wait(self):
            return self.returncode

    async def start(*args, **kwargs):
        return Process()

    async def prepare(invocation, turn):
        await turn("extract", {})
        await turn("verify", {})
        return None, None, "verified final text"

    def complete(*args, **kwargs):
        calls.append(args[0])
        return {"choices": [{"message": {"content": "{}"}}]}

    monkeypatch.setattr(host, "start_office_process", start)
    monkeypatch.setattr(host, "remove_office_container", removed.append)
    monkeypatch.setattr(office_meeting_execution, "prepare_meeting", prepare)
    model = SimpleNamespace(
        office_binding_metadata=lambda: {
            "model": "configured-model",
            "context_tokens": 16000,
            "max_output_tokens": 4096,
        },
        complete_tool_turn=complete,
    )
    executor = host.DshOfficeExecutor(
        runtime=SimpleNamespace(
            resolved_resources=lambda _: version.resource_hashes, manifest=lambda _: manifest
        ),
        version=version,
        package_files=package,
        artifacts=None,
        model_factory=lambda _: model,
        require_access=lambda: None,
    )
    with pytest.raises(OfficeSkillError, match="OFFICE_MODEL_CALL_BUDGET_EXCEEDED"):
        await executor.execute(invocation, binding=binding, cancellation=ExecutionCancellation())
    assert len(calls) == 16
    assert calls[0].messages[0].content == "extract" and calls[1].messages[0].content == "verify"
    assert len([x for x in sent if x.get("id") == "step"]) == 14
    assert sent[0]["timeout_seconds"] < 120
    executor.require_stopped()
    assert removed == [binding.run_id]
