"""Deterministic Office authoring and bounded official Office CLI operations.

Only static renderer code runs. The isolated Python environment has no model
credentials, Agent session, skill script loader, or implicit resource download.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
import io
import json
import os
import platform
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import tempfile
from threading import Lock
from typing import Literal
from uuid import uuid4
import zipfile

from app.application.office_skill_runtime import (
    expected_office_policy_diffs,
    office_policy_diff_text,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.skill_runtime.office import (
    OFFICE_HEADINGS,
    OFFICE_MEDIA_TYPES,
    OfficeCandidateBlockV1,
    OfficeCandidatePayloadV1,
    OfficeCandidateSourceRefV1,
    OfficeExecutionBindingV1,
    OfficeFormat,
    OfficeSkillInvocationV1,
    OfficeSourceSupportV1,
)
from app.infrastructure.storage.office_artifacts import OfficeArtifactStore, inspect_office_bytes

MAX_BYTES = 50 * 1024 * 1024
MAX_WIRE = 72 * 1024 * 1024
_FORMULA_FUNCTIONS = frozenset(
    {
        "SUM",
        "AVERAGE",
        "MIN",
        "MAX",
        "COUNT",
        "COUNTA",
        "ABS",
        "ROUND",
        "ROUNDUP",
        "ROUNDDOWN",
        "IF",
        "AND",
        "OR",
        "NOT",
    }
)


class OfficeDocumentError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class OfficeOperationFile:
    name: str
    format: str
    media_type: str
    data: bytes
    sha256: str
    backend: str
    missing_fonts: tuple[str, ...]
    page: int | None = None
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True)
class OfficeOperationResult:
    files: tuple[OfficeOperationFile, ...]
    source_sha256: str | None = None
    # Conversion/recalculation never grants success or download permission.
    verification_state: Literal["unverified_operation"] = "unverified_operation"


def build_office_blocks(invocation: OfficeSkillInvocationV1) -> tuple[OfficeCandidateBlockV1, ...]:
    heading = {
        "meeting_minutes": "会议纪要",
        "policy_comparison": "制度对比报告",
        "verified_report": "分析报告",
    }[invocation.kind]
    assert heading in OFFICE_HEADINGS
    blocks = [OfficeCandidateBlockV1(block_id="title", kind="heading", text=heading)]
    if invocation.kind == "policy_comparison":
        blocks.extend(
            OfficeCandidateBlockV1(
                block_id=f"diff-{index}",
                kind="policy_diff",
                text=office_policy_diff_text(change),
                policy_diff=change,
            )
            for index, change in enumerate(expected_office_policy_diffs(invocation))
        )
    else:
        for source in invocation.sources:
            for number, line in enumerate(source.text.splitlines(), 1):
                if not line.strip():
                    continue
                blocks.append(
                    OfficeCandidateBlockV1(
                        block_id=f"fact-{len(blocks)}",
                        kind="fact",
                        text=line,
                        supports=(
                            OfficeSourceSupportV1(
                                source_id=source.source_id,
                                source_text_sha256=source.text_sha256,
                                locator=f"{source.locator}#line={number}",
                                quote=line,
                            ),
                        ),
                    )
                )
        if invocation.kind == "meeting_minutes":
            # Unconfirmed slots are explicit placeholders, never inferred names/dates.
            text_lines = [
                line.strip() for source in invocation.sources for line in source.text.splitlines()
            ]
            for label, prefix in (
                ("负责人：待确认", r"^(?:负责人|责任人)\s*[:：]\s*\S"),
                ("完成时间：待确认", r"^(?:完成时间|截止时间)\s*[:：]\s*\S"),
            ):
                if not any(re.search(prefix, line) for line in text_lines):
                    blocks.append(
                        OfficeCandidateBlockV1(
                            block_id=f"unknown-{len(blocks)}", kind="unknown", text=label
                        )
                    )
    if not 1 < len(blocks) <= 512:
        raise OfficeDocumentError("office_blocks_budget_exceeded_or_empty")
    return tuple(blocks)


def _minimal_environment(workspace: Path, cache: Path, python: Path) -> dict[str, str]:
    home, temp = workspace / "home", workspace / "temp"
    home.mkdir()
    temp.mkdir()
    environment = {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home),
        "LOCALAPPDATA": str(home),
        "TMP": str(temp),
        "TEMP": str(temp),
        "TMPDIR": str(temp),
        "DSH_RESOURCE_CACHE": str(cache),
        "DSH_HOME": str(home),
        "DSH_TELEMETRY_MODE": "OFF",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PATH": str(python.parent),
        "OFFICE_PARENT_PID": str(os.getpid()),
    }
    if os.name == "nt":
        system = Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve(strict=True)
        environment.update(
            SystemRoot=str(system),
            WINDIR=str(system),
            PROCESSOR_ARCHITECTURE=platform.machine(),
            PATH=os.pathsep.join((str(python.parent), str(system / "System32"))),
        )
    return environment


def _kill_process_tree(process: subprocess.Popen) -> None:
    """Kill the actual CLI/native descendants, then reap the owning worker."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run(
            [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    process.wait(timeout=10)


class _WindowsJob:
    """Kernel-owned kill-on-close boundary, including unexpected API process death."""

    def __init__(self, process: subprocess.Popen):
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_longlong),
                ("job_time", ctypes.c_longlong),
                ("flags", wintypes.DWORD),
                ("min_ws", ctypes.c_size_t),
                ("max_ws", ctypes.c_size_t),
                ("active", wintypes.DWORD),
                ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD),
            ]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("basic", Basic),
                ("io", ctypes.c_ulonglong * 6),
                ("process_memory", ctypes.c_size_t),
                ("job_memory", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t),
                ("peak_job", ctypes.c_size_t),
            ]

        self.name = f"Local\\enterprise-office-{uuid4().hex}"
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        api.CreateJobObjectW.restype = wintypes.HANDLE
        api.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api, self.handle = api, api.CreateJobObjectW(None, self.name)
        limits = Extended()
        limits.basic.flags = (
            0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; children cannot break away.
        )
        if (
            not self.handle
            or not api.SetInformationJobObject(
                self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            )
            or not api.AssignProcessToJobObject(self.handle, int(process._handle))
        ):
            self.close()
            raise OfficeDocumentError("office_process_job_unavailable")

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None

    def terminate(self):
        if self.handle:
            _stop_windows_job(self.api, self.handle)


def _stop_windows_job(api, handle):
    import ctypes
    from ctypes import wintypes
    import time

    class Accounting(ctypes.Structure):
        _fields_ = [
            ("times", ctypes.c_longlong * 4),
            ("page_faults", wintypes.DWORD),
            ("processes", wintypes.DWORD),
            ("active", wintypes.DWORD),
            ("terminated", wintypes.DWORD),
        ]

    api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    api.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    if not api.TerminateJobObject(handle, 1):
        raise OfficeDocumentError("office_process_termination_failed")
    deadline = time.monotonic() + 10
    while True:
        info = Accounting()
        if not api.QueryInformationJobObject(
            handle, 1, ctypes.byref(info), ctypes.sizeof(info), None
        ):
            raise OfficeDocumentError("office_process_termination_unconfirmed")
        if info.active == 0:
            return
        if time.monotonic() >= deadline:
            raise OfficeDocumentError("office_process_termination_unconfirmed")
        time.sleep(0.01)


def _process_identity(pid: int) -> str | None:
    """Creation identity prevents restart cleanup from killing a reused PID."""
    if os.name != "nt":
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[19]
        except FileNotFoundError:
            return None
    import ctypes
    from ctypes import wintypes

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    api.GetProcessTimes.argtypes = [wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4)]
    api.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = api.OpenProcess(0x1000, False, pid)
    if not handle:
        if ctypes.get_last_error() in {87, 1168}:
            return None
        raise OfficeDocumentError("office_process_identity_unavailable")
    try:
        exit_code = wintypes.DWORD()
        if not api.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            raise OfficeDocumentError("office_process_identity_unavailable")
        if exit_code.value != 259:
            return None
        values = [wintypes.FILETIME() for _ in range(4)]
        if not api.GetProcessTimes(handle, *(ctypes.byref(value) for value in values)):
            raise OfficeDocumentError("office_process_identity_unavailable")
        return str(values[0].dwLowDateTime + (values[0].dwHighDateTime << 32))
    finally:
        api.CloseHandle(handle)


def _terminate_recorded_job(name: str):
    import ctypes
    from ctypes import wintypes

    if not re.fullmatch(r"Local\\enterprise-office-[a-f0-9]{32}", name):
        raise OfficeDocumentError("office_recovery_identity_invalid")
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    api.OpenJobObjectW.restype = wintypes.HANDLE
    api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = api.OpenJobObjectW(0x0008 | 0x0004, False, name)  # TERMINATE | QUERY
    if not handle:
        raise OfficeDocumentError("office_recovery_job_unavailable")
    try:
        _stop_windows_job(api, handle)
    finally:
        api.CloseHandle(handle)


def _validate_operation_input(data: bytes, kind: OfficeFormat) -> None:
    # Reject links/macros/embedded payloads before passing a file to native tools.
    inspect_office_bytes(data, kind)
    from app.infrastructure.storage.office_artifacts import _xml

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            if not name.endswith((".xml", ".rels")):
                continue
            for node in _xml(archive.read(name)).iter():
                target = node.get("Target", "")
                if re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|\\\\)", target, re.IGNORECASE):
                    raise OfficeDocumentError("office_external_reference_rejected")
                if node.tag == "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}f":
                    formula = node.text or ""
                    functions = set(re.findall(r"([A-Za-z_.]+)\s*\(", formula.upper()))
                    if (
                        not functions <= _FORMULA_FUNCTIONS
                        or not re.fullmatch(r"[A-Za-z0-9$():,+*/^%<>=. \-]+", formula)
                        or any(token in formula for token in ("[", "]", "!", "|", "\\", '"'))
                    ):
                        raise OfficeDocumentError("office_formula_not_allowed")


def _remove_workspace(workspace: Path, root: Path) -> None:
    """Bound Windows handle-release races between normal and restart cleanup."""
    import time

    if workspace.resolve() != workspace or workspace.parent != root:
        raise OfficeDocumentError("office_recovery_workspace_invalid")
    for attempt in range(100):
        try:
            shutil.rmtree(workspace)
            return
        except FileNotFoundError:
            return
        except OSError as error:
            if getattr(error, "winerror", None) not in {32, 145} or attempt == 99:
                raise
            time.sleep(0.02)


class OfficeDocumentOperations:
    """Fixed commands behind a replaceable process adapter, not a general shell."""

    def __init__(
        self,
        *,
        python_executable: Path,
        resource_cache: Path,
        workspace_root: Path,
        worker_script: Path | None = None,
        timeout_seconds: float = 120,
    ):
        self.python = Path(python_executable).resolve(strict=True)
        self.resource_cache = Path(resource_cache).resolve(strict=True)
        self.worker = (
            worker_script
            or Path(__file__).resolve().parents[4] / "scripts/skills_v1_office_operations.py"
        ).resolve(strict=True)
        self.workspace_root = Path(workspace_root).resolve()
        if (
            not self.python.is_file()
            or not self.worker.is_file()
            or not self.resource_cache.is_dir()
        ):
            raise OfficeDocumentError("office_runtime_unavailable")
        if not 0.1 <= timeout_seconds <= 120:
            raise ValueError("Office timeout must be between 0.1 and 120 seconds")
        self.timeout = timeout_seconds
        self.workspace_root.mkdir(parents=True, exist_ok=True)

    def _run(
        self, task: dict | None, cancellation: ExecutionCancellation, run_id: str | None = None
    ) -> dict:
        if cancellation.is_cancelled:
            raise OfficeDocumentError("office_execution_cancelled")
        workspace = Path(tempfile.mkdtemp(prefix="office-", dir=self.workspace_root)).resolve(
            strict=True
        )
        if workspace.parent != self.workspace_root or workspace.is_symlink():
            raise OfficeDocumentError("office_workspace_scope_mismatch")
        (workspace / ".office-workspace").write_text("office-fixed-operations.v1", encoding="ascii")
        process, job, unregister = None, None, lambda: None
        cleanup_lock = Lock()

        def stop():
            with cleanup_lock:
                if process is not None:
                    if job is not None:
                        job.terminate()
                        process.wait(timeout=10)
                    else:
                        _kill_process_tree(process)

        try:
            command = [str(self.python), "-I", "-B", "-X", "utf8", str(self.worker)]
            if task is None:
                command.append("--health")
            payload = b"" if task is None else json.dumps(task, ensure_ascii=False).encode()
            if len(payload) > MAX_WIRE:
                raise OfficeDocumentError("office_input_budget_exceeded")
            process = subprocess.Popen(
                command,
                cwd=workspace,
                env=_minimal_environment(workspace, self.resource_cache, self.python),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=os.name != "nt",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if os.name == "nt":
                # The worker is blocked on stdin until the job and recovery record exist.
                job = _WindowsJob(process)
            if run_id is not None:
                (workspace / ".office-process.json").write_text(
                    json.dumps(
                        {
                            "run_id": run_id,
                            "pid": process.pid,
                            "created": _process_identity(process.pid),
                            "job": job.name if job is not None else None,
                            "worker_sha256": sha256(self.worker.read_bytes()).hexdigest(),
                        }
                    ),
                    encoding="utf-8",
                )
            unregister = cancellation.register_cancel_callback(stop)
            try:
                stdout, _stderr = process.communicate(payload, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                cancellation.cancel("TOOL_TIMEOUT")
                stop()
                raise OfficeDocumentError("office_execution_timed_out") from None
            if cancellation.is_cancelled:
                code = (
                    "office_execution_timed_out"
                    if cancellation.reason_code == "TOOL_TIMEOUT"
                    else "office_execution_cancelled"
                )
                raise OfficeDocumentError(code)
            if len(stdout) > MAX_WIRE:
                raise OfficeDocumentError("office_output_budget_exceeded")
            result = json.loads(stdout)
            if process.returncode or "error" in result:
                code = result.get("error", "office_fixed_worker_failed")
                if code == "office_operation_timed_out":
                    cancellation.cancel("TOOL_TIMEOUT")
                raise OfficeDocumentError(
                    code
                    if re.fullmatch(r"office_[a-z_]+", str(code))
                    else "office_fixed_worker_failed"
                )
            return result
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise OfficeDocumentError("office_worker_protocol_failed") from error
        finally:
            unregister()
            stop()
            if job is not None:
                job.close()
            # Created exclusively here; verify the final absolute target before removal.
            if workspace.resolve() == workspace and workspace.parent == self.workspace_root:
                _remove_workspace(workspace, self.workspace_root)

    async def _call(
        self, task: dict, cancellation: ExecutionCancellation, run_id: str | None = None
    ) -> dict:
        pending = asyncio.create_task(asyncio.to_thread(self._run, task, cancellation, run_id))
        try:
            return await asyncio.shield(pending)
        except asyncio.CancelledError:
            cancellation.cancel("EXECUTION_CANCELLED")
            try:
                await asyncio.shield(pending)
            except Exception:
                pass
            raise

    def _health_manifest(self) -> dict:
        """Fresh resource hashes; no downloads, credentials, or absolute paths escape."""
        value = self._run(None, ExecutionCancellation()).get("health")
        if not isinstance(value, dict) or value.get("sdk_version") != "0.2.1rc2":
            raise OfficeDocumentError("office_health_invalid")
        return value

    def health(self) -> dict[str, str]:
        return dict(self._health_manifest()["resource_hashes"])

    def resource_hashes(self) -> dict[str, str]:
        return self.health()

    def official_skill_files(self) -> tuple[tuple[str, bytes], ...]:
        health = self._health_manifest()
        result = []
        for item in health["skill_files"]:
            name, data = item["path"], base64.b64decode(item["data"], validate=True)
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
                raise OfficeDocumentError("office_skill_resource_invalid")
            if health["resource_hashes"].get(name) != sha256(data).hexdigest():
                raise OfficeDocumentError("office_skill_resource_hash_mismatch")
            result.append((name, data))
        return tuple(result)

    async def cleanup_interrupted(self, run) -> None:
        """Stop only a matching recorded task; never kill by interpreter name."""
        await asyncio.to_thread(self._cleanup_interrupted, run.run_id)

    def _cleanup_interrupted(self, run_id: str) -> None:
        import time

        for workspace in self.workspace_root.glob("office-*"):
            if workspace.is_symlink() or workspace.resolve().parent != self.workspace_root:
                raise OfficeDocumentError("office_recovery_workspace_invalid")
            marker = workspace / ".office-process.json"
            if not marker.is_file():
                continue
            if marker.is_symlink() or marker.stat().st_size > 8192:
                raise OfficeDocumentError("office_recovery_identity_invalid")
            record = json.loads(marker.read_text(encoding="utf-8"))
            if record.get("run_id") != run_id:
                continue
            pid, created = record.get("pid"), record.get("created")
            if type(pid) is not int or pid <= 0 or not isinstance(created, str):
                raise OfficeDocumentError("office_recovery_identity_invalid")
            current = _process_identity(pid)
            if current is not None and current == created:
                if os.name == "nt":
                    _terminate_recorded_job(record["job"])
                elif os.getpgid(pid) == pid:
                    os.killpg(pid, signal.SIGKILL)
                else:
                    raise OfficeDocumentError("office_recovery_group_mismatch")
                deadline = time.monotonic() + 10
                while _process_identity(pid) == created:
                    if time.monotonic() >= deadline:
                        raise OfficeDocumentError("office_recovery_termination_unconfirmed")
                    time.sleep(0.05)
            # A missing/reused PID is not a worker to kill; its old workspace can be removed.
            if workspace.resolve().parent != self.workspace_root:
                raise OfficeDocumentError("office_recovery_workspace_invalid")
            _remove_workspace(workspace, self.workspace_root)

    @staticmethod
    def _result(payload: dict, *, source: bytes | None = None) -> OfficeOperationResult:
        if (
            set(payload) != {"files"}
            or not isinstance(payload["files"], list)
            or not 1 <= len(payload["files"]) <= 5
        ):
            raise OfficeDocumentError("office_result_invalid")
        files, total = [], 0
        for item in payload["files"]:
            name, kind = item["name"], item["format"]
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) or PurePosixPath(name).name != name:
                raise OfficeDocumentError("office_result_name_invalid")
            data = base64.b64decode(item["data"], validate=True)
            total += len(data)
            expected_media = {
                **OFFICE_MEDIA_TYPES,
                "pdf": "application/pdf",
                "png": "image/png",
            }.get(kind)
            if (
                not data
                or total > MAX_BYTES
                or item["byte_size"] != len(data)
                or item["sha256"] != sha256(data).hexdigest()
                or item["media_type"] != expected_media
                or item["backend"] not in {"python", "native", "wasm"}
            ):
                raise OfficeDocumentError("office_result_hash_or_budget_mismatch")
            files.append(
                OfficeOperationFile(
                    name,
                    kind,
                    expected_media,
                    data,
                    item["sha256"],
                    item["backend"],
                    tuple(item["missing_fonts"]),
                    item.get("page"),
                    item.get("width"),
                    item.get("height"),
                )
            )
        return OfficeOperationResult(
            tuple(files), sha256(source).hexdigest() if source is not None else None
        )

    async def generate(
        self,
        output_format: OfficeFormat,
        blocks: tuple[OfficeCandidateBlockV1, ...],
        *,
        cancellation: ExecutionCancellation,
        run_id: str | None = None,
    ) -> OfficeOperationResult:
        result = self._result(
            await self._call(
                {
                    "operation": "generate",
                    "format": output_format,
                    "blocks": [block.model_dump(include={"kind", "text"}) for block in blocks],
                },
                cancellation,
                run_id,
            )
        )
        if len(result.files) != 1 or result.files[0].format != output_format:
            raise OfficeDocumentError("office_result_format_mismatch")
        return result

    async def _operate(
        self,
        operation: str,
        data: bytes,
        input_format: OfficeFormat,
        cancellation: ExecutionCancellation,
        run_id: str | None = None,
    ) -> OfficeOperationResult:
        _validate_operation_input(data, input_format)
        result = self._result(
            await self._call(
                {
                    "operation": operation,
                    "format": input_format,
                    "data": base64.b64encode(data).decode(),
                    "timeout_ms": max(100, int(self.timeout * 1000) - 1000),
                },
                cancellation,
                run_id,
            ),
            source=data,
        )
        expected = {"convert": "pdf", "recalculate": "xlsx", "render_images": "png"}[operation]
        if any(item.format != expected for item in result.files):
            raise OfficeDocumentError("office_result_format_mismatch")
        return result

    async def convert(
        self,
        data: bytes,
        input_format: OfficeFormat,
        *,
        cancellation: ExecutionCancellation,
        run_id: str | None = None,
    ) -> OfficeOperationResult:
        return await self._operate("convert", data, input_format, cancellation, run_id)

    async def recalculate(
        self,
        data: bytes,
        *,
        cancellation: ExecutionCancellation,
        run_id: str | None = None,
    ) -> OfficeOperationResult:
        return await self._operate("recalculate", data, "xlsx", cancellation, run_id)

    async def render_images(
        self,
        data: bytes,
        input_format: OfficeFormat,
        *,
        cancellation: ExecutionCancellation,
        run_id: str | None = None,
    ) -> OfficeOperationResult:
        return await self._operate("render_images", data, input_format, cancellation, run_id)


class OfficeDocumentExecutor:
    def __init__(
        self,
        *,
        operations: OfficeDocumentOperations,
        artifacts: OfficeArtifactStore,
        require_access: Callable[[], None],
        on_verifying: Callable[[], None] | None = None,
    ):
        self.operations, self.artifacts = operations, artifacts
        self.require_access, self.on_verifying = require_access, on_verifying or (lambda: None)

    async def execute(
        self,
        invocation: OfficeSkillInvocationV1,
        *,
        binding: OfficeExecutionBindingV1,
        cancellation: ExecutionCancellation,
    ) -> OfficeCandidatePayloadV1:
        self.require_access()
        if cancellation.is_cancelled:
            raise OfficeDocumentError("office_execution_cancelled")
        if invocation.content_hash != binding.invocation_hash:
            raise OfficeDocumentError("office_invocation_changed")
        blocks = build_office_blocks(invocation)
        result = await self.operations.generate(
            invocation.output_format, blocks, cancellation=cancellation, run_id=binding.run_id
        )
        if invocation.output_format == "xlsx":
            result = await self.operations.recalculate(
                result.files[0].data, cancellation=cancellation, run_id=binding.run_id
            )
        self.require_access()
        if cancellation.is_cancelled:
            raise OfficeDocumentError("office_execution_cancelled")
        artifact = self.artifacts.stage(
            result.files[0].data,
            invocation.output_format,
            workspace_id=binding.workspace_id,
            actor_id=binding.actor_id,
            run_id=binding.run_id,
        )
        candidate = OfficeCandidatePayloadV1(
            invocation_hash=invocation.content_hash,
            pin=invocation.pin,
            publication_revision=invocation.publication_revision,
            artifacts=(artifact,),
            blocks=blocks,
            source_refs=tuple(
                OfficeCandidateSourceRefV1(
                    **source.model_dump(
                        include={
                            "source_id",
                            "source_kind",
                            "source_version",
                            "content_sha256",
                            "text_sha256",
                        }
                    )
                )
                for source in invocation.sources
            ),
        )
        self.require_access()
        self.on_verifying()
        return candidate
