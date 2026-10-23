"""Host isolation/authority tests; mocked protocol success is never a live Agent claim."""

import base64
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace

from docx import Document
import pytest

from app.application.managed_skill_catalog_service import OFFICIAL_SKILLS
from app.application.office_skill_primary import OfficeSkillError, compile_office_request
from app.domain.agent_run.budget import ExecutionCancellation
from app.infrastructure import office_dsh_executor as host
from app.infrastructure.storage.office_artifacts import OfficeArtifactStore
from app.tests.test_office_model_broker import request as model_request
from app.tests.test_office_skill_runtime import request


def pinned_package():
    _, description, instructions = OFFICIAL_SKILLS["meeting_minutes"]
    wrapper = f"---\nname: meeting-minutes\ndescription: {description}\n---\n\n{instructions}\n".encode()
    original = b"Original official reference bytes"
    hashes = {"office-docx/SKILL.md": sha256(original).hexdigest(), "dsh-image-sha256": "a" * 64}
    version = SimpleNamespace(origin="dsh_official", adapter_kind="meeting_minutes", resource_hashes=hashes)
    manifest = {"skill_files": [{"path": "office-docx/SKILL.md", "data": base64.b64encode(original).decode()}]}
    return version, (("SKILL.md", wrapper), ("references/dsh/office-docx/SKILL.md", original)), manifest


def test_container_enforces_resource_network_and_filesystem_boundaries():
    command = host.container_command("sha256:" + "a" * 64, "one-owned-run")
    assert command[command.index("--network") + 1] == "none"
    assert command[command.index("--user") + 1] == "10001:10001"
    assert command[command.index("--cap-drop") + 1] == "ALL"
    assert "--read-only" in command and "no-new-privileges=true" in command
    assert "--pull=never" in command
    assert "--pids-limit" in command and "--memory" in command and "--cpus" in command
    assert "/tmp:rw,exec,nosuid,nodev,size=134217728,uid=10001,gid=10001" in command
    assert "/task:rw,exec,nosuid,nodev,size=536870912,uid=10001,gid=10001" in command
    assert not {"-v", "--volume", "--mount", "-e", "--env", "--privileged"} & set(command)
    assert host.container_name("one-owned-run") != host.container_name("another-owned-run")
    with pytest.raises(OfficeSkillError):
        host.container_command("enterprise-rag:latest", "run")


@pytest.mark.parametrize("change", ["custom_origin", "private_wrapper", "extra_resource", "reference_hash"])
def test_changed_package_data_cannot_enter_the_model_task(change):
    version, package, manifest = pinned_package()
    if change == "custom_origin":
        version.origin = "zip"
    elif change == "private_wrapper":
        package = (("SKILL.md", b"private company template"), *package[1:])
    elif change == "extra_resource":
        package = (*package, ("secrets.txt", b"another source"))
    else:
        version.resource_hashes["office-docx/SKILL.md"] = "b" * 64
    with pytest.raises(OfficeSkillError):
        host.require_public_office_package(version, package, manifest)


def test_authoring_files_preserve_unicode_source_bytes_and_old_image_capacity():
    invocation = compile_office_request(request(), now=datetime.now(UTC)).invocation
    text = "甲乙🚀" * 166_666 + "甲乙"
    source = invocation.sources[0].model_copy(update={
        "text": text, "text_sha256": sha256(text.encode()).hexdigest()})
    invocation = invocation.model_copy(update={"sources": (
        source, source.model_copy(update={"source_id": "second-source"}))})
    _, package, _ = pinned_package()
    files = host.authoring_input_files(invocation, package, {"max_task_file_bytes": 8 * 1024 * 1024})
    assert len(files) + len(package) <= 64
    assert all(len(data) <= 128 * 1024 for _, data in files)
    assert json.loads(b"".join(data for _, data in files)) == host.authoring_material(invocation)
    assert host.authoring_input_files(invocation, package, {}) == ()
    assert text in host.authoring_prompt(invocation)
    assert text not in host.authoring_prompt(invocation, materialized=True)


@pytest.mark.parametrize("budget", [True, 1, 8 * 1024 * 1024 + 1])
def test_untrusted_runtime_cannot_raise_materialization_budget(budget):
    invocation = compile_office_request(request(), now=datetime.now(UTC)).invocation
    with pytest.raises(OfficeSkillError, match="OFFICE_RUNTIME_BUDGET_INVALID"):
        host.authoring_input_files(invocation, (), {"max_task_file_bytes": budget})


@pytest.mark.anyio
@pytest.mark.parametrize("revoke_during_start", [False, True])
@pytest.mark.parametrize("runtime_seconds", [None, 240])
@pytest.mark.parametrize("worker_timeout,cancel_at", [
    (False, None), (True, None), (False, "read"), (False, "dispatch"), (False, "response"),
])
async def test_each_model_turn_re_resolves_authority_and_only_actual_bytes_are_staged(
    tmp_path, monkeypatch, revoke_during_start, runtime_seconds, worker_timeout, cancel_at,
):
    version, package, manifest = pinned_package()
    if runtime_seconds is not None:
        manifest["max_task_seconds"] = runtime_seconds
    packet = compile_office_request(request(), now=datetime.now(UTC))
    document = Document()
    document.add_paragraph(packet.invocation.sources[0].text)
    buffer = BytesIO()
    document.save(buffer)
    blocks = [{"block_id": "fact", "kind": "fact", "text": packet.invocation.sources[0].text,
               "supports": []}]
    frames = [
        {"type": "model_request", "id": "first", "request": model_request()},
        {"type": "model_request", "id": "second", "request": model_request()},
        {"type": "result", "artifact": base64.b64encode(buffer.getvalue()).decode(), "blocks": blocks},
    ]
    messages, accesses, resolutions, verifying, removals = [], [], [], [], []
    revoked = []
    cancellation, model_calls = ExecutionCancellation(), []

    def require_access():
        accesses.append("current")
        if revoked:
            raise OfficeSkillError("OFFICE_AUTHORIZATION_REVOKED")

    class Input:
        def write(self, value):
            messages.append(json.loads(value))

        async def drain(self):
            pass

    class Output:
        async def readline(self):
            if worker_timeout:
                return b""
            if cancel_at == "read":
                cancellation.cancel("OWNER_CANCELLED")
            return json.dumps(frames.pop(0)).encode() + b"\n"

    class Process:
        stdin, stdout, returncode = Input(), Output(), None

        def kill(self):
            self.returncode = 0

        async def wait(self):
            if worker_timeout:
                self.returncode = 124
            return self.returncode

    async def start_process(*args, **kwargs):
        assert args[:4] == ("docker", "start", "--attach", "--interactive")
        if revoke_during_start:
            revoked.append(True)
        return Process()

    def create_container(arguments, **kwargs):
        assert arguments[0] == "create" and "--network" in arguments
        return SimpleNamespace(stdout="created-id")

    def complete_turn(*args, **kwargs):
        model_calls.append(True)
        if cancel_at == "response":
            cancellation.cancel("OWNER_CANCELLED")
        return {"choices": []}

    def model_factory(_):
        resolutions.append("current")
        if cancel_at == "dispatch" and len(resolutions) > 1:
            cancellation.cancel("OWNER_CANCELLED")
        return SimpleNamespace(office_binding_metadata=lambda: {"model": "configured-model",
            "context_tokens": 16000, "max_output_tokens": 4096},
            complete_tool_turn=complete_turn)

    monkeypatch.setattr(host.asyncio, "create_subprocess_exec", start_process)
    monkeypatch.setattr(host, "_docker", create_container)
    monkeypatch.setattr(host, "remove_office_container", lambda run_id: removals.append(run_id))
    runtime = SimpleNamespace(resolved_resources=lambda _: version.resource_hashes,
                              manifest=lambda _: manifest)
    executor = host.DshOfficeExecutor(runtime=runtime, version=version,
        artifacts=OfficeArtifactStore(tmp_path), model_factory=model_factory,
        require_access=require_access, package_files=package,
        on_verifying=lambda: verifying.append(True))
    if revoke_during_start:
        with pytest.raises(OfficeSkillError, match="OFFICE_AUTHORIZATION_REVOKED"):
            await executor.execute(packet.invocation, binding=packet.binding,
                                   cancellation=ExecutionCancellation())
        executor.require_stopped()
        assert messages == [] and verifying == [] and removals == [packet.binding.run_id]
        return
    if worker_timeout:
        with pytest.raises(OfficeSkillError, match="OFFICE_EXECUTION_TIMED_OUT"):
            await executor.execute(packet.invocation, binding=packet.binding, cancellation=cancellation)
        executor.require_stopped()
        assert cancellation.reason_code == "TOOL_TIMEOUT" and verifying == []
        assert removals == [packet.binding.run_id]
        return
    if cancel_at:
        with pytest.raises(OfficeSkillError, match="OFFICE_EXECUTION_CANCELLED"):
            await executor.execute(packet.invocation, binding=packet.binding, cancellation=cancellation)
        executor.require_stopped()
        assert len(model_calls) == (1 if cancel_at == "response" else 0)
        assert len(messages) == 1 and verifying == []
        assert removals == [packet.binding.run_id]
        return
    candidate = await executor.execute(packet.invocation, binding=packet.binding,
                                       cancellation=ExecutionCancellation())
    executor.require_stopped()
    assert len(resolutions) == 3 and len(accesses) >= 6
    assert messages[0]["timeout_seconds"] == (runtime_seconds or 120) - 5
    material = b"".join(base64.b64decode(item["data"]) for item in messages[0]["skill_files"]
                        if item["path"].startswith("inputs/task-"))
    assert json.loads(material) == host.authoring_material(packet.invocation)
    assert "actor_id" not in json.loads(material)["sources"][0]
    assert "Never split a source line into sentences" in messages[0]["prompt"]
    assert [item.get("id") for item in messages[1:]] == ["first", "second"]
    assert candidate.artifacts[0].extracted_text == packet.invocation.sources[0].text
    assert verifying == [True] and removals == [packet.binding.run_id]


def test_unconfirmed_cleanup_never_passes_the_primary_stop_gate():
    executor = host.DshOfficeExecutor(runtime=None, version=None, artifacts=None,
        model_factory=None, require_access=None, package_files=())
    executor._started = True
    with pytest.raises(OfficeSkillError, match="OFFICE_CLEANUP_UNCONFIRMED"):
        executor.require_stopped()


def test_restart_recovers_only_exactly_identified_derivative_containers(monkeypatch):
    runtime = host.DshOfficeRuntime("image", namespace="isolated-artifact-store")
    operation_id = "derived-" + "b" * 32
    record = {"Name": "/" + host.container_name(operation_id), "Config": {"Labels": {
        "enterprise-rag.office.derivative": runtime.namespace,
        "enterprise-rag.office.run": operation_id,
    }}}
    commands, removed = [], []

    def docker(arguments, **kwargs):
        commands.append(arguments)
        return SimpleNamespace(returncode=0, stdout="one-id" if arguments[1] == "ls" else json.dumps([record]))

    monkeypatch.setattr(host, "_docker", docker)
    monkeypatch.setattr(host, "remove_office_container", removed.append)
    runtime.cleanup_derivatives()
    assert commands[0][4] == f"label=enterprise-rag.office.derivative={runtime.namespace}"
    assert removed == [operation_id]
    record["Name"] = "/unrelated-container"
    with pytest.raises(OfficeSkillError, match="OFFICE_CLEANUP_UNCONFIRMED"):
        runtime.cleanup_derivatives()
    assert removed == [operation_id]


@pytest.mark.parametrize("failure_at", ["inspect", "rm"])
@pytest.mark.parametrize("remaining", ["", "still-running", None])
def test_auto_removed_container_requires_successful_absence_check(monkeypatch, failure_at, remaining):
    listed = 0

    def docker(arguments, **kwargs):
        nonlocal listed
        operation = arguments[1]
        if operation == "ls":
            listed += 1
            if listed > 1 and remaining is None:
                raise OfficeSkillError("OFFICE_SANDBOX_UNAVAILABLE")
            return SimpleNamespace(returncode=0, stdout="one-id" if listed == 1 else remaining)
        if operation == failure_at:
            return SimpleNamespace(returncode=1, stdout="")
        return SimpleNamespace(returncode=0, stdout=json.dumps([
            {"Config": {"Labels": {"enterprise-rag.office.run": "run"}}},
        ]))

    monkeypatch.setattr(host, "_docker", docker)
    if remaining == "":
        host.remove_office_container("run")
    else:
        with pytest.raises(OfficeSkillError):
            host.remove_office_container("run")
    assert listed == 2


@pytest.mark.anyio
async def test_cancellation_during_creation_waits_before_removing_container(monkeypatch):
    import asyncio
    import threading

    created, release = threading.Event(), threading.Event()
    events = []

    def docker(arguments, **kwargs):
        created.set()
        assert release.wait(2)
        events.append("created")
        return SimpleNamespace(stdout="created-id")

    monkeypatch.setattr(host, "_docker", docker)
    monkeypatch.setattr(host, "remove_office_container", lambda _: events.append("removed"))
    task = asyncio.create_task(host.start_office_process("sha256:" + "a" * 64, "run"))
    assert await asyncio.to_thread(created.wait, 2)
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done() and events == []
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert events == ["created", "removed"]


@pytest.mark.anyio
async def test_office_cleanup_failure_does_not_skip_other_app_shutdown(monkeypatch):
    import asyncio
    from app import main

    events = []

    async def recover():
        events.append("recover")

    async def shutdown():
        events.append("shutdown")
        raise RuntimeError("synthetic unresolved worker")

    def derivatives():
        events.append("derivatives")
        raise RuntimeError("synthetic unavailable daemon")

    class ReportWorker:
        async def run(self):
            try:
                await asyncio.Event().wait()
            finally:
                events.append("report-joined")

        async def stop(self):
            events.append("report-stop")

    bridge = SimpleNamespace(agent_runtime=SimpleNamespace(cleanup_derivatives=derivatives),
                             enabled=lambda: True)
    container = SimpleNamespace(office_skill_chat=bridge, report_schedule_worker=ReportWorker(),
        managed_skill_run_service=SimpleNamespace(recover_interrupted=recover, shutdown=shutdown))
    monkeypatch.setattr(main, "get_container", lambda: container)
    app = main.create_app(start_background_workers=True)
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)
        assert container.office_skill_recovery_error and not bridge.enabled()
    assert events == ["derivatives", "shutdown", "derivatives", "report-stop", "report-joined"]
