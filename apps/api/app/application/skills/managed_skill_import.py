"""Bounded public GitHub/ZIP imports; source bytes are inspected, never executed."""

from __future__ import annotations

import base64
import io
import re
import stat
import tempfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import anyio
import yaml

from app.application.skills.skill_package_inspection import _frontmatter, inspect_skill_package
from app.domain.skill_runtime.ingress import (
    MAX_PACKAGE_BYTES,
    MAX_PACKAGE_FILES,
    MAX_SKILL_MD_BYTES,
    InspectedSkillPackage,
    SkillIngressError,
)
from app.domain.skill_runtime.managed import ManagedSkillError
from app.domain.network_policy.targets import DestinationDenied, DestinationPolicy
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed

_GITHUB_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_GITHUB_DESTINATION = DestinationPolicy(
    destination_id="managed-skill-public-github",
    destination_revision=1,
    display_name="Public GitHub skill import",
    network_mode="connected",
    base_url="https://api.github.com/repos",
)
# GitHub returns base64 JSON; keep it within the existing governed HTTP 5 MiB response limit.
MAX_GITHUB_FILE_BYTES = 3 * 1024 * 1024


def inspect_zip_skill(content: bytes) -> InspectedSkillPackage:
    if not content or len(content) > MAX_PACKAGE_BYTES:
        raise ManagedSkillError("skill_package_limit_exceeded", status_code=413)
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_PACKAGE_FILES * 4:
                raise ManagedSkillError("skill_package_limit_exceeded", status_code=413)
            files: dict[str, bytes] = {}
            seen: set[str] = set()
            total = 0
            for entry in entries:
                # ZipInfo normalizes Windows separators and truncates NULs on construction.
                _safe_path(
                    entry.orig_filename.rstrip("/") if entry.is_dir() else entry.orig_filename
                )
                name = entry.filename.rstrip("/") if entry.is_dir() else entry.filename
                _safe_path(name)
                if name.casefold() in seen:
                    raise ManagedSkillError("skill_package_duplicate_path")
                seen.add(name.casefold())
                mode = entry.external_attr >> 16
                if stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}):
                    raise ManagedSkillError("skill_package_link_forbidden")
                if entry.flag_bits & 1:
                    raise ManagedSkillError("skill_package_encrypted")
                if entry.is_dir():
                    continue
                total += entry.file_size
                if len(files) >= MAX_PACKAGE_FILES or total > MAX_PACKAGE_BYTES:
                    raise ManagedSkillError("skill_package_limit_exceeded", status_code=413)
                with archive.open(entry) as stream:
                    data = stream.read(entry.file_size + 1)
                if len(data) != entry.file_size:
                    raise ManagedSkillError("skill_package_size_mismatch")
                files[name] = data
            if "SKILL.md" not in files:
                roots = {path.split("/", 1)[0] for path in files}
                if len(roots) != 1:
                    raise ManagedSkillError("skill_package_root_ambiguous")
                root = next(iter(roots)) + "/"
                files = {
                    path[len(root) :]: data for path, data in files.items() if path.startswith(root)
                }
            return inspect_skill_files(files)
    except ManagedSkillError:
        raise
    except (zipfile.BadZipFile, RuntimeError, OSError, ValueError, NotImplementedError) as exc:
        raise ManagedSkillError("skill_package_invalid") from exc


def inspect_skill_files(
    files: dict[str, bytes], *, repository: str | None = None, commit: str | None = None
) -> InspectedSkillPackage:
    """Adapt in-memory sources to the existing single source of inspection rules."""
    skill = files.get("SKILL.md")
    if skill is None or len(skill) > MAX_SKILL_MD_BYTES:
        raise ManagedSkillError("skill_manifest_missing_or_oversized")
    if len(files) > MAX_PACKAGE_FILES or sum(map(len, files.values())) > MAX_PACKAGE_BYTES:
        raise ManagedSkillError("skill_package_limit_exceeded", status_code=413)
    try:
        name = _frontmatter(skill).get("name")
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
            or len(name) > 64
        ):
            raise ManagedSkillError("skill_package_invalid")
        with tempfile.TemporaryDirectory(prefix="managed-skill-inspect-") as temporary:
            root = Path(temporary) / name
            root.mkdir()
            seen = set()
            for path, data in files.items():
                _safe_path(path)
                if path.casefold() in seen:
                    raise ManagedSkillError("skill_package_duplicate_path")
                seen.add(path.casefold())
                target = root.joinpath(*PurePosixPath(path).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            return inspect_skill_package(
                root, enabled=True, source_repository=repository, source_commit=commit
            )
    except SkillIngressError as exc:
        raise ManagedSkillError(exc.code.lower()) from exc
    except (OSError, ValueError, UnicodeError, yaml.YAMLError, RecursionError) as exc:
        if isinstance(exc, ManagedSkillError):
            raise
        raise ManagedSkillError("skill_package_invalid") from exc


def package_adapter_reasons(package: InspectedSkillPackage) -> tuple[str, ...]:
    paths = {path.casefold() for path, _ in package.files}
    if paths & {
        "dsh.json",
        "dsh-plugin.json",
        "plugin.json",
        "bundle.json",
        "harness.config.json",
        "dsh.config.json",
    }:
        return ("skill_plugin_bundle_not_executable",)
    if any(
        path.startswith("scripts/")
        or PurePosixPath(path).suffix
        in {
            ".exe",
            ".dll",
            ".so",
            ".dylib",
            ".bat",
            ".cmd",
            ".ps1",
            ".sh",
            ".py",
            ".js",
            ".ts",
            ".mjs",
            ".cjs",
        }
        for path in paths
    ):
        return ("skill_executable_resources_need_adapter",)
    return ()


def package_instruction_reasons(package: InspectedSkillPackage) -> tuple[str, ...]:
    """The text profile loads sealed instructions; it neither installs nor grants tools."""
    reasons = package_adapter_reasons(package)
    if reasons:
        return reasons
    if sum(len(content) for _, content in package.files) > MAX_SKILL_MD_BYTES:
        return ("skill_instruction_content_too_large",)
    for path, content in package.files:
        if path != "SKILL.md" and not (
            path.startswith("references/") and PurePosixPath(path).suffix.lower() in {".md", ".txt"}
        ):
            return ("skill_instruction_resources_unsupported",)
        try:
            if "\x00" in content.decode("utf-8", errors="strict"):
                return ("skill_instruction_encoding_invalid",)
        except UnicodeError:
            return ("skill_instruction_encoding_invalid",)
    header = _frontmatter(dict(package.files)["SKILL.md"])
    if any(
        header.get(name)
        for name in ("allowed-tools", "compatibility", "dependencies", "requires", "tools", "mcp")
    ):
        return ("skill_instruction_dependencies_unsupported",)
    if any(
        name in header and type(header[name]) is not bool
        for name in ("disable-model-invocation", "user-invocable")
    ):
        return ("skill_instruction_invocation_invalid",)
    return ()


def instruction_invocation_policy(package: InspectedSkillPackage) -> tuple[bool, bool]:
    """Return (user-invocable, model-invocable) from the sealed package declaration."""
    header = _frontmatter(dict(package.files)["SKILL.md"])
    return header.get("user-invocable", True) is True, header.get(
        "disable-model-invocation", False
    ) is False


async def import_github_skill(
    repository: str,
    ref: str,
    directory: str,
    *,
    authorize: Callable[[], None],
    client: GovernedHttpClient | None = None,
) -> InspectedSkillPackage:
    """Fetch only the selected tree pinned to the resolved public commit."""
    if not _GITHUB_REPOSITORY.fullmatch(repository) or any(
        part in {".", ".."} for part in repository.split("/")
    ):
        raise ManagedSkillError("skill_github_repository_invalid")
    if not ref or len(ref) > 200 or any(ord(c) < 32 for c in ref):
        raise ManagedSkillError("skill_github_ref_invalid")
    _safe_path(directory)
    if len(PurePosixPath(directory).parts) > 16:
        raise ManagedSkillError("skill_github_directory_invalid")
    client = client or GovernedHttpClient()
    deadline = time.monotonic() + 120

    async def fetch(url: str, *, byte_limit: int = 4 * 1024 * 1024):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ManagedSkillError("skill_github_import_timeout", status_code=504)
        return await _github_json(
            client, url, authorize=authorize, timeout=min(20, remaining), byte_limit=byte_limit
        )

    base = f"https://api.github.com/repos/{repository}"
    commit_result = await fetch(f"{base}/commits/{quote(ref, safe='')}")
    commit = commit_result.get("sha")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise ManagedSkillError("skill_github_commit_invalid")
    tree_sha = commit
    for part in PurePosixPath(directory).parts:
        tree = await fetch(f"{base}/git/trees/{tree_sha}")
        entries = _tree(tree)
        match = next(
            (
                entry
                for entry in entries
                if entry.get("path") == part and entry.get("type") == "tree"
            ),
            None,
        )
        if (
            match is None
            or not isinstance(match.get("sha"), str)
            or not _COMMIT.fullmatch(match["sha"])
        ):
            raise ManagedSkillError("skill_github_directory_not_found", status_code=404)
        tree_sha = match["sha"]
    tree = await fetch(f"{base}/git/trees/{tree_sha}?recursive=1")
    entries = _tree(tree)
    files: dict[str, bytes] = {}
    expected_total = 0
    for entry in entries:
        path = entry.get("path")
        if not isinstance(path, str):
            raise ManagedSkillError("skill_github_tree_invalid")
        _safe_path(path)
        if entry.get("type") == "tree":
            continue
        size, sha = entry.get("size"), entry.get("sha")
        if entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}:
            raise ManagedSkillError("skill_package_link_forbidden")
        if (
            not isinstance(size, int)
            or size < 0
            or not isinstance(sha, str)
            or not _COMMIT.fullmatch(sha)
        ):
            raise ManagedSkillError("skill_github_tree_invalid")
        expected_total += size
        if size > MAX_GITHUB_FILE_BYTES:
            raise ManagedSkillError("skill_github_file_limit_exceeded", status_code=413)
        if len(files) >= MAX_PACKAGE_FILES or expected_total > MAX_PACKAGE_BYTES:
            raise ManagedSkillError("skill_package_limit_exceeded", status_code=413)
        blob = await fetch(f"{base}/git/blobs/{sha}", byte_limit=5 * 1024 * 1024)
        if blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str):
            raise ManagedSkillError("skill_github_blob_invalid")
        try:
            data = base64.b64decode("".join(blob["content"].split()), validate=True)
        except ValueError as exc:
            raise ManagedSkillError("skill_github_blob_invalid") from exc
        if len(data) != size:
            raise ManagedSkillError("skill_package_size_mismatch")
        from hashlib import sha1

        if sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() != sha:
            raise ManagedSkillError("skill_github_blob_hash_mismatch")
        if path.casefold() in {p.casefold() for p in files}:
            raise ManagedSkillError("skill_package_duplicate_path")
        files[path] = data
    return inspect_skill_files(files, repository=f"https://github.com/{repository}", commit=commit)


async def _github_json(
    client: GovernedHttpClient,
    url: str,
    *,
    authorize: Callable[[], None],
    timeout: float,
    byte_limit: int,
) -> dict:
    import json

    try:
        payload = await anyio.to_thread.run_sync(
            lambda: client.request_bytes(
                _GITHUB_DESTINATION,
                url,
                method="GET",
                authorize=authorize,
                timeout=timeout,
                max_bytes=byte_limit,
                headers={
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "enterprise-rag-v2-skill-import",
                },
            )
        )
        value = json.loads(payload)
        if not isinstance(value, dict):
            raise ManagedSkillError("skill_github_response_invalid")
        return value
    except (ProviderRequestFailed, DestinationDenied, ValueError, UnicodeError) as exc:
        if isinstance(exc, ManagedSkillError):
            raise
        raise ManagedSkillError("skill_github_fetch_failed", status_code=502) from exc


def _tree(value: dict) -> list[dict]:
    entries = value.get("tree")
    if (
        value.get("truncated")
        or not isinstance(entries, list)
        or len(entries) > MAX_PACKAGE_FILES * 4
        or any(not isinstance(v, dict) for v in entries)
    ):
        raise ManagedSkillError("skill_package_limit_exceeded", status_code=413)
    return entries


def _safe_path(value: str) -> None:
    path = PurePosixPath(value)
    if (
        not value
        or len(value) > 512
        or path.is_absolute()
        or path.as_posix() != value
        or any(c in value for c in ("\\", ":", "\0"))
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or any(
            part.rstrip(" .") != part
            or part.split(".", 1)[0].upper()
            in {
                "CON",
                "PRN",
                "AUX",
                "NUL",
                *(f"COM{i}" for i in range(1, 10)),
                *(f"LPT{i}" for i in range(1, 10)),
            }
            for part in path.parts
        )
    ):
        raise ManagedSkillError("skill_package_path_invalid")
