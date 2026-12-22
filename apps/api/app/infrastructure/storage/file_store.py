"""Local raw-file storage (P2 dispatch item 2).

The legacy Flag-off path stores uploaded bytes under
`data/raw_documents/<kb_id>/<file_id><ext>` and overwrites the same file ID.
The release pipeline instead uses KB-scoped, content-addressed immutable blobs
under a hashed physical scope. Raw files are the migrated *source of truth*;
everything derived (chunks/vectors/table-facts) is rebuilt from them (iron law
#8)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

_DEFAULT_ROOT = Path(__file__).resolve().parents[5] / "data" / "raw_documents"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SHA256_PREFIX_RE = re.compile(r"^[0-9a-f]{2}$")
_REVISION_DIRECTORY_SUFFIX = "r"
_REPARSE_POINT_ATTRIBUTE = 0x400
_WINDOWS_LEGACY_DIRECTORY_LIMIT = 248
_TRANSIENT_LINK_RETRIES = 150
_TRANSIENT_LINK_WAIT_SECONDS = 0.005
_WINDOWS_RESERVED_COMPONENT_RE = re.compile(
    r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$",
    re.IGNORECASE,
)


class RevisionBlobStorageError(RuntimeError):
    """Base class for typed, server-side immutable-blob failures."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class RevisionBlobConflict(RevisionBlobStorageError):
    """The content-addressed target exists with different bytes."""


class RevisionBlobIntegrityError(RevisionBlobStorageError):
    """A storage reference, expected hash, or stored payload is invalid."""


class RevisionBlobNotFound(RevisionBlobIntegrityError):
    """The scoped immutable blob does not exist."""


@dataclass(frozen=True, slots=True)
class StoredRevisionBlob:
    """Internal result used to construct a persisted ``DocumentRevision``."""

    storage_ref: str
    content_hash: str
    byte_size: int
    path: Path


class FileStore:
    def __init__(self, root: Path | str | None = None) -> None:
        requested_root = Path(root) if root else _DEFAULT_ROOT
        try:
            # Resolve only the trusted parent. Both storage directories are
            # deliberately left unresolved so a link/junction at either exact
            # boundary is rejected rather than adopted as a trust root.
            parent = requested_root.parent.absolute()
            if _needs_windows_extended_path(parent):
                parent = _windows_extended_path(parent)
            trusted_parent = parent.resolve(strict=False)
            self._root = trusted_parent / requested_root.name
            self._state_path = trusted_parent / f".{requested_root.name}_file_state.json"
            self._revision_anchor = (
                trusted_parent / f".{requested_root.name}_{_REVISION_DIRECTORY_SUFFIX}"
            )
        except (OSError, RuntimeError) as exc:
            raise RevisionBlobStorageError("REVISION_BLOB_ROOT_RESOLUTION_FAILED") from exc

    def save(self, kb_id: str, file_id: str, data: bytes, *, suffix: str = "") -> Path:
        target = self.path_for(kb_id, file_id, suffix=suffix)
        target_dir = target.parent
        target_dir.mkdir(parents=True, exist_ok=True)
        target = self.path_for(kb_id, file_id, suffix=suffix)
        return _replace_legacy_bytes(target, data, self._root)

    def save_revision_blob(
        self,
        kb_id: str,
        data: bytes,
        *,
        expected_content_hash: str | None = None,
    ) -> StoredRevisionBlob:
        """Publish immutable bytes at a KB-scoped, content-addressed target.

        Publication uses a same-directory temporary file and an atomic hard-link
        create. A concurrent publisher can win without either writer replacing
        the other's target. Existing identical bytes are reused; any conflicting
        payload fails closed.
        """

        if not isinstance(data, bytes):
            raise RevisionBlobIntegrityError("REVISION_BLOB_BYTES_REQUIRED")
        content_hash = hashlib.sha256(data).hexdigest()
        if expected_content_hash is not None:
            expected = _validated_sha256(expected_content_hash)
            if expected != content_hash:
                raise RevisionBlobIntegrityError("REVISION_BLOB_EXPECTED_HASH_MISMATCH")

        storage_ref = _storage_ref_for_hash(content_hash)
        target = self._revision_blob_path(kb_id, storage_ref)
        if _lstat_optional(target) is not None:
            _require_identical_blob(target, data)
            return StoredRevisionBlob(
                storage_ref=storage_ref,
                content_hash=content_hash,
                byte_size=len(data),
                path=target,
            )

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RevisionBlobStorageError("REVISION_BLOB_DIRECTORY_CREATE_FAILED") from exc
        # Revalidate the complete chain after directory creation so a linked or
        # reparse-point component cannot become its own escaping trust anchor.
        target = self._revision_blob_path(kb_id, storage_ref)
        try:
            file_descriptor, temporary_name = tempfile.mkstemp(
                prefix=".rb-",
                suffix=".tmp",
                dir=target.parent,
            )
        except OSError as exc:
            raise RevisionBlobStorageError("REVISION_BLOB_TEMP_CREATE_FAILED") from exc
        temporary_path = Path(temporary_name)
        try:
            _write_temporary_blob(file_descriptor, data)
            target = self._revision_blob_path(kb_id, storage_ref)
            try:
                os.link(temporary_path, target)
            except FileExistsError:
                _require_identical_blob(target, data)
            except OSError as exc:
                # Some platforms surface an existing destination as a generic
                # OSError. It is safe to accept only an already-complete,
                # byte-identical winner; every other publish failure is typed.
                if _lstat_optional(target) is not None:
                    _require_identical_blob(target, data)
                else:
                    raise RevisionBlobStorageError("REVISION_BLOB_PUBLISH_FAILED") from exc
        finally:
            _remove_temporary_blob(temporary_path)

        # The temporary hard link is gone before the blob becomes observable to
        # the caller. Verify a single-link, byte-identical target one final time.
        target = self._revision_blob_path(kb_id, storage_ref)
        _require_identical_blob(target, data)

        return StoredRevisionBlob(
            storage_ref=storage_ref,
            content_hash=content_hash,
            byte_size=len(data),
            path=target,
        )

    def read_revision_blob(
        self,
        kb_id: str,
        storage_ref: str,
        *,
        expected_content_hash: str,
    ) -> bytes:
        """Read immutable bytes only after scoped reference and hash validation."""

        target, digest = self._validated_revision_target(
            kb_id,
            storage_ref,
            expected_content_hash=expected_content_hash,
        )
        return _read_and_verify_blob(target, digest)

    def _validated_revision_target(
        self,
        kb_id: str,
        storage_ref: str,
        *,
        expected_content_hash: str,
    ) -> tuple[Path, str]:
        expected = _validated_sha256(expected_content_hash)
        digest = _hash_from_storage_ref(storage_ref)
        if digest != expected:
            raise RevisionBlobIntegrityError("REVISION_BLOB_REFERENCE_HASH_MISMATCH")
        return self._revision_blob_path(kb_id, storage_ref), digest

    def _revision_blob_path(self, kb_id: str, storage_ref: str) -> Path:
        scope_digest = _revision_scope_digest(kb_id)
        digest = _hash_from_storage_ref(storage_ref)
        anchor = self._revision_anchor
        candidate = anchor / scope_digest / digest
        if _needs_windows_extended_path(candidate):
            # Use one namespace for containment checks, publish, and subsequent reads.
            anchor = _windows_extended_path(anchor)
            candidate = anchor / scope_digest / digest
            return _windows_extended_path(_secure_revision_path(candidate, anchor))
        return _secure_revision_path(candidate, anchor)

    def path_for(self, kb_id: str, file_id: str, *, suffix: str = "") -> Path:
        safe_kb_id = _safe_component(kb_id)
        safe_file_id = _safe_component(file_id)
        safe_suffix = _safe_legacy_suffix(suffix)
        return _ensure_inside(
            self._root / safe_kb_id / f"{safe_file_id}{safe_suffix}",
            self._root,
        )

    def exists(self, kb_id: str, file_id: str, *, suffix: str = "") -> bool:
        return self.path_for(kb_id, file_id, suffix=suffix).exists()

    def path_for_file(self, kb_id: str, file_id: str) -> Path | None:
        kb_dir = _ensure_inside(self._root / _safe_component(kb_id), self._root)
        safe_file_id = _safe_component(file_id)
        if not kb_dir.exists():
            return None
        matches = sorted(kb_dir.glob(f"{safe_file_id}*"))
        for match in matches:
            safe_match = _ensure_inside(match, self._root)
            if safe_match.is_file() and safe_match.stem == safe_file_id:
                return safe_match
        return None

    def list_legacy_files(self, kb_id: str) -> tuple[Path, ...]:
        """List only direct legacy raw files for baseline validation.

        Revision blobs live under a separate sibling anchor and therefore can
        never be mistaken for unregistered legacy source files.
        """

        kb_dir = _ensure_inside(self._root / _safe_component(kb_id), self._root)
        if not kb_dir.exists():
            return ()
        files: list[Path] = []
        for candidate in kb_dir.iterdir():
            safe_candidate = _ensure_inside(candidate, self._root)
            if safe_candidate.is_file():
                files.append(safe_candidate)
        return tuple(sorted(files, key=lambda item: item.name))

    def read(self, kb_id: str, file_id: str) -> bytes | None:
        path = self.path_for_file(kb_id, file_id)
        return path.read_bytes() if path else None

    def size_bytes(self, kb_id: str, file_id: str) -> int | None:
        """Return the raw source size without reading the whole file into memory."""
        path = self.path_for_file(kb_id, file_id)
        return path.stat().st_size if path else None

    def delete(self, kb_id: str, file_id: str) -> bool:
        path = self.path_for_file(kb_id, file_id)
        self.clear_enabled(kb_id, file_id)
        if path is None:
            return False
        path.unlink(missing_ok=True)
        return True

    def archive_files(self, kb_id: str, legacy_indexes: list[str]) -> list[Path]:
        """Enumerate the two exclusive KB directories without following links."""
        paths: list[Path] = []
        for root, scope in (
            (self._root, _safe_component(kb_id)),
            (self._revision_anchor, _revision_scope_digest(kb_id)),
        ):
            directory = _ensure_inside(root / scope, root)
            if not directory.exists():
                continue
            for child in directory.iterdir():
                path = _ensure_inside(child, root)
                if not path.is_file():
                    raise ValueError("unexpected storage entry")
                paths.append(path)
        indexes = self._root.parent / "index_versions"
        for index_id in legacy_indexes:
            digest = hashlib.sha256(index_id.encode()).hexdigest()
            paths.append(_ensure_inside(indexes / digest / "table_facts.json", indexes))
        return paths

    def delete_kb(self, kb_id: str) -> int:
        kb_dir = _ensure_inside(self._root / _safe_component(kb_id), self._root)
        if not kb_dir.exists():
            return 0
        count = 0
        for path in kb_dir.iterdir():
            safe_path = _ensure_inside(path, self._root)
            if safe_path.is_file():
                safe_path.unlink(missing_ok=True)
                count += 1
        try:
            kb_dir.rmdir()
        except OSError:
            pass
        self.clear_kb_state(kb_id)
        return count

    def is_enabled(self, kb_id: str, file_id: str, *, default: bool = True) -> bool:
        return bool(self._read_state().get(_state_key(kb_id, file_id), default))

    def set_enabled(self, kb_id: str, file_id: str, enabled: bool) -> None:
        state = self._read_state()
        state[_state_key(kb_id, file_id)] = bool(enabled)
        self._write_state(state)

    def clear_enabled(self, kb_id: str, file_id: str) -> None:
        state = self._read_state()
        state.pop(_state_key(kb_id, file_id), None)
        self._write_state(state)

    def clear_kb_state(self, kb_id: str) -> None:
        prefix = f"{_safe_component(kb_id)}/"
        state = {
            key: value for key, value in self._read_state().items() if not key.startswith(prefix)
        }
        self._write_state(state)

    def _read_state(self) -> dict[str, bool]:
        if not self._state_path.exists():
            return {}
        data = json.loads(self._state_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return {str(key): bool(value) for key, value in data.items()}

    def _write_state(self, state: dict[str, bool]) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        self._state_path.write_text(
            json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            encoding="utf-8",
        )


def _safe_component(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("unsafe storage key")
    if (
        not value
        or value != value.strip()
        or len(value) > 256
        or value in {".", ".."}
        or value.endswith((".", " "))
        or any(char in value for char in "/\\:*?[]\x00")
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
        or _WINDOWS_RESERVED_COMPONENT_RE.fullmatch(value) is not None
    ):
        raise ValueError("unsafe storage key")
    return value


def _safe_legacy_suffix(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("unsafe storage suffix")
    if value == "":
        return value
    if (
        len(value) > 64
        or not value.startswith(".")
        or value.endswith((".", " "))
        or any(char in value for char in "/\\:*?[]\x00")
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
        or re.fullmatch(r"(?:\.[A-Za-z0-9_-]+)+", value) is None
    ):
        raise ValueError("unsafe storage suffix")
    return value


def _safe_revision_scope(value: str) -> str:
    if not isinstance(value, str):
        raise RevisionBlobIntegrityError("REVISION_BLOB_INVALID_KB_SCOPE")
    if (
        not value
        or not value.strip()
        or len(value) > 64
        or value in {".", ".."}
        or any(character in value for character in ("/", "\\", ":", "\x00"))
        or any(character in value for character in "*?[]")
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise RevisionBlobIntegrityError("REVISION_BLOB_INVALID_KB_SCOPE")
    return value


def _revision_scope_digest(value: str) -> str:
    exact_scope = _safe_revision_scope(value)
    return hashlib.sha256(exact_scope.encode("utf-8")).hexdigest()


def _validated_sha256(value: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise RevisionBlobIntegrityError("REVISION_BLOB_INVALID_HASH")
    return value


def _storage_ref_for_hash(content_hash: str) -> str:
    digest = _validated_sha256(content_hash)
    return f"sha256/{digest[:2]}/{digest}"


def _hash_from_storage_ref(storage_ref: str) -> str:
    if not isinstance(storage_ref, str) or any(
        character in storage_ref for character in ("\\", ":", "\x00")
    ):
        raise RevisionBlobIntegrityError("REVISION_BLOB_INVALID_STORAGE_REF")
    parts = storage_ref.split("/")
    if len(parts) != 3 or parts[0] != "sha256":
        raise RevisionBlobIntegrityError("REVISION_BLOB_INVALID_STORAGE_REF")
    prefix, digest = parts[1], parts[2]
    if (
        _SHA256_PREFIX_RE.fullmatch(prefix) is None
        or _SHA256_RE.fullmatch(digest) is None
        or prefix != digest[:2]
    ):
        raise RevisionBlobIntegrityError("REVISION_BLOB_INVALID_STORAGE_REF")
    return digest


def _secure_revision_path(candidate: Path, anchor: Path) -> Path:
    try:
        candidate.relative_to(anchor)
    except ValueError as exc:
        raise RevisionBlobIntegrityError("REVISION_BLOB_PATH_ESCAPE") from exc
    _assert_no_linked_path_components(anchor, candidate)
    try:
        resolved_anchor = anchor.resolve(strict=False)
        resolved_candidate = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise RevisionBlobStorageError("REVISION_BLOB_PATH_RESOLUTION_FAILED") from exc
    if not _resolved_path_is_within(resolved_candidate, resolved_anchor):
        raise RevisionBlobIntegrityError("REVISION_BLOB_PATH_ESCAPE")
    return resolved_candidate


def _resolved_path_is_within(candidate: Path, anchor: Path) -> bool:
    if os.name != "nt":
        return candidate == anchor or anchor in candidate.parents
    normalized_anchor = _windows_comparison_path(anchor)
    normalized_candidate = _windows_comparison_path(candidate)
    try:
        return os.path.commonpath((normalized_anchor, normalized_candidate)) == normalized_anchor
    except ValueError:
        return False


def _windows_comparison_path(path: Path) -> str:
    normalized = os.path.normcase(os.path.normpath(str(path)))
    extended_unc_prefix = "\\\\?\\unc\\"
    extended_prefix = "\\\\?\\"
    if normalized.startswith(extended_unc_prefix):
        return "\\\\" + normalized[len(extended_unc_prefix) :]
    if normalized.startswith(extended_prefix):
        return normalized[len(extended_prefix) :]
    return normalized


def _needs_windows_extended_path(path: Path) -> bool:
    return (
        os.name == "nt"
        and len(str(path).encode("utf-16-le", errors="surrogatepass"))
        >= 2 * _WINDOWS_LEGACY_DIRECTORY_LIMIT
    )


def _windows_extended_path(path: Path) -> Path:
    name = os.path.abspath(path)
    if name.startswith(("\\\\?\\", "\\\\.\\")):
        return Path(name)
    if name.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + name[2:])
    return Path("\\\\?\\" + name)


def _assert_no_linked_path_components(anchor: Path, candidate: Path) -> None:
    relative = candidate.relative_to(anchor)
    current = anchor
    for component in (None, *relative.parts):
        if component is not None:
            current /= component
        file_status = _lstat_optional(current)
        if file_status is not None and _is_link_or_reparse(file_status):
            raise RevisionBlobIntegrityError("REVISION_BLOB_LINKED_PATH_FORBIDDEN")


def _is_link_or_reparse(file_status: os.stat_result) -> bool:
    return stat.S_ISLNK(file_status.st_mode) or bool(
        getattr(file_status, "st_file_attributes", 0) & _REPARSE_POINT_ATTRIBUTE
    )


def _lstat_optional(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RevisionBlobStorageError("REVISION_BLOB_PATH_INSPECTION_FAILED") from exc


def _require_identical_blob(path: Path, expected: bytes) -> None:
    for attempt in range(_TRANSIENT_LINK_RETRIES + 1):
        file_status = _lstat_optional(path)
        if file_status is None:
            raise RevisionBlobConflict("REVISION_BLOB_TARGET_DISAPPEARED")
        if _is_link_or_reparse(file_status) or not stat.S_ISREG(file_status.st_mode):
            raise RevisionBlobConflict("REVISION_BLOB_CONTENT_CONFLICT")
        if file_status.st_nlink != 1:
            internal_publish_in_progress = _discard_matching_internal_temp_links(path, file_status)
            after_cleanup = _lstat_optional(path)
            if after_cleanup is None:
                raise RevisionBlobConflict("REVISION_BLOB_TARGET_DISAPPEARED")
            if after_cleanup.st_nlink == 1:
                continue
            if not internal_publish_in_progress:
                raise RevisionBlobConflict("REVISION_BLOB_EXTERNAL_LINK_CONFLICT")
            if attempt < _TRANSIENT_LINK_RETRIES:
                time.sleep(_TRANSIENT_LINK_WAIT_SECONDS)
                continue
            raise RevisionBlobConflict("REVISION_BLOB_EXTERNAL_LINK_CONFLICT")
        data = _read_blob_bytes(path)
        after = _lstat_optional(path)
        if after is None or not _same_file_state(file_status, after):
            raise RevisionBlobConflict("REVISION_BLOB_CHANGED_DURING_READ")
        if data != expected:
            raise RevisionBlobConflict("REVISION_BLOB_CONTENT_CONFLICT")
        return
    raise RevisionBlobConflict("REVISION_BLOB_EXTERNAL_LINK_CONFLICT")


def _discard_matching_internal_temp_links(
    target: Path,
    target_status: os.stat_result,
) -> bool:
    """Remove only private publish links to the target's completed inode."""

    try:
        candidates = tuple(target.parent.glob(".rb-*.tmp"))
    except OSError as exc:
        raise RevisionBlobStorageError("REVISION_BLOB_TEMP_CLEANUP_FAILED") from exc
    matched = False
    for candidate in candidates:
        candidate_status = _lstat_optional(candidate)
        if candidate_status is None:
            continue
        if (
            _is_link_or_reparse(candidate_status)
            or not stat.S_ISREG(candidate_status.st_mode)
            or (candidate_status.st_dev, candidate_status.st_ino)
            != (target_status.st_dev, target_status.st_ino)
        ):
            continue
        matched = True
        try:
            candidate.unlink(missing_ok=True)
        except FileNotFoundError:
            continue
        except OSError as exc:
            if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in {5, 32}:
                # A concurrent publisher may still own the temporary handle on
                # Windows. Its finally block removes the name; the bounded
                # identity loop waits for nlink to return to one.
                continue
            raise RevisionBlobStorageError("REVISION_BLOB_TEMP_CLEANUP_FAILED") from exc
    return matched


def _read_and_verify_blob(path: Path, expected_hash: str) -> bytes:
    before = _lstat_optional(path)
    if before is None:
        raise RevisionBlobNotFound("REVISION_BLOB_NOT_FOUND")
    if _is_link_or_reparse(before) or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise RevisionBlobIntegrityError("REVISION_BLOB_UNSAFE_FILE_IDENTITY")
    data = _read_blob_bytes(path)
    after = _lstat_optional(path)
    if after is None or not _same_file_state(before, after):
        raise RevisionBlobIntegrityError("REVISION_BLOB_CHANGED_DURING_READ")
    if hashlib.sha256(data).hexdigest() != expected_hash:
        raise RevisionBlobIntegrityError("REVISION_BLOB_CONTENT_HASH_MISMATCH")
    return data


def _read_blob_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise RevisionBlobNotFound("REVISION_BLOB_NOT_FOUND") from exc
    except OSError as exc:
        raise RevisionBlobStorageError("REVISION_BLOB_READ_FAILED") from exc


def _same_file_state(before: os.stat_result, after: os.stat_result) -> bool:
    return (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
        before.st_nlink,
    ) == (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
        after.st_nlink,
    )


def _remove_temporary_blob(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise RevisionBlobStorageError("REVISION_BLOB_TEMP_CLEANUP_FAILED") from exc


def _write_temporary_blob(file_descriptor: int, data: bytes) -> None:
    try:
        stream = os.fdopen(file_descriptor, "wb")
    except OSError as exc:
        try:
            os.close(file_descriptor)
        except OSError:
            pass
        raise RevisionBlobStorageError("REVISION_BLOB_TEMP_WRITE_FAILED") from exc
    with stream:
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except OSError as exc:
            # If later cleanup also fails, never leave customer payload in an
            # unreferenced temporary file. Best-effort truncation happens while
            # the descriptor is still open and before the typed error escapes.
            try:
                os.ftruncate(stream.fileno(), 0)
                stream.flush()
            except OSError:
                pass
            raise RevisionBlobStorageError("REVISION_BLOB_TEMP_WRITE_FAILED") from exc


def _replace_legacy_bytes(target: Path, data: bytes, root: Path) -> Path:
    """Preserve legacy overwrite semantics without mutating a hard-linked inode."""

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=".legacy-",
        suffix=".tmp",
        dir=target.parent,
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(file_descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
        target = _ensure_inside(target, root)
        os.replace(temporary_path, target)
        return _ensure_inside(target, root)
    finally:
        temporary_path.unlink(missing_ok=True)


def _state_key(kb_id: str, file_id: str) -> str:
    return f"{_safe_component(kb_id)}/{_safe_component(file_id)}"


def _ensure_inside(path: Path, root: Path) -> Path:
    try:
        relative = path.relative_to(root)
        root_status = os.lstat(root)
    except FileNotFoundError:
        root_status = None
    except OSError as exc:
        raise ValueError("unsafe storage path") from exc
    if root_status is not None and _is_link_or_reparse(root_status):
        raise ValueError("unsafe storage path")
    try:
        root_resolved = root.resolve(strict=False)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("storage path escaped root") from exc
    current = root_resolved
    for component in relative.parts:
        current /= component
        try:
            file_status = os.lstat(current)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise ValueError("unsafe storage path") from exc
        if _is_link_or_reparse(file_status):
            raise ValueError("unsafe storage path")
    try:
        resolved = current.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError("unsafe storage path") from exc
    if root_resolved not in resolved.parents and resolved != root_resolved:
        raise ValueError("storage path escaped root")
    return resolved
