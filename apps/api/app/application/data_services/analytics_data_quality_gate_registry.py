"""Immutable filesystem registry for governed analytics quality gates."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from hashlib import sha256
from pathlib import Path

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_quality import (
    DATA_QUALITY_GATE_SCHEMA_VERSION,
    SalesLogisticsDataQualityGateRefV1,
    SalesLogisticsDataQualityGateV1,
)

_MAX_ARTIFACT_BYTES = 1_048_576


class AnalyticsDataQualityGateRegistryError(ValueError):
    """Payload-free stable failure raised by the quality-gate registry."""

    _SAFE_CODES = frozenset(
        {
            "ANALYTICS_DATA_QUALITY_GATE_CONFLICT",
            "ANALYTICS_DATA_QUALITY_GATE_INVALID",
            "ANALYTICS_DATA_QUALITY_GATE_NOT_FOUND",
            "ANALYTICS_DATA_QUALITY_GATE_TYPE_MISMATCH",
            "ANALYTICS_DATA_QUALITY_GATE_UNAVAILABLE",
        }
    )

    def __init__(self, code: str) -> None:
        if code not in self._SAFE_CODES:
            code = "ANALYTICS_DATA_QUALITY_GATE_INVALID"
        self.code = code
        super().__init__(code)


class FileSystemAnalyticsDataQualityGateRegistry:
    """Publish once and reload one exact self-verifying quality gate.

    The root and every artifact expectation are injected explicitly. There is
    no active pointer, latest-version lookup, profile fallback, or database
    access at this boundary.
    """

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).absolute()
        _reject_link_or_reparse(self._root)

    def serialize(self, gate: SalesLogisticsDataQualityGateV1) -> bytes:
        resolved = _revalidate_gate(gate)
        payload = resolved.model_dump(mode="json", round_trip=True)
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        if len(encoded) > _MAX_ARTIFACT_BYTES:
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID")
        return encoded

    def publish(
        self,
        gate: SalesLogisticsDataQualityGateV1,
    ) -> SalesLogisticsDataQualityGateRefV1:
        resolved = _revalidate_gate(gate)
        ref = resolved.to_ref()
        path = self.artifact_path(ref)
        _publish_if_absent(path, self.serialize(resolved))
        loaded = self.load(
            ref,
            expected_data_profile_refs=resolved.data_profile_refs,
            expected_policy_ref=resolved.policy_ref,
        )
        if loaded != resolved:
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_CONFLICT")
        return ref

    def load(
        self,
        ref: VersionedArtifactRefV1,
        *,
        expected_data_profile_refs: tuple[VersionedArtifactRefV1, ...],
        expected_policy_ref: VersionedArtifactRefV1,
    ) -> SalesLogisticsDataQualityGateV1:
        if ref.artifact_schema_version != DATA_QUALITY_GATE_SCHEMA_VERSION:
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_TYPE_MISMATCH")
        resolved_ref = _revalidate_gate_ref(ref)
        expected_profiles = tuple(
            _revalidate_artifact_ref(item) for item in expected_data_profile_refs
        )
        expected_policy = _revalidate_artifact_ref(expected_policy_ref)
        payload = _read_payload(self.artifact_path(resolved_ref))
        try:
            gate = SalesLogisticsDataQualityGateV1.model_validate(payload)
        except Exception as exc:
            raise AnalyticsDataQualityGateRegistryError(
                "ANALYTICS_DATA_QUALITY_GATE_INVALID"
            ) from exc
        if gate.to_ref() != resolved_ref:
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID")
        if gate.data_profile_refs != expected_profiles or gate.policy_ref != expected_policy:
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_TYPE_MISMATCH")
        return gate

    def artifact_path(self, ref: VersionedArtifactRefV1) -> Path:
        """Return the deterministic server-side path for one exact identity."""

        resolved_ref = _revalidate_gate_ref(ref)
        identity = sha256(resolved_ref.artifact_id.encode("utf-8")).hexdigest()
        path = self._root / identity / f"revision-{resolved_ref.revision}.json"
        try:
            within_root = os.path.commonpath((str(self._root), str(path))) == str(self._root)
        except ValueError:
            within_root = False
        if not within_root:
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID")
        _reject_link_or_reparse(path.parent)
        _reject_link_or_reparse(path)
        return path


def _revalidate_gate(
    gate: SalesLogisticsDataQualityGateV1,
) -> SalesLogisticsDataQualityGateV1:
    try:
        resolved = SalesLogisticsDataQualityGateV1.model_validate(
            gate.model_dump(mode="json", round_trip=True)
        )
    except Exception as exc:
        raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID") from exc
    if resolved.schema_version != DATA_QUALITY_GATE_SCHEMA_VERSION:
        raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_TYPE_MISMATCH")
    return resolved


def _revalidate_gate_ref(
    ref: VersionedArtifactRefV1,
) -> SalesLogisticsDataQualityGateRefV1:
    try:
        return SalesLogisticsDataQualityGateRefV1.model_validate(
            ref.model_dump(mode="json", round_trip=True)
        )
    except Exception as exc:
        raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID") from exc


def _revalidate_artifact_ref(ref: VersionedArtifactRefV1) -> VersionedArtifactRefV1:
    try:
        return VersionedArtifactRefV1.model_validate(ref.model_dump(mode="json", round_trip=True))
    except Exception as exc:
        raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID") from exc


def _read_payload(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(_read_bounded(path).decode("utf-8"))
    except AnalyticsDataQualityGateRegistryError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AnalyticsDataQualityGateRegistryError(
            "ANALYTICS_DATA_QUALITY_GATE_UNAVAILABLE"
        ) from exc
    if not isinstance(payload, dict):
        raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID")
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
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_CONFLICT")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".analytics-data-quality-gate-",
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
                raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_CONFLICT")
        except OSError as exc:
            try:
                published = _read_bounded(path) == encoded
            except AnalyticsDataQualityGateRegistryError:
                published = False
            if not published:
                raise AnalyticsDataQualityGateRegistryError(
                    "ANALYTICS_DATA_QUALITY_GATE_UNAVAILABLE"
                ) from exc
    except AnalyticsDataQualityGateRegistryError:
        raise
    except OSError as exc:
        raise AnalyticsDataQualityGateRegistryError(
            "ANALYTICS_DATA_QUALITY_GATE_UNAVAILABLE"
        ) from exc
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
        raise AnalyticsDataQualityGateRegistryError(
            "ANALYTICS_DATA_QUALITY_GATE_NOT_FOUND"
        ) from exc
    except OSError as exc:
        raise AnalyticsDataQualityGateRegistryError(
            "ANALYTICS_DATA_QUALITY_GATE_UNAVAILABLE"
        ) from exc
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            encoded = stream.read(_MAX_ARTIFACT_BYTES + 1)
        if len(encoded) > _MAX_ARTIFACT_BYTES:
            raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID")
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
            raise AnalyticsDataQualityGateRegistryError(
                "ANALYTICS_DATA_QUALITY_GATE_UNAVAILABLE"
            ) from exc
        else:
            attributes = getattr(metadata, "st_file_attributes", 0)
            reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            if stat.S_ISLNK(metadata.st_mode) or bool(attributes & reparse):
                raise AnalyticsDataQualityGateRegistryError("ANALYTICS_DATA_QUALITY_GATE_INVALID")
        if current.parent == current:
            break
        current = current.parent


__all__ = [
    "AnalyticsDataQualityGateRegistryError",
    "FileSystemAnalyticsDataQualityGateRegistry",
]
