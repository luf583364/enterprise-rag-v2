"""Immutable filesystem boundary for governed analytics source bindings.

Source bindings are control-plane artifacts: callers must name their exact
versioned reference.  This registry deliberately has no active pointer,
latest-version fallback, profile discovery, or database access.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from hashlib import sha256
from pathlib import Path

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.source_binding import (
    SOURCE_BINDING_V2_SCHEMA_VERSION,
    SourceBindingV2,
)

_MAX_ARTIFACT_BYTES = 1_048_576


class AnalyticsSourceBindingRegistryError(ValueError):
    """Payload-free stable failure raised by the source-binding registry."""

    _SAFE_CODES = frozenset(
        {
            "ANALYTICS_SOURCE_BINDING_CONFLICT",
            "ANALYTICS_SOURCE_BINDING_INVALID",
            "ANALYTICS_SOURCE_BINDING_NOT_FOUND",
            "ANALYTICS_SOURCE_BINDING_TYPE_MISMATCH",
            "ANALYTICS_SOURCE_BINDING_UNAVAILABLE",
        }
    )

    def __init__(self, code: str) -> None:
        self.code = code if code in self._SAFE_CODES else "ANALYTICS_SOURCE_BINDING_INVALID"
        super().__init__(self.code)


class FileSystemAnalyticsSourceBindingRegistry:
    """Publish once and resolve one self-verifying exact source binding."""

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).absolute()
        _reject_link_or_reparse(self._root)

    def serialize(self, binding: SourceBindingV2) -> bytes:
        resolved = _revalidate_binding(binding)
        encoded = json.dumps(
            resolved.model_dump(mode="json", round_trip=True),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        if len(encoded) > _MAX_ARTIFACT_BYTES:
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID")
        return encoded

    def publish(self, binding: SourceBindingV2) -> VersionedArtifactRefV1:
        resolved = _revalidate_binding(binding)
        ref = resolved.to_ref()
        _publish_if_absent(self.artifact_path(ref), self.serialize(resolved))
        loaded = self.load(
            ref,
            expected_binding_version=resolved.binding_version,
            expected_profile_ref=resolved.profile_ref,
        )
        if loaded != resolved:
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_CONFLICT")
        return ref

    def load(
        self,
        ref: VersionedArtifactRefV1,
        *,
        expected_binding_version: str,
        expected_profile_ref: VersionedArtifactRefV1,
    ) -> SourceBindingV2:
        if ref.artifact_schema_version != SOURCE_BINDING_V2_SCHEMA_VERSION:
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_TYPE_MISMATCH")
        payload = _read_payload(self.artifact_path(ref))
        try:
            binding = SourceBindingV2.model_validate(payload)
            expected_profile = VersionedArtifactRefV1.model_validate(
                expected_profile_ref.model_dump(mode="json", round_trip=True)
            )
        except Exception as exc:
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID") from exc
        if binding.to_ref() != ref:
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID")
        if (
            binding.binding_version != expected_binding_version
            or binding.profile_ref != expected_profile
            or binding.status != "enabled"
        ):
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_TYPE_MISMATCH")
        return binding

    def artifact_path(self, ref: VersionedArtifactRefV1) -> Path:
        identity = sha256(ref.artifact_id.encode("utf-8")).hexdigest()
        path = self._root / identity / f"revision-{ref.revision}.json"
        try:
            within_root = os.path.commonpath((str(self._root), str(path))) == str(self._root)
        except ValueError:
            within_root = False
        if not within_root:
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID")
        _reject_link_or_reparse(path.parent)
        _reject_link_or_reparse(path)
        return path


def _revalidate_binding(binding: SourceBindingV2) -> SourceBindingV2:
    try:
        resolved = SourceBindingV2.model_validate(binding.model_dump(mode="json", round_trip=True))
    except Exception as exc:
        raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID") from exc
    if resolved.schema_version != SOURCE_BINDING_V2_SCHEMA_VERSION or resolved.status != "enabled":
        raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_TYPE_MISMATCH")
    return resolved


def _read_payload(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(_read_bounded(path).decode("utf-8"))
    except AnalyticsSourceBindingRegistryError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_UNAVAILABLE") from exc
    if not isinstance(payload, dict):
        raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID")
    return payload


def _publish_if_absent(path: Path, encoded: bytes) -> None:
    temporary: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _reject_link_or_reparse(path.parent)
        _reject_link_or_reparse(path)
        if path.exists():
            if _read_bounded(path) == encoded:
                return
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_CONFLICT")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".analytics-source-binding-", suffix=".tmp", dir=path.parent
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if _read_bounded(path) != encoded:
                raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_CONFLICT")
        except OSError as exc:
            try:
                published = _read_bounded(path) == encoded
            except AnalyticsSourceBindingRegistryError:
                published = False
            if not published:
                raise AnalyticsSourceBindingRegistryError(
                    "ANALYTICS_SOURCE_BINDING_UNAVAILABLE"
                ) from exc
    except AnalyticsSourceBindingRegistryError:
        raise
    except OSError as exc:
        raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_UNAVAILABLE") from exc
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def _read_bounded(path: Path) -> bytes:
    _reject_link_or_reparse(path)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError as exc:
        raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_NOT_FOUND") from exc
    except OSError as exc:
        raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_UNAVAILABLE") from exc
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            encoded = stream.read(_MAX_ARTIFACT_BYTES + 1)
        if len(encoded) > _MAX_ARTIFACT_BYTES:
            raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID")
        return encoded
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _reject_link_or_reparse(path: Path) -> None:
    current = path
    while True:
        try:
            metadata = os.lstat(current)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise AnalyticsSourceBindingRegistryError(
                "ANALYTICS_SOURCE_BINDING_UNAVAILABLE"
            ) from exc
        else:
            attributes = getattr(metadata, "st_file_attributes", 0)
            reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            if stat.S_ISLNK(metadata.st_mode) or bool(attributes & reparse):
                raise AnalyticsSourceBindingRegistryError("ANALYTICS_SOURCE_BINDING_INVALID")
        if current.parent == current:
            return
        current = current.parent


__all__ = [
    "AnalyticsSourceBindingRegistryError",
    "FileSystemAnalyticsSourceBindingRegistry",
]
