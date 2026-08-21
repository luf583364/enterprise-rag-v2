"""Immutable filesystem boundary for governed analytics DataProfile artifacts."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from hashlib import sha256
from pathlib import Path

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_profile import (
    SINGLE_SOURCE_DATA_PROFILE_SCHEMA_VERSION,
    SingleSourceDataProfileV1,
)

_MAX_ARTIFACT_BYTES = 1_048_576


class AnalyticsDataProfileRegistryError(ValueError):
    """Payload-free, stable failure raised by the file registry."""

    _SAFE_CODES = frozenset(
        {
            "ANALYTICS_DATA_PROFILE_CONFLICT",
            "ANALYTICS_DATA_PROFILE_INVALID",
            "ANALYTICS_DATA_PROFILE_NOT_FOUND",
            "ANALYTICS_DATA_PROFILE_TYPE_MISMATCH",
            "ANALYTICS_DATA_PROFILE_UNAVAILABLE",
        }
    )

    def __init__(self, code: str) -> None:
        if code not in self._SAFE_CODES:
            code = "ANALYTICS_DATA_PROFILE_INVALID"
        self.code = code
        super().__init__(code)


class FileSystemAnalyticsDataProfileRegistry:
    """Publish-once and reload one exact ``SingleSourceDataProfileV1``.

    The root is injected explicitly. There is no configuration lookup, active
    pointer, latest-version fallback, database access, or profile-family guess.
    """

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).absolute()
        _reject_link_or_reparse(self._root)

    def serialize(self, profile: SingleSourceDataProfileV1) -> bytes:
        resolved = _revalidate_profile(profile)
        payload = resolved.model_dump(mode="json", round_trip=True)
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        if len(encoded) > _MAX_ARTIFACT_BYTES:
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID")
        return encoded

    def publish(self, profile: SingleSourceDataProfileV1) -> VersionedArtifactRefV1:
        resolved = _revalidate_profile(profile)
        ref = resolved.to_ref()
        path = self.artifact_path(ref)
        _publish_if_absent(path, self.serialize(resolved))
        loaded = self.load(
            ref,
            expected_profile_family=resolved.profile_family,
            expected_source_system=resolved.source_system,
            expected_source_binding_version=resolved.source_binding_version,
        )
        if loaded != resolved:
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_CONFLICT")
        return ref

    def load(
        self,
        ref: VersionedArtifactRefV1,
        *,
        expected_profile_family: str,
        expected_source_system: str,
        expected_source_binding_version: str,
    ) -> SingleSourceDataProfileV1:
        if ref.artifact_schema_version != SINGLE_SOURCE_DATA_PROFILE_SCHEMA_VERSION:
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_TYPE_MISMATCH")
        payload = _read_payload(self.artifact_path(ref))
        try:
            profile = SingleSourceDataProfileV1.model_validate(payload)
        except Exception as exc:
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID") from exc
        if profile.to_ref() != ref:
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID")
        if (
            profile.profile_family != expected_profile_family
            or profile.source_system != expected_source_system
            or profile.source_binding_version != expected_source_binding_version
        ):
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_TYPE_MISMATCH")
        return profile

    def artifact_path(self, ref: VersionedArtifactRefV1) -> Path:
        """Return the deterministic server-side path for one exact identity."""

        identity = sha256(ref.artifact_id.encode("utf-8")).hexdigest()
        path = self._root / identity / f"revision-{ref.revision}.json"
        try:
            within_root = os.path.commonpath((str(self._root), str(path))) == str(self._root)
        except ValueError:
            within_root = False
        if not within_root:
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID")
        _reject_link_or_reparse(path.parent)
        _reject_link_or_reparse(path)
        return path


def _revalidate_profile(profile: SingleSourceDataProfileV1) -> SingleSourceDataProfileV1:
    try:
        resolved = SingleSourceDataProfileV1.model_validate(profile.model_dump())
    except Exception as exc:
        raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID") from exc
    if resolved.schema_version != SINGLE_SOURCE_DATA_PROFILE_SCHEMA_VERSION:
        raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_TYPE_MISMATCH")
    return resolved


def _read_payload(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(_read_bounded(path).decode("utf-8"))
    except AnalyticsDataProfileRegistryError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_UNAVAILABLE") from exc
    if not isinstance(payload, dict):
        raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID")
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
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_CONFLICT")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".analytics-data-profile-",
            suffix=".tmp",
            dir=path.parent,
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
                raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_CONFLICT")
        except OSError as exc:
            try:
                published = _read_bounded(path) == encoded
            except AnalyticsDataProfileRegistryError:
                published = False
            if not published:
                raise AnalyticsDataProfileRegistryError(
                    "ANALYTICS_DATA_PROFILE_UNAVAILABLE"
                ) from exc
    except AnalyticsDataProfileRegistryError:
        raise
    except OSError as exc:
        raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_UNAVAILABLE") from exc
    finally:
        if temporary is not None:
            # Cleanup must never replace the stable publish error raised above.
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def _read_bounded(path: Path) -> bytes:
    """Read once through an opened descriptor and close stat/read races."""

    _reject_link_or_reparse(path)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError as exc:
        raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_NOT_FOUND") from exc
    except OSError as exc:
        raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_UNAVAILABLE") from exc
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            encoded = stream.read(_MAX_ARTIFACT_BYTES + 1)
        if len(encoded) > _MAX_ARTIFACT_BYTES:
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID")
        return encoded
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _reject_link_or_reparse(path: Path) -> None:
    """Fail closed when an existing target or parent redirects elsewhere."""

    current = path
    while True:
        try:
            metadata = os.lstat(current)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_UNAVAILABLE") from exc
        else:
            attributes = getattr(metadata, "st_file_attributes", 0)
            reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            if stat.S_ISLNK(metadata.st_mode) or bool(attributes & reparse):
                raise AnalyticsDataProfileRegistryError("ANALYTICS_DATA_PROFILE_INVALID")
        if current.parent == current:
            break
        current = current.parent
