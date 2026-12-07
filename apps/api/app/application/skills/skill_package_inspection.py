"""Explicit, bounded package inspection. Never imports or executes package code."""

from __future__ import annotations

import os
import re
import stat
from hashlib import sha256
from pathlib import Path

import yaml

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.skill_runtime.ingress import (
    MAX_PACKAGE_BYTES,
    MAX_PACKAGE_FILES,
    MAX_SKILL_MD_BYTES,
    SKILL_PACKAGE_SCHEMA,
    InspectedSkillPackage,
    SkillIngressError,
    SkillPackageFileV1,
    SkillPackageInspectionV1,
    skill_package_hash,
)


class _UniqueSafeLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise SkillIngressError("SKILL_PACKAGE_INVALID")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def inspect_skill_package(
    directory: Path,
    *,
    enabled: bool,
    source_repository: str | None = None,
    source_commit: str | None = None,
) -> InspectedSkillPackage:
    if not enabled:
        raise SkillIngressError("SKILL_PACKAGE_INGRESS_DISABLED")
    root = directory.absolute()
    try:
        _require_safe_path(root)
        sealed = _read_files(root)
        content = dict(sealed).get("SKILL.md")
        if content is None or len(content) > MAX_SKILL_MD_BYTES:
            raise SkillIngressError("SKILL_PACKAGE_INVALID")
        header = _frontmatter(content)
        name = header.get("name")
        description = header.get("description")
        if (
            not isinstance(name, str)
            or len(name) > 64
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
            or name != root.name
            or not isinstance(description, str)
            or not description.strip()
            or len(description) > 1024
        ):
            raise SkillIngressError("SKILL_PACKAGE_INVALID")
        for field in ("license", "compatibility", "allowed-tools"):
            if field in header and not isinstance(header[field], str):
                raise SkillIngressError("SKILL_PACKAGE_INVALID")
        metadata = header.get("metadata", {})
        if not isinstance(metadata, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in metadata.items()
        ):
            raise SkillIngressError("SKILL_PACKAGE_INVALID")
        files = tuple(
            SkillPackageFileV1(path=path, size=len(data), sha256=sha256(data).hexdigest())
            for path, data in sealed
        )
        scripts = any(path.casefold().startswith("scripts/") for path, _ in sealed)
        inspection = SkillPackageInspectionV1(
            package_ref=VersionedArtifactRefV1(
                artifact_id=f"skill-package:{name}",
                artifact_schema_version=SKILL_PACKAGE_SCHEMA,
                revision=1,
                artifact_hash=skill_package_hash(files),
            ),
            source_repository=source_repository,
            source_commit=source_commit,
            name=name,
            description=description,
            license=header.get("license"),
            compatibility=header.get("compatibility"),
            metadata=metadata,
            files=files,
            runtime_status="needs_adapter" if scripts else "needs_review",
            reason_codes=("SKILL_SCRIPTS_NOT_EXECUTABLE",) if scripts else (),
        )
        return InspectedSkillPackage(inspection, sealed)
    except SkillIngressError:
        raise
    except (OSError, ValueError, yaml.YAMLError, UnicodeError, RecursionError) as exc:
        raise SkillIngressError("SKILL_PACKAGE_INVALID") from exc


def _frontmatter(content: bytes) -> dict:
    lines = content.decode("utf-8", errors="strict").splitlines()
    if not lines or lines[0] != "---":
        raise SkillIngressError("SKILL_PACKAGE_INVALID")
    end = next((i for i in range(1, len(lines)) if lines[i] == "---"), None)
    if end is None:
        raise SkillIngressError("SKILL_PACKAGE_INVALID")
    text = "\n".join(lines[1:end])
    if any(isinstance(event, yaml.events.AliasEvent) for event in yaml.parse(text)):
        raise SkillIngressError("SKILL_PACKAGE_INVALID")
    header = yaml.load(text, Loader=_UniqueSafeLoader)
    if not isinstance(header, dict):
        raise SkillIngressError("SKILL_PACKAGE_INVALID")
    return header


def _require_safe_path(path: Path) -> None:
    for part in (path, *path.parents):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise SkillIngressError("SKILL_PACKAGE_INVALID")


def _read_files(root: Path) -> tuple[tuple[str, bytes], ...]:
    sealed = []
    total_bytes = 0
    seen = set()
    for parent, directories, filenames in os.walk(root, followlinks=False):
        for name in (*directories, *filenames):
            path = Path(parent) / name
            _require_safe_path(path)
            relative = path.relative_to(root).as_posix()
            if (
                "\\" in relative
                or ":" in relative
                or any(part in {"", ".", ".."} for part in relative.split("/"))
                or relative.casefold() in seen
            ):
                raise SkillIngressError("SKILL_PACKAGE_INVALID")
            seen.add(relative.casefold())
            if len(seen) > MAX_PACKAGE_FILES * 4:
                raise SkillIngressError("SKILL_PACKAGE_LIMIT_EXCEEDED")
            if name in directories:
                continue
            before = path.stat()
            if not stat.S_ISREG(before.st_mode):
                raise SkillIngressError("SKILL_PACKAGE_INVALID")
            if len(sealed) >= MAX_PACKAGE_FILES or total_bytes + before.st_size > MAX_PACKAGE_BYTES:
                raise SkillIngressError("SKILL_PACKAGE_LIMIT_EXCEEDED")
            with path.open("rb") as reader:
                data = reader.read(MAX_PACKAGE_BYTES - total_bytes + 1)
                opened = os.fstat(reader.fileno())
            _require_safe_path(path)
            after = path.stat()
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (
                opened.st_ino,
                opened.st_size,
                opened.st_mtime_ns,
            ) or (opened.st_ino, opened.st_size, opened.st_mtime_ns) != (
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
            ):
                raise SkillIngressError("SKILL_PACKAGE_HASH_MISMATCH")
            total_bytes += len(data)
            if total_bytes > MAX_PACKAGE_BYTES or len(data) != before.st_size:
                raise SkillIngressError("SKILL_PACKAGE_LIMIT_EXCEEDED")
            sealed.append((relative, data))
    return tuple(sorted(sealed))
