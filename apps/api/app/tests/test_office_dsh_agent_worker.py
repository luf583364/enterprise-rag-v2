"""Worker protocol/profile gates. These do not claim an actual model Agent run."""

import base64
from http.client import HTTPConnection
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import threading

import pytest

from app.domain.model_access.tool_turn import ToolTurnRequestV1
from app.tests._retained_artifacts import retained_artifact

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "scripts/skills_v1_dsh_agent_worker.py"
spec = importlib.util.spec_from_file_location("office_agent_worker", SCRIPT)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


def task():
    return {
        "prompt": "Synthetic only",
        "session_id": "office-synthetic-1",
        "timeout_seconds": 60,
        "model": "approved-model",
        "context_tokens": 32768,
        "max_output_tokens": 4096,
        "output_format": "docx",
        "skill_files": [
            {"path": "example/SKILL.md", "data": base64.b64encode(b"Synthetic skill").decode()}
        ],
    }


def response():
    return {
        "id": "reply-1",
        "object": "chat.completion",
        "created": 1,
        "model": "approved-model",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {
                                "name": "bash",
                                "arguments": '{"command":"echo synthetic"}',
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12},
    }


def test_sdk_profile_is_exact_and_sensitive_plugins_are_disabled():
    text = retained_artifact(
        ROOT / "docs/reports/skills-v1-synthetic/installed-sdk/sdk-default-profile.yaml"
    ).read_text(encoding="utf-8")
    ids = re.findall(r"^- id: ([a-z0-9-]+)\s*$", text, re.MULTILINE)
    assert set(ids) == worker.KNOWN_PLUGINS
    patch = {entry["id"]: entry for entry in worker.profile_patch(task(), "http://127.0.0.1:1/v1")}
    assert set(patch) == set(ids)
    for name in (
        "remote-access",
        "typert-gateway",
        "plugin-manager",
        "tool-plugin-manager",
        "config-editor",
        "settings",
        "web",
        "tool-web",
        "mcp-resources",
        "tool-subagent",
        "llm-deepseek",
        "session-telemetry-otel",
        "tool-todo",
    ):
        assert patch[name]["disabled"] is True
    for name in ("agent-loop", "skill-office", "workspace-dependencies", "tool-bash", "tool-fs"):
        assert patch[name]["disabled"] is False
    fs = patch["skill-filesystem"]["config"]
    assert fs == {
        "includeDefaultRoots": False,
        "customSkillDirs": [str(worker.TASK_ROOT / "skills")],
        "watch": False,
    }
    assert patch["sdk-jsonrpc-server"]["config"]["maxTokensAsSuccess"] is False


@pytest.mark.parametrize(
    "path",
    ["../outside.py", "/etc/config", "a/../../escape", "a//SKILL.md", "a/", "C:/user/file", "a\\b"],
)
def test_task_rejects_skill_path_escape_and_ambiguity(path):
    value = task()
    value["skill_files"][0]["path"] = path
    with pytest.raises(ValueError, match="office_agent_skill_path_invalid"):
        worker.validate_task(value)


def test_task_limits_and_no_user_provider_options():
    worker.validate_task(task())
    value = task()
    value["base_url"] = "https://unapproved.invalid"
    with pytest.raises(ValueError, match="office_agent_task_invalid"):
        worker.validate_task(value)
    value = task()
    value["timeout_seconds"] = worker.MAX_TASK_SECONDS + 1
    with pytest.raises(ValueError, match="office_agent_budget_invalid"):
        worker.validate_task(value)


def test_worker_deadline_matches_host_contract_and_accepts_exact_maximum():
    from app.domain.skill_runtime.office import OFFICE_MAX_ELAPSED_MS

    assert worker.MAX_TASK_SECONDS == 240
    assert worker.MAX_TASK_SECONDS * 1000 == OFFICE_MAX_ELAPSED_MS
    value = task()
    value["timeout_seconds"] = worker.MAX_TASK_SECONDS
    worker.validate_task(value)


def test_health_rejects_manifest_budget_mismatch(monkeypatch, tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"max_task_seconds": 120}), encoding="utf-8")
    monkeypatch.setattr(worker, "IMAGE_MANIFEST", manifest)
    monkeypatch.setattr(worker, "require_container", lambda: None)
    monkeypatch.setattr(worker, "runtime_resources", lambda: None)
    with pytest.raises(ValueError, match="office_agent_budget_manifest_mismatch"):
        worker.health()


@pytest.mark.parametrize(
    "changed", [None, "skills_v1_office_operations.py", "office_workbook_copy_core.py"]
)
def test_health_checks_actual_office_and_copy_resources(monkeypatch, tmp_path, changed):
    value = {
        "max_task_seconds": worker.MAX_TASK_SECONDS,
        "max_task_file_bytes": worker.MAX_TASK_FILE_BYTES,
        "skill_files": [],
        "resource_hashes": {
            name: "a" * 64
            for name in ("agent-worker.py", "office-worker.py", "office-copy-core.py")
        },
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(value), encoding="utf-8")
    monkeypatch.setattr(worker, "IMAGE_MANIFEST", manifest)
    monkeypatch.setattr(worker, "require_container", lambda: None)
    monkeypatch.setattr(worker, "runtime_resources", lambda: None)
    monkeypatch.setattr(worker, "digest", lambda path: ("b" if path.name == changed else "a") * 64)
    if changed:
        with pytest.raises(ValueError, match="office_agent_resource_hash_mismatch"):
            worker.health()
    else:
        assert worker.health() == value


def test_task_total_file_budget_accepts_eight_mib_and_rejects_one_more_byte():
    assert worker.MAX_TASK_FILE_BYTES == 8 * 1024 * 1024
    block = base64.b64encode(b"x" * (256 * 1024)).decode()
    value = task()
    value["skill_files"] = [
        {"path": f"material/part-{index:03}.txt", "data": block} for index in range(32)
    ]
    worker.validate_task(value)
    value["skill_files"].append({"path": "material/extra.txt", "data": "eA=="})
    with pytest.raises(ValueError, match="office_agent_skill_budget_exceeded"):
        worker.validate_task(value)


def test_task_individual_file_limit_and_count_remain_bounded():
    value = task()
    value["skill_files"] = [
        {"path": f"material/part-{index:03}.txt", "data": "eA=="} for index in range(64)
    ]
    worker.validate_task(value)
    value["skill_files"].append({"path": "material/extra.txt", "data": "eA=="})
    with pytest.raises(ValueError, match="office_agent_skill_files_invalid"):
        worker.validate_task(value)
    value["skill_files"] = [
        {
            "path": "material/too-large.txt",
            "data": base64.b64encode(b"x" * (256 * 1024 + 1)).decode(),
        }
    ]
    with pytest.raises(ValueError, match="office_agent_skill_budget_exceeded"):
        worker.validate_task(value)


def test_health_rejects_manifest_file_budget_mismatch(monkeypatch, tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "max_task_seconds": worker.MAX_TASK_SECONDS,
                "max_task_file_bytes": 2 * 1024 * 1024,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(worker, "IMAGE_MANIFEST", manifest)
    monkeypatch.setattr(worker, "require_container", lambda: None)
    monkeypatch.setattr(worker, "runtime_resources", lambda: None)
    with pytest.raises(ValueError, match="office_agent_file_budget_manifest_mismatch"):
        worker.health()


def test_model_transport_preserves_text_tools_and_validates_with_host_dto():
    request = {
        "model": "approved-model",
        "stream": True,
        "stream_options": {"include_usage": True},
        "messages": [
            {
                "role": "user",
                "content": [{"type": "text", "text": "hello"}, {"type": "text", "text": " world"}],
            }
        ],
        "max_completion_tokens": 100,
    }
    normalized = worker.normalize_model_request(request)
    parsed = ToolTurnRequestV1.model_validate(normalized)
    assert parsed.stream is False and parsed.max_tokens == 100
    assert parsed.messages[0].content == "hello world"
    assert request["stream"] is True
    with pytest.raises(ValueError, match="budget_conflict"):
        worker.normalize_model_request(dict(request, max_tokens=99))
    request["messages"][0]["content"] = [
        {"type": "image_url", "image_url": {"url": "https://elsewhere.invalid"}}
    ]
    with pytest.raises(ValueError, match="modality_rejected"):
        worker.normalize_model_request(request)


def test_broker_http_sse_preserves_tool_calls_and_usage(monkeypatch):
    emitted = []
    monkeypatch.setattr(worker, "emit", emitted.append)
    monkeypatch.setattr(
        worker, "read_message", lambda: {"id": emitted[-1]["id"], "response": response()}
    )
    server = worker.BrokerServer(task(), "synthetic-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        connection.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(
                {
                    "model": "approved-model",
                    "stream": True,
                    "messages": [{"role": "user", "content": "synthetic"}],
                }
            ),
            {"Authorization": "Bearer synthetic-token", "Connection": "close"},
        )
        returned = connection.getresponse()
        assert returned.status == 200
        payload = returned.read().decode()
        chunks = [
            json.loads(line[6:]) for line in payload.splitlines() if line.startswith("data: {")
        ]
        assert emitted[0]["type"] == "model_request"
        assert emitted[0]["request"]["stream"] is False
        assert chunks[0]["choices"][0]["delta"]["tool_calls"][0]["function"]["name"] == "bash"
        assert chunks[1]["choices"][0]["finish_reason"] == "tool_calls"
        assert chunks[2]["usage"]["total_tokens"] == 12
        assert payload.endswith("data: [DONE]\n\n")
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_broker_rejects_wrong_identity_before_host_message(monkeypatch):
    emitted = []
    monkeypatch.setattr(worker, "emit", emitted.append)
    server = worker.BrokerServer(task(), "synthetic-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        connection.request(
            "POST",
            "/v1/chat/completions",
            json.dumps({"model": "other-model"}),
            {"Authorization": "Bearer synthetic-token", "Connection": "close"},
        )
        returned = connection.getresponse()
        assert returned.status == 403
        returned.read()
        assert not emitted and server.failed
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_bare_host_execution_fails_closed_without_starting_harness():
    if sys.platform == "linux" and Path("/.dockerenv").exists():
        pytest.skip("this check specifically exercises non-container hosts")
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(SCRIPT)],
        input=json.dumps(task()) + "\n",
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout) == {"type": "error", "code": "office_agent_container_required"}


def test_image_installs_only_pinned_official_resources_at_build():
    recipe = (ROOT / "scripts/skills-v1-dsh.Dockerfile").read_text()
    assert 'LABEL enterprise-rag.office.sdk="0.2.1rc2"' in recipe
    assert "USER 10001:10001" in recipe and "--prepare-resources" in recipe
    copies = [line for line in recipe.splitlines() if line.startswith("COPY ")]
    assert copies == [
        "COPY skills_v1_dsh_agent_worker.py /opt/enterprise-office/worker.py",
        "COPY skills_v1_office_operations.py /opt/enterprise-office/skills_v1_office_operations.py",
        "COPY office_workbook_copy_core.py /opt/enterprise-office/office_workbook_copy_core.py",
    ]
