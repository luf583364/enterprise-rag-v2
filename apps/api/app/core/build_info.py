"""Opt-in, local startup evidence for the API worker."""

from __future__ import annotations

import hashlib
import json
import marshal
import os
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile
from types import FunctionType

from app import __version__, installed_version


def configured_identity_path() -> Path | None:
    value = os.getenv("V2_RUNTIME_IDENTITY_FILE")
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute() or not path.parent.is_dir():
        raise ValueError(
            "V2_RUNTIME_IDENTITY_FILE needs an absolute path in an existing private directory"
        )
    if path.exists() or path.is_symlink():
        raise FileExistsError("V2_RUNTIME_IDENTITY_FILE must name a fresh file")
    return path


def process_start(pid: int) -> tuple[str, float]:
    """Return an OS creation token and Unix timestamp, without reading process memory."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetProcessTimes.argtypes = (
            wintypes.HANDLE,
            *(ctypes.POINTER(wintypes.FILETIME),) * 4,
        )
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        times = [wintypes.FILETIME() for _ in range(4)]
        try:
            if not kernel.GetProcessTimes(handle, *map(ctypes.byref, times)):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(handle)
        creation = times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
        return f"windows:{creation}", creation / 10_000_000 - 11_644_473_600
    if sys.platform.startswith("linux"):
        ticks = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
        boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        boot_time = next(
            int(line.split()[1])
            for line in Path("/proc/stat").read_text().splitlines()
            if line.startswith("btime ")
        )
        return f"linux:{boot_id}:{ticks}", boot_time + ticks / os.sysconf("SC_CLK_TCK")
    raise OSError("Process creation identity is unavailable on this platform")


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _git_identity(root: Path) -> dict | None:
    def git(*args: str) -> bytes:
        return subprocess.check_output(
            ["git", "-c", "core.safecrlf=false", "-C", str(root), *args],
            stderr=subprocess.DEVNULL,
            timeout=30,
        )

    try:
        head = git("rev-parse", "HEAD").decode().strip()
        branch = git("branch", "--show-current").decode().strip() or None
        diff = git("diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD", "--")
    except (OSError, subprocess.SubprocessError):
        return None
    return {
        "commit": head,
        "branch": branch,
        "dirty_tracked": bool(diff),
        "tracked_dirty_diff_sha256": _digest(diff),
    }


def _loaded_modules() -> dict:
    def code_members(namespace, owner):
        for value in namespace.values():
            if isinstance(value, (classmethod, staticmethod)):
                value = value.__func__
            if isinstance(value, FunctionType) and value.__module__ == owner:
                yield value.__qualname__, _digest(marshal.dumps(value.__code__))
            elif isinstance(value, property):
                for accessor in (value.fget, value.fset, value.fdel):
                    if isinstance(accessor, FunctionType) and accessor.__module__ == owner:
                        yield accessor.__qualname__, _digest(marshal.dumps(accessor.__code__))

    result = {}
    for name, module in sorted(sys.modules.copy().items()):
        if name != "app" and not name.startswith("app."):
            continue
        filename = getattr(module, "__file__", None)
        if not filename:
            continue
        path = Path(filename).resolve()
        functions = list(code_members(vars(module), name))
        for value in list(vars(module).values()):
            if isinstance(value, type) and value.__module__ == name:
                functions.extend(code_members(vars(value), name))
        result[name] = {
            "path": str(path),
            "file_sha256_at_startup": _digest(path.read_bytes()) if path.is_file() else None,
            "loaded_function_code_sha256": _digest(_canonical(sorted(functions)))
            if functions
            else None,
            "loaded_function_count": len(functions),
        }
    return result


def _bound_database(container) -> dict:
    sessions = container.state_sessions
    engine = sessions.kw.get("bind") if sessions is not None else None
    if engine is None or engine.dialect.name != "sqlite":
        return {"process_binding_proven": False, "reason": "no SQLite application-state engine"}
    with engine.connect() as connection:
        path = next(
            file or ":memory:"
            for _, name, file in connection.exec_driver_sql("PRAGMA database_list")
            if name == "main"
        )
        tables = set(
            connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).scalars()
        )
        return {
            "process_binding_proven": True,
            "path": path,
            "journal_mode": connection.exec_driver_sql("PRAGMA journal_mode").scalar_one(),
            "migration_revisions": (
                sorted(
                    connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalars()
                )
                if "alembic_version" in tables
                else None
            ),
            "model_access_releases": (
                [
                    dict(row)
                    for row in connection.exec_driver_sql(
                        "SELECT activation_revision, json_extract(state_payload, '$.active_release_id') "
                        "AS release_id FROM model_access_workspaces ORDER BY workspace_id, data_profile_id"
                    ).mappings()
                ]
                if "model_access_workspaces" in tables
                else None
            ),
            "network_policy_revisions": (
                [
                    dict(row)
                    for row in connection.exec_driver_sql(
                        "SELECT data_profile_version, revision FROM network_policy_state "
                        "ORDER BY workspace_id, data_profile_version"
                    ).mappings()
                ]
                if "network_policy_state" in tables
                else None
            ),
        }


def write_runtime_identity(path: Path, *, settings, config, container) -> str:
    from app.application.observability.runtime_snapshot_provider import _safe_configuration
    from app.domain.query_routing.scope_registry_provider import source_binding_version

    root = Path(__file__).resolve().parents[4]
    pid = os.getpid()
    creation_token, started_at = process_start(pid)
    modules = _loaded_modules()
    git = _git_identity(root) if (root / ".git").exists() else None
    versions = {}
    for package in ("fastapi", "uvicorn", "pydantic", "pydantic-settings", "sqlalchemy", "alembic"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = None
    build_id = "sha256:" + _digest(
        _canonical(
            {
                "version": __version__,
                "installed_packages": versions,
                "git_commit": git["commit"] if git else None,
                "modules": {
                    name: (item["file_sha256_at_startup"], item["loaded_function_code_sha256"])
                    for name, item in modules.items()
                },
            }
        )
    )
    flags = {
        f"FF_V2_{name.upper()}": value
        for name, value in settings.flags.model_dump().items()
        if isinstance(value, bool)
        or (
            name == "resource_authorization_runtime_mode"
            and value in {"legacy", "shadow", "enforce"}
        )
    }
    command = (
        [sys.executable, *sys.orig_argv[1:]]
        if sys.orig_argv[1:] in (["-m", "app.main"], ["-m", "app.main", "--no-reload"])
        else None
    )
    identity = {
        "schema_version": "api-startup-identity.v1",
        "build_id": build_id,
        "captured_at": datetime.now(UTC).isoformat(),
        "process": {
            "pid": pid,
            "parent_pid": os.getppid(),
            "creation_token": creation_token,
            "started_at": datetime.fromtimestamp(started_at, UTC).isoformat(),
            "command": command,
            "cwd": str(Path.cwd()),
            "python": sys.version,
        },
        "api_port": settings.api_port,
        "api_version": __version__,
        "installed_distribution_version": installed_version,
        "installed_package_versions": versions,
        "git": git,
        "startup_loaded_app_modules": modules,
        "startup_feature_flags": flags,
        "yaml_files_loaded_sha256": config._source_file_hashes,
        "effective_configuration_projection_sha256": _digest(
            _canonical(_safe_configuration(config))
        ),
        "database": _bound_database(container),
        "runtime_release_id": container.release_id,
        "base_registry_source_binding_version": source_binding_version(
            container.agent_run_registry
        ),
        "limitations": [
            "File hashes are read at startup after import. Function hashes cover loaded code objects, "
            "not complete module execution or later lazy imports.",
            "Flags and database revisions are observed at startup. Request-time settings and "
            "actor-specific source bindings can differ.",
            "Git diff covers tracked files. Loaded untracked app files are included in the module list.",
            "Command arguments are omitted for unknown launch forms.",
        ],
    }
    # Publish atomically without replacing another worker's evidence.
    with NamedTemporaryFile(
        dir=path.parent,
        encoding="utf-8",
        mode="w",
        delete=False,
    ) as file:
        temp = Path(file.name)
        try:
            json.dump(identity, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.close()
            os.link(temp, path)
        finally:
            temp.unlink()
    return build_id
