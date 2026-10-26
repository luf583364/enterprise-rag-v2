"""Container-only official Harness adapter; stdin/stdout is the model broker.

This does not implement an agent loop. The official SDK owns all tool calls and
repairs. Candidate bytes and blocks remain untrusted until host verification.
No provider credential, host mount, automatic download or direct network route
is required at runtime. Only --prepare-resources (image build) downloads.
"""

from __future__ import annotations

import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import re
import signal
import stat
import sys
import threading
import time
import uuid

VERSION = "0.2.1rc2"
MAX_TASK_SECONDS = 240
MAX_TASK_FILE_BYTES = 8 * 1024 * 1024
PROFILE_ID = "enterprise-office-sdk.v1"
MAX_WIRE = 72 * 1024 * 1024
MAX_ARTIFACT = 50 * 1024 * 1024
IMAGE_MANIFEST = Path("/opt/enterprise-office/manifest.json")
RESOURCE_ROOT = Path("/opt/dsh-resources")
TASK_ROOT = Path("/task/work")
PROVIDER = "enterprise-broker"
# These are exact plugin IDs in the installed 0.2.1rc2 sdk profile. All other
# IDs are explicitly disabled; a future SDK's new plugin fails the build gate.
ALLOWED_PLUGINS = frozenset(
    """
timer llm session session-log-deepseek typert typert-loader user-questions agent
jobs authorization credentials llm-pi-ai session-persistence-jsonl
attachment-local session-query-sqlite working-directory tool-working-directory
session-projection storage storage-json storage-domain session-projection-cache
subprocess sandbox sandbox-policy bash-sandbox approval permission shell-env
tool-bash tool-jobs fs-observation-policy tool-fs tool-fs-search skill
skill-filesystem tool-skill token-meter compaction-basic timeout-policy
spill-local spill-policy session-checkpoint-policy tool-result-pruner image-offload
repeat-tool-reminder tools system-prompt agent-loop fs-sandbox
sdk-app-startup sdk-jsonrpc-server workspace-dependencies skill-office
""".split()
)
KNOWN_PLUGINS = ALLOWED_PLUGINS | frozenset(
    """
tool-todo
tool-plugin-manager plugin-manager hmr deepseek-llm-api-extensions typert-gateway
remote-access session-title session-title-llm plugin-package-inventory-deepseek
agent-default-model llm-retry config-editor settings deepseek-account otel
session-telemetry-otel pwsh-sandbox tool-pwsh agent-instructions commands
command-feedback goal goal-round-driver command-goal plan-mode command-compact
subagent subagent-spawn-in-process subagent-fork-in-process tool-subagent-control
tool-subagent-list-agents tool-subagent tool-subagent-fork ptc-runtime workflow-ptc
tool-workflow tool-goal web web-search-deepseek web-deepseek-api web-fetch-http
tool-web mcp-resources llm-deepseek llm-deepseek-account
""".split()
)


def emit(value):
    sys.stdout.write(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    )
    sys.stdout.flush()


def read_message():
    line = sys.stdin.buffer.readline(MAX_WIRE + 1)
    if not line or len(line) > MAX_WIRE or not line.endswith(b"\n"):
        raise ValueError("office_agent_protocol_invalid")
    result = json.loads(line)
    if not isinstance(result, dict):
        raise ValueError("office_agent_protocol_invalid")
    return result


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def tree_digest(root):
    result = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            # Official standalone Python contains internal interpreter links.
            if not path.resolve(strict=True).is_relative_to(root.resolve()):
                raise ValueError("office_agent_resource_link_external")
            result.update(path.relative_to(root).as_posix().encode() + b"\0link\0")
            result.update(os.readlink(path).encode() + b"\n")
        elif path.is_file() and "__pycache__" not in path.parts:
            result.update(path.relative_to(root).as_posix().encode() + b"\0")
            result.update(digest(path).encode() + b"\n")
    return result.hexdigest()


def runtime_resources():
    import deepseek_harness_runtime as runtime

    if any(
        importlib.metadata.version(name) != VERSION
        for name in ("deepseek-harness-sdk", "deepseek-harness-runtime-bin")
    ):
        raise ValueError("office_agent_sdk_version_mismatch")
    executable = runtime.bundled_runtime_path()
    target = (
        "linux-arm64" if os.uname().machine in {"aarch64", "arm64"} else "linux-x64"
    )
    distribution = executable.parent / target
    downloads = json.loads((distribution / "downloads.json").read_text())
    identity = downloads["identity"]
    primary = RESOURCE_ROOT / identity / "primary" / "primary-runtime"
    if not (primary / "runtime.json").is_file():
        raise ValueError("office_agent_primary_missing")
    from deepseek_harness_runtime._resources import validate_resources

    validate_resources(primary.parent, target)
    node, cli = map(Path, runtime.resolve_office_launch_args())  # Never downloads.
    return executable, distribution, primary, node, cli


def profile_patch(task, broker_url, *, root=TASK_ROOT):
    """JSON is also YAML, so SDK --patch consumes this without a new parser."""
    patches = [
        {"id": name, "disabled": name not in ALLOWED_PLUGINS}
        for name in sorted(KNOWN_PLUGINS)
    ]
    overrides = {
        "skill-filesystem": {
            "includeDefaultRoots": False,
            "customSkillDirs": [str(root / "skills")],
            "watch": False,
        },
        "sandbox-policy": {"mode": "danger-full-access", "workspaceRoot": str(root)},
        # The actual security boundary is the host's nonprivileged, no-network,
        # readonly container. Nested bwrap is unavailable after cap-drop ALL.
        "approval": {"policy": "never"},
        "llm-pi-ai": {
            "providers": {
                PROVIDER: {
                    "api": "openai-completions",
                    "apiKeyEnv": "OFFICE_BROKER_LOCAL_TOKEN",
                    "baseURL": broker_url,
                    "models": [
                        {
                            "id": task["model"],
                            "contextWindow": task["context_tokens"],
                            "maxTokens": task["max_output_tokens"],
                            "input": ["text"],
                            "reasoningEfforts": False,
                        }
                    ],
                    "compat": {
                        "supportsDeveloperRole": False,
                        "supportsStore": False,
                        "supportsReasoningEffort": False,
                        "maxTokensField": "max_tokens",
                    },
                }
            }
        },
        "sdk-jsonrpc-server": {"maxTokensAsSuccess": False},
    }
    for entry in patches:
        if entry["id"] in overrides:
            entry["config"] = overrides[entry["id"]]
    return patches


def prepare_resources():
    """Explicit build step only. No task or health check invokes this."""
    import deepseek_harness_runtime as runtime
    import PIL
    import subprocess

    # BuildKit does not create /.dockerenv for RUN stages. The explicit marker
    # exists only on the Dockerfile build command; task entry still requires
    # the separate hardened runtime checks in require_container().
    if (
        sys.platform != "linux"
        or os.geteuid() != 0
        or os.environ.get("OFFICE_IMAGE_BUILD") != "1"
    ):
        raise ValueError("office_agent_build_only")
    if importlib.metadata.version("Pillow") != "12.3.0":
        raise ValueError("office_agent_renderer_version_mismatch")
    runtime.download_primary_runtime()
    runtime.download_office()
    executable, distribution, primary, node, _ = runtime_resources()
    default = subprocess.run(
        [str(executable), "--profile", "sdk", "--dump-default-config"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    identifiers = re.findall(r"^- id: ([a-z0-9-]+)\s*$", default, re.MULTILINE)
    if len(identifiers) != len(set(identifiers)) or set(identifiers) != KNOWN_PLUGINS:
        raise ValueError("office_agent_sdk_profile_changed")
    hashes = {
        "agent-worker.py": digest(Path(__file__)),
        "dsh-runtime.exe": digest(executable),
        "dsh-downloads.json": digest(distribution / "downloads.json"),
        "primary-runtime.tree": tree_digest(primary.parent),
        "office-sidecar.tree": tree_digest(node.parents[2]),
        "sdk-default-profile": hashlib.sha256(default.encode()).hexdigest(),
        "office-worker.py": digest(
            Path(__file__).with_name("skills_v1_office_operations.py")
        ),
        "office-copy-core.py": digest(Path(__file__).with_name("office_workbook_copy_core.py")),
        "office-openpyxl.tree": tree_digest(Path(__import__("openpyxl").__file__).parent),
        "office-et-xmlfile.tree": tree_digest(Path(__import__("et_xmlfile").__file__).parent),
        "office-pillow.tree": tree_digest(Path(PIL.__file__).parent),
        "profile-policy": hashlib.sha256(
            json.dumps(
                profile_patch(
                    {
                        "model": "pinned",
                        "context_tokens": 32000,
                        "max_output_tokens": 4096,
                    },
                    "http://127.0.0.1:1/v1",
                ),
                sort_keys=True,
            ).encode()
        ).hexdigest(),
    }
    files = []
    for path in sorted((distribution / "office-skills").rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink() or path.stat().st_size > 128 * 1024:
            raise ValueError("office_agent_skill_resource_invalid")
        relative = path.relative_to(distribution / "office-skills").as_posix()
        hashes[relative] = digest(path)
        files.append(
            {"path": relative, "data": base64.b64encode(path.read_bytes()).decode()}
        )
    manifest = {
        "sdk_version": VERSION,
        "runtime_version": VERSION,
        "profile_id": PROFILE_ID,
        "max_task_seconds": MAX_TASK_SECONDS,
        "max_task_file_bytes": MAX_TASK_FILE_BYTES,
        "resource_hashes": hashes,
        "skill_files": files,
    }
    IMAGE_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    IMAGE_MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )


def require_container():
    if (
        sys.platform != "linux"
        or not Path("/.dockerenv").is_file()
        or os.geteuid() == 0
    ):
        raise ValueError("office_agent_container_required")
    # Defense-in-depth verification; host also inspects Docker security config.
    status = Path("/proc/self/status").read_text()
    if not re.search(r"^CapEff:\s*0+$", status, re.MULTILINE):
        raise ValueError("office_agent_capabilities_rejected")
    if not re.search(r"^NoNewPrivs:\s*1$", status, re.MULTILINE):
        raise ValueError("office_agent_privileges_rejected")
    if set(os.listdir("/sys/class/net")) != {"lo"}:
        raise ValueError("office_agent_network_rejected")
    if not os.statvfs("/").f_flag & os.ST_RDONLY:
        raise ValueError("office_agent_readonly_root_required")
    mounts = [line.split() for line in Path("/proc/mounts").read_text().splitlines()]
    if not any(item[1] == "/task" and item[2] == "tmpfs" for item in mounts):
        raise ValueError("office_agent_private_workspace_required")


def health():
    require_container()
    runtime_resources()
    value = json.loads(IMAGE_MANIFEST.read_text(encoding="utf-8"))
    if value.get("max_task_seconds") != MAX_TASK_SECONDS:
        raise ValueError("office_agent_budget_manifest_mismatch")
    if value.get("max_task_file_bytes") != MAX_TASK_FILE_BYTES:
        raise ValueError("office_agent_file_budget_manifest_mismatch")
    if value["resource_hashes"]["agent-worker.py"] != digest(Path(__file__)):
        raise ValueError("office_agent_worker_hash_mismatch")
    resources = {"office-worker.py": "skills_v1_office_operations.py"}
    if "office-copy-core.py" in value["resource_hashes"]:
        resources["office-copy-core.py"] = "office_workbook_copy_core.py"
    for name, filename in resources.items():
        if value["resource_hashes"].get(name) != digest(Path(__file__).with_name(filename)):
            raise ValueError("office_agent_resource_hash_mismatch")
    for item in value["skill_files"]:
        if (
            hashlib.sha256(base64.b64decode(item["data"], validate=True)).hexdigest()
            != value["resource_hashes"][item["path"]]
        ):
            raise ValueError("office_agent_skill_hash_mismatch")
    return value


def validate_task(task):
    keys = {
        "prompt",
        "session_id",
        "timeout_seconds",
        "model",
        "context_tokens",
        "max_output_tokens",
        "output_format",
        "skill_files",
    }
    if set(task) != keys:
        raise ValueError("office_agent_task_invalid")
    if not isinstance(task["prompt"], str) or not 1 <= len(task["prompt"]) <= 1_200_000:
        raise ValueError("office_agent_prompt_invalid")
    if not isinstance(task["session_id"], str) or not re.fullmatch(
        r"[a-zA-Z0-9_-]{1,96}", task["session_id"]
    ):
        raise ValueError("office_agent_session_invalid")
    if not isinstance(task["model"], str) or not 1 <= len(task["model"]) <= 200:
        raise ValueError("office_agent_model_invalid")
    if (
        type(task["timeout_seconds"]) not in {int, float}
        or not 1 <= task["timeout_seconds"] <= MAX_TASK_SECONDS
        or type(task["context_tokens"]) is not int
        or not 4096 <= task["context_tokens"] <= 2_000_000
        or type(task["max_output_tokens"]) is not int
        or not 64 <= task["max_output_tokens"] <= min(32768, task["context_tokens"])
    ):
        raise ValueError("office_agent_budget_invalid")
    if task["output_format"] not in {"docx", "xlsx", "pptx"}:
        raise ValueError("office_agent_output_format_invalid")
    files = task["skill_files"]
    if not isinstance(files, list) or not 1 <= len(files) <= 64:
        raise ValueError("office_agent_skill_files_invalid")
    total, names = 0, set()
    for item in files:
        if not isinstance(item, dict) or set(item) != {"path", "data"}:
            raise ValueError("office_agent_skill_files_invalid")
        name = item["path"]
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z0-9_.\-/]{1,240}", name
        ):
            raise ValueError("office_agent_skill_path_invalid")
        path = PurePosixPath(name)
        if (
            path.is_absolute()
            or any(part in {"", ".", ".."} for part in name.split("/"))
            or name in names
        ):
            raise ValueError("office_agent_skill_path_invalid")
        names.add(name)
        data = base64.b64decode(item["data"], validate=True)
        total += len(data)
        if not data or len(data) > 256 * 1024 or total > MAX_TASK_FILE_BYTES:
            raise ValueError("office_agent_skill_budget_exceeded")


def sse_response(response):
    choices = response.get("choices")
    if not isinstance(choices, list) or len(choices) != 1:
        raise ValueError("office_agent_model_response_invalid")
    choice = choices[0]
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise ValueError("office_agent_model_response_invalid")
    delta = {
        key: value
        for key, value in message.items()
        if key in {"role", "content", "reasoning_content", "reasoning"}
    }
    if "tool_calls" in message:
        delta["tool_calls"] = [
            dict(call, index=index) for index, call in enumerate(message["tool_calls"])
        ]
    common = {
        "id": response.get("id", "chatcmpl-office"),
        "object": "chat.completion.chunk",
        "created": response.get("created", int(time.time())),
        "model": response.get("model", ""),
    }
    chunks = [
        dict(common, choices=[{"index": 0, "delta": delta, "finish_reason": None}]),
        dict(
            common,
            choices=[
                {
                    "index": 0,
                    "delta": {},
                    "finish_reason": choice.get("finish_reason", "stop"),
                }
            ],
        ),
    ]
    if "usage" in response:
        chunks.append(dict(common, choices=[], usage=response["usage"]))
    return (
        b"".join(
            b"data: " + json.dumps(chunk, ensure_ascii=False).encode() + b"\n\n"
            for chunk in chunks
        )
        + b"data: [DONE]\n\n"
    )


def normalize_model_request(request):
    """Lossless text transport adaptation; unsupported modalities fail closed."""
    request = json.loads(json.dumps(request))
    request["stream"] = False
    request.pop("stream_options", None)
    if "max_completion_tokens" in request:
        budget = request.pop("max_completion_tokens")
        if "max_tokens" in request and request["max_tokens"] != budget:
            raise ValueError("office_agent_model_budget_conflict")
        request["max_tokens"] = budget
    messages = request.get("messages")
    if not isinstance(messages, list):
        raise ValueError("office_agent_model_messages_invalid")
    for message in messages:
        if not isinstance(message, dict):
            raise ValueError("office_agent_model_messages_invalid")
        content = message.get("content")
        if isinstance(content, list):
            if any(
                not isinstance(block, dict)
                or set(block) != {"type", "text"}
                or block["type"] != "text"
                or not isinstance(block["text"], str)
                for block in content
            ):
                raise ValueError("office_agent_model_modality_rejected")
            message["content"] = "".join(block["text"] for block in content)
        elif content is not None and not isinstance(content, str):
            raise ValueError("office_agent_model_modality_rejected")
    return request


class BrokerServer(HTTPServer):
    def __init__(self, task, token):
        super().__init__(("127.0.0.1", 0), BrokerHandler)
        self.task, self.token, self.rounds = task, token, 0
        self.failed = False


class BrokerHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_POST(self):
        try:
            if (
                self.path != "/v1/chat/completions"
                or self.client_address[0] != "127.0.0.1"
                or self.headers.get("Authorization") != f"Bearer {self.server.token}"
            ):
                raise ValueError("office_agent_broker_route_rejected")
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= MAX_WIRE:
                raise ValueError("office_agent_broker_budget_exceeded")
            request = json.loads(self.rfile.read(length))
            if (
                not isinstance(request, dict)
                or request.get("model") != self.server.task["model"]
            ):
                raise ValueError("office_agent_broker_model_mismatch")
            self.server.rounds += 1
            if self.server.rounds > 24:
                raise ValueError("office_agent_model_round_budget_exceeded")
            streamed = bool(request.get("stream", False))
            request = normalize_model_request(request)
            request_id = uuid.uuid4().hex
            emit({"type": "model_request", "id": request_id, "request": request})
            reply = read_message()
            if set(reply) != {"id", "response"} or reply["id"] != request_id:
                raise ValueError("office_agent_model_broker_refused")
            response = reply["response"]
            if not isinstance(response, dict):
                raise ValueError("office_agent_model_response_invalid")
            body = sse_response(response) if streamed else json.dumps(response).encode()
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/event-stream" if streamed else "application/json"
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            self.server.failed = True
            body = b'{"error":{"message":"enterprise_model_broker_refused","type":"permission_error"}}'
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


def read_output(path, *, root, limit):
    if not path.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
        raise ValueError("office_agent_output_path_rejected")
    # O_NOFOLLOW also closes the symlink check/open race at the final component.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("office_agent_output_size_rejected")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            result = stream.read(limit + 1)
        if len(result) > limit:
            raise ValueError("office_agent_output_size_rejected")
        return result
    finally:
        os.close(descriptor)


def run(task):
    from deepseek_harness import DeepSeekHarness

    health()
    validate_task(task)
    _, _, primary, _, _ = runtime_resources()
    root = TASK_ROOT
    root.mkdir(mode=0o700, exist_ok=False)
    for directory in (root / "home", root / "dsh-home", root / "skills"):
        directory.mkdir(mode=0o700, exist_ok=False)
    for item in task["skill_files"]:
        destination = root / "skills" / item["path"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(base64.b64decode(item["data"], validate=True))
    token = uuid.uuid4().hex
    broker = BrokerServer(task, token)
    threading.Thread(target=broker.serve_forever, daemon=True).start()
    patch = root / "enterprise-profile.json"
    patch.write_text(
        json.dumps(profile_patch(task, f"http://127.0.0.1:{broker.server_port}/v1")),
        encoding="utf-8",
    )
    os.environ.update(
        {
            "HOME": str(root / "home"),
            "DSH_HOME": str(root / "dsh-home"),
            "DSH_TELEMETRY_MODE": "OFF",
            "DSH_PERMISSION_MODE": "danger-full-access",
            "DSH_PRIMARY_RUNTIME": str(primary),
            "OFFICE_BROKER_LOCAL_TOKEN": token,
            "DSH_MAX_TOKENS_AS_SUCCESS": "false",
        }
    )
    signal.signal(signal.SIGALRM, lambda *_: os._exit(124))
    signal.setitimer(signal.ITIMER_REAL, task["timeout_seconds"])
    prompt = task["prompt"] + (
        f"\n\nWrite the final Office file to /task/work/result.{task['output_format']}. "
        "Write /task/work/candidate.json as an object with a blocks array following the supplied "
        "contract. Use the official office skill and workspace dependency tools. Do not write a "
        "success claim if the artifact is missing. All facts and numbers will be independently "
        "checked against supplied sources, including the actual document bytes."
    )
    try:
        with DeepSeekHarness(
            provider=PROVIDER,
            model=task["model"],
            profile="sdk",
            cwd=str(root),
            runtime_cwd=str(root),
            dsh_home=str(root / "dsh-home"),
            patches=(str(patch),),
            max_tokens=task["max_output_tokens"],
            request_timeout_seconds=task["timeout_seconds"],
            initialize_timeout_seconds=min(30, task["timeout_seconds"]),
        ) as harness:
            result = harness.run(prompt, session_id=task["session_id"])
        if broker.failed or result.finish_reason != "completed":
            raise ValueError("office_agent_run_incomplete")
        data = read_output(
            root / f"result.{task['output_format']}", root=root, limit=MAX_ARTIFACT
        )
        sidecar = json.loads(
            read_output(root / "candidate.json", root=root, limit=4 * 1024 * 1024)
        )
        blocks = sidecar.get("blocks") if isinstance(sidecar, dict) else None
        if (
            not data.startswith(b"PK\x03\x04")
            or not isinstance(blocks, list)
            or not 1 <= len(blocks) <= 512
        ):
            raise ValueError("office_agent_candidate_invalid")
        return {
            "type": "result",
            "artifact": base64.b64encode(data).decode(),
            "blocks": blocks,
        }
    finally:
        broker.shutdown()
        broker.server_close()
        signal.setitimer(signal.ITIMER_REAL, 0)


def main():
    if sys.argv[1:] == ["--prepare-resources"]:
        prepare_resources()
        return
    if sys.argv[1:] == ["--health"]:
        emit({"type": "health", "manifest": health()})
        return
    if sys.argv[1:]:
        raise ValueError("office_agent_arguments_invalid")
    require_container()  # Reject host bare-run before importing/starting SDK.
    task = read_message()
    if task.get("operation") in {"convert", "recalculate", "render_images", "apply_copy"}:
        health()
        expected = {"operation", "format", "data", "timeout_ms"}
        if task["operation"] == "apply_copy":
            expected.add("copy_plan")
        if set(task) != expected:
            raise ValueError("office_agent_operation_invalid")
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "office_operations",
            Path(__file__).with_name("skills_v1_office_operations.py"),
        )
        operations = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(operations)
        TASK_ROOT.mkdir(mode=0o700, exist_ok=False)
        signal.signal(signal.SIGALRM, lambda *_: os._exit(124))
        signal.alarm(120)
        check = None
        if task["operation"] == "apply_copy":
            files, check = operations.copy_command(task, TASK_ROOT)
        else:
            files = operations.office_command(task, TASK_ROOT)
        if sum(item["byte_size"] for item in files) > MAX_ARTIFACT:
            raise ValueError("office_agent_output_size_rejected")
        payload = {"type": "operation_result", "files": files}
        if check is not None:
            payload["copy_check"] = check
        emit(payload)
        return
    emit(run(task))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        code = str(exc)
        if not re.fullmatch(r"office_agent_[a-z_]+", code):
            code = "office_agent_failed"
        emit({"type": "error", "code": code})
        raise SystemExit(1)
