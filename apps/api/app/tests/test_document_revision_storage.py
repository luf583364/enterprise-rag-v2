from __future__ import annotations

import hashlib
import os
import stat
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock
from types import SimpleNamespace

import pytest

from app.infrastructure.storage import file_store as file_store_module
from app.infrastructure.storage.file_store import (
    FileStore,
    RevisionBlobConflict,
    RevisionBlobIntegrityError,
    RevisionBlobNotFound,
    RevisionBlobStorageError,
    StoredRevisionBlob,
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _blob_path(root: Path, kb_id: str, digest: str) -> Path:
    scope_digest = hashlib.sha256(kb_id.encode("utf-8")).hexdigest()
    return _revision_root(root) / scope_digest / digest


def _revision_root(root: Path) -> Path:
    return root.parent / f".{root.name}_r"


@pytest.mark.parametrize("payload", [b"", b"immutable policy bytes"])
def test_revision_blob_is_deterministically_content_addressed(
    tmp_path: Path,
    payload: bytes,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)

    stored = store.save_revision_blob("kb-1", payload)
    digest = _sha256(payload)

    assert isinstance(stored, StoredRevisionBlob)
    assert stored.storage_ref == f"sha256/{digest[:2]}/{digest}"
    assert stored.content_hash == digest
    assert stored.byte_size == len(payload)
    assert stored.path == _blob_path(root, "kb-1", digest).resolve()
    assert stored.path.read_bytes() == payload
    assert (
        store.read_revision_blob(
            "kb-1",
            stored.storage_ref,
            expected_content_hash=digest,
        )
        == payload
    )


def test_identical_revision_blob_save_is_idempotent_without_rewriting(tmp_path: Path) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    payload = b"same bytes"

    first = store.save_revision_blob("kb-1", payload)
    first_mtime = first.path.stat().st_mtime_ns
    second = store.save_revision_blob(
        "kb-1",
        payload,
        expected_content_hash=first.content_hash,
    )

    assert second == first
    assert second.path.stat().st_mtime_ns == first_mtime
    revision_scope = _revision_root(root) / _sha256(b"kb-1")
    assert [path for path in revision_scope.rglob("*") if path.is_file()] == [first.path]


def test_revision_blobs_are_physically_isolated_by_knowledge_base(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "raw")
    payload = b"shared bytes"
    first = store.save_revision_blob("kb-a", payload)

    with pytest.raises(RevisionBlobNotFound):
        store.read_revision_blob(
            "kb-b",
            first.storage_ref,
            expected_content_hash=first.content_hash,
        )

    second = store.save_revision_blob("kb-b", payload)
    assert second.storage_ref == first.storage_ref
    assert second.path != first.path
    assert second.path.read_bytes() == payload


def test_windows_aliasing_knowledge_base_ids_have_distinct_hashed_scopes(
    tmp_path: Path,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    payload = b"same content under path-aliasing KB identities"
    kb_ids = ("KB-DOT", "kb-dot.", "kb-dot ")
    first = store.save_revision_blob(kb_ids[0], payload)

    for kb_id in kb_ids[1:]:
        with pytest.raises(RevisionBlobNotFound):
            store.read_revision_blob(
                kb_id,
                first.storage_ref,
                expected_content_hash=first.content_hash,
            )

    stored = (first, *(store.save_revision_blob(kb_id, payload) for kb_id in kb_ids[1:]))
    scope_paths = {item.path.parent for item in stored}

    assert len(scope_paths) == len(kb_ids)
    for kb_id, item in zip(kb_ids, stored, strict=True):
        scope_digest = hashlib.sha256(kb_id.encode("utf-8")).hexdigest()
        assert item.path == _blob_path(root, kb_id, first.content_hash).resolve()
        assert item.path.parent.name == scope_digest
        assert item.path.parent.name.islower()
        assert kb_id not in item.path.parts


@pytest.mark.parametrize("kb_id", ["CON", "PRN", "AUX", "COM1", "LPT9"])
def test_windows_reserved_names_are_safe_when_scope_is_hashed(
    tmp_path: Path,
    kb_id: str,
) -> None:
    store = FileStore(tmp_path / "raw")

    stored = store.save_revision_blob(kb_id, b"reserved logical identity")

    assert kb_id not in stored.path.parts
    assert stored.path.parent.name == hashlib.sha256(kb_id.encode("utf-8")).hexdigest()


def test_existing_different_bytes_are_never_overwritten(tmp_path: Path) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    intended = b"intended immutable bytes"
    digest = _sha256(intended)
    target = _blob_path(root, "kb-1", digest)
    target.parent.mkdir(parents=True)
    target.write_bytes(b"corrupt pre-existing bytes")

    with pytest.raises(RevisionBlobConflict):
        store.save_revision_blob("kb-1", intended)

    assert target.read_bytes() == b"corrupt pre-existing bytes"


def test_expected_hash_mismatch_creates_nothing(tmp_path: Path) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)

    with pytest.raises(RevisionBlobIntegrityError):
        store.save_revision_blob(
            "kb-1",
            b"payload",
            expected_content_hash="0" * 64,
        )

    assert not root.exists()


@pytest.mark.parametrize(
    "storage_ref",
    [
        "../sha256/aa/" + "a" * 64,
        "sha256\\aa\\" + "a" * 64,
        "sha256/aa/" + "A" * 64,
        "sha256/ff/" + "a" * 64,
        "sha256/aa/" + "a" * 63,
        "sha256/aa/" + "a" * 64 + "/extra",
        "md5/aa/" + "a" * 64,
    ],
)
def test_forged_revision_storage_refs_fail_closed(
    tmp_path: Path,
    storage_ref: str,
) -> None:
    store = FileStore(tmp_path / "raw")

    with pytest.raises(RevisionBlobIntegrityError):
        store.read_revision_blob(
            "kb-1",
            storage_ref,
            expected_content_hash="a" * 64,
        )


@pytest.mark.parametrize(
    "kb_id",
    ["", ".", "..", "../escape", "a/b", "a\\b", "C:escape", "line\nbreak", "nul\x00byte"],
)
def test_unsafe_revision_knowledge_base_scope_fails_closed(
    tmp_path: Path,
    kb_id: str,
) -> None:
    store = FileStore(tmp_path / "raw")

    with pytest.raises(RevisionBlobIntegrityError):
        store.save_revision_blob(kb_id, b"payload")


def test_tampered_revision_blob_fails_closed_on_read(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "raw")
    stored = store.save_revision_blob("kb-1", b"trusted bytes")
    stored.path.write_bytes(b"tampered bytes")

    with pytest.raises(RevisionBlobIntegrityError):
        store.read_revision_blob(
            "kb-1",
            stored.storage_ref,
            expected_content_hash=stored.content_hash,
        )


def test_missing_revision_blob_has_typed_failure(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "raw")
    digest = _sha256(b"missing")

    with pytest.raises(RevisionBlobNotFound):
        store.read_revision_blob(
            "kb-1",
            f"sha256/{digest[:2]}/{digest}",
            expected_content_hash=digest,
        )


@pytest.mark.parametrize("first_publish_round", range(5))
@pytest.mark.parametrize("long_path", [False, True])
def test_concurrent_identical_writes_publish_one_complete_blob(
    tmp_path: Path,
    first_publish_round: int,
    long_path: bool,
) -> None:
    if long_path:
        tmp_path = tmp_path / ("nested-" + "x" * 90) / ("nested-" + "y" * 90)
    root = tmp_path / f"raw-{first_publish_round}"
    store = FileStore(root)
    payload = b"concurrent immutable payload" * 1024
    workers = 8
    barrier = Barrier(workers)

    def save() -> StoredRevisionBlob:
        barrier.wait()
        return store.save_revision_blob("kb-1", payload)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        stored = list(executor.map(lambda _index: save(), range(workers)))

    assert len({item.storage_ref for item in stored}) == 1
    assert len({item.path for item in stored}) == 1
    if long_path:
        assert len(str(stored[0].path)) > 260
    assert stored[0].path.read_bytes() == payload
    assert (
        store.read_revision_blob(
            "kb-1", stored[0].storage_ref, expected_content_hash=stored[0].content_hash
        )
        == payload
    )
    assert [path for path in stored[0].path.parent.iterdir() if path.is_file()] == [stored[0].path]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (r"E:\revision-root", r"\\?\E:\revision-root"),
        (r"\\server\share\revision-root", r"\\?\UNC\server\share\revision-root"),
        (r"\\?\E:\revision-root", r"\\?\E:\revision-root"),
        (r"\\?\UNC\server\share\revision-root", r"\\?\UNC\server\share\revision-root"),
    ],
)
def test_windows_extended_path_preserves_drive_unc_and_existing_prefix(
    path: str, expected: str
) -> None:
    assert file_store_module._windows_extended_path(Path(path)) == expected


@pytest.mark.skipif(os.name != "nt", reason="Windows extended-path comparison")
def test_windows_extended_path_prefix_has_same_containment_identity() -> None:
    anchor = Path(r"E:\revision-root")
    candidate = Path(r"\\?\E:\revision-root\scope\digest")
    outside = Path(r"\\?\E:\other-root\scope\digest")

    assert file_store_module._resolved_path_is_within(candidate, anchor) is True
    assert file_store_module._resolved_path_is_within(outside, anchor) is False


def test_concurrent_publish_survives_delayed_owner_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FileStore(tmp_path / "raw")
    payload = b"delayed immutable cleanup" * 1024
    workers = 4
    barrier = Barrier(workers)
    real_remove = file_store_module._remove_temporary_blob
    call_lock = Lock()
    call_count = 0

    def delayed_first_remove(path: Path) -> None:
        nonlocal call_count
        with call_lock:
            call_count += 1
            should_delay = call_count == 1
        if should_delay:
            time.sleep(0.35)
        real_remove(path)

    monkeypatch.setattr(file_store_module, "_remove_temporary_blob", delayed_first_remove)

    def save() -> StoredRevisionBlob:
        barrier.wait()
        return store.save_revision_blob("kb-1", payload)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        stored = list(executor.map(lambda _index: save(), range(workers)))

    assert len({item.path for item in stored}) == 1
    assert stored[0].path.read_bytes() == payload
    assert list(stored[0].path.parent.glob(".rb-*.tmp")) == []


def test_preexisting_external_hardlink_is_rejected(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "raw")
    payload = b"must not be mutable through another filename"
    stored = store.save_revision_blob("kb-1", payload)
    external_link = tmp_path / "external-link"
    os.link(stored.path, external_link)

    with pytest.raises(RevisionBlobConflict):
        store.save_revision_blob("kb-1", payload)
    with pytest.raises(RevisionBlobIntegrityError):
        store.read_revision_blob(
            "kb-1",
            stored.storage_ref,
            expected_content_hash=stored.content_hash,
        )

    assert stored.path.read_bytes() == payload


def test_revision_path_chain_rejects_symlink_or_reparse_redirection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "raw"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    try:
        os.symlink(outside, _revision_root(root), target_is_directory=True)
    except OSError:
        real_lstat = file_store_module._lstat_optional

        def reparse_lstat(path: Path) -> os.stat_result | SimpleNamespace | None:
            if path == _revision_root(root):
                return SimpleNamespace(
                    st_mode=stat.S_IFDIR,
                    st_file_attributes=0x400,
                )
            return real_lstat(path)

        monkeypatch.setattr(file_store_module, "_lstat_optional", reparse_lstat)
    store = FileStore(root)

    with pytest.raises(RevisionBlobIntegrityError) as caught:
        store.save_revision_blob("kb-1", b"must stay inside the anchored root")

    assert caught.value.code == "REVISION_BLOB_LINKED_PATH_FORBIDDEN"
    assert list(outside.iterdir()) == []


def test_atomic_publish_failure_leaves_no_target_or_temporary_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    payload = b"cannot publish"
    digest = _sha256(payload)

    def fail_link(_source: object, _target: object) -> None:
        raise OSError("injected publish failure")

    monkeypatch.setattr(os, "link", fail_link)

    with pytest.raises(RevisionBlobStorageError) as caught:
        store.save_revision_blob("kb-1", payload)

    assert caught.value.code == "REVISION_BLOB_PUBLISH_FAILED"
    assert str(tmp_path) not in str(caught.value)
    target = _blob_path(root, "kb-1", digest)
    assert not target.exists()
    assert list(target.parent.glob("*.tmp")) == []


def test_directory_creation_oserror_is_sanitized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FileStore(tmp_path / "raw")

    def fail_mkdir(_path: Path, *args: object, **kwargs: object) -> None:
        raise OSError(f"secret absolute path: {tmp_path}")

    monkeypatch.setattr(Path, "mkdir", fail_mkdir)

    with pytest.raises(RevisionBlobStorageError) as caught:
        store.save_revision_blob("kb-1", b"payload")

    assert caught.value.code == "REVISION_BLOB_DIRECTORY_CREATE_FAILED"
    assert str(tmp_path) not in str(caught.value)


def test_temp_creation_oserror_is_sanitized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FileStore(tmp_path / "raw")

    def fail_mkstemp(*args: object, **kwargs: object) -> tuple[int, str]:
        raise OSError(f"secret absolute path: {tmp_path}")

    monkeypatch.setattr(file_store_module.tempfile, "mkstemp", fail_mkstemp)

    with pytest.raises(RevisionBlobStorageError) as caught:
        store.save_revision_blob("kb-1", b"payload")

    assert caught.value.code == "REVISION_BLOB_TEMP_CREATE_FAILED"
    assert str(tmp_path) not in str(caught.value)


def test_temp_write_oserror_is_sanitized_and_temp_is_removed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    real_fdopen = os.fdopen

    class FailingWriter:
        def __init__(self, file_descriptor: int) -> None:
            self._stream = real_fdopen(file_descriptor, "wb")

        def __enter__(self) -> FailingWriter:
            return self

        def __exit__(self, *args: object) -> None:
            self._stream.close()

        def write(self, _data: bytes) -> int:
            raise OSError(f"secret absolute path: {tmp_path}")

        def flush(self) -> None:
            self._stream.flush()

        def fileno(self) -> int:
            return self._stream.fileno()

    monkeypatch.setattr(os, "fdopen", lambda file_descriptor, _mode: FailingWriter(file_descriptor))

    with pytest.raises(RevisionBlobStorageError) as caught:
        store.save_revision_blob("kb-1", b"payload")

    assert caught.value.code == "REVISION_BLOB_TEMP_WRITE_FAILED"
    assert str(tmp_path) not in str(caught.value)
    assert list(_revision_root(root).rglob("*.tmp")) == []


def test_fsync_oserror_is_sanitized_and_temp_is_removed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)

    def fail_fsync(_file_descriptor: int) -> None:
        raise OSError(f"secret absolute path: {tmp_path}")

    monkeypatch.setattr(os, "fsync", fail_fsync)

    with pytest.raises(RevisionBlobStorageError) as caught:
        store.save_revision_blob("kb-1", b"payload")

    assert caught.value.code == "REVISION_BLOB_TEMP_WRITE_FAILED"
    assert str(tmp_path) not in str(caught.value)
    assert list(_revision_root(root).rglob("*.tmp")) == []


def test_path_resolution_oserror_is_sanitized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FileStore(tmp_path / "raw")

    def fail_resolve(_path: Path, *args: object, **kwargs: object) -> Path:
        raise OSError(f"secret absolute path: {tmp_path}")

    with monkeypatch.context() as context:
        context.setattr(Path, "resolve", fail_resolve)
        with pytest.raises(RevisionBlobStorageError) as caught:
            store.save_revision_blob("kb-1", b"payload")

    assert caught.value.code == "REVISION_BLOB_PATH_RESOLUTION_FAILED"
    assert str(tmp_path) not in str(caught.value)


def test_temp_cleanup_oserror_is_sanitized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    real_unlink = Path.unlink

    def fail_temp_unlink(path: Path, *args: object, **kwargs: object) -> None:
        if path.suffix == ".tmp":
            raise OSError(f"secret absolute path: {tmp_path}")
        real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "unlink", fail_temp_unlink)
        with pytest.raises(RevisionBlobStorageError) as caught:
            store.save_revision_blob("kb-1", b"payload")

    assert caught.value.code == "REVISION_BLOB_TEMP_CLEANUP_FAILED"
    assert str(tmp_path) not in str(caught.value)

    recovered = store.save_revision_blob("kb-1", b"payload")

    assert recovered.path.read_bytes() == b"payload"
    assert list(_revision_root(root).rglob("*.tmp")) == []


def test_write_and_cleanup_failure_leave_no_customer_payload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    payload = b"sensitive payload must not remain in an orphan temp"
    real_unlink = Path.unlink

    def fail_fsync(_file_descriptor: int) -> None:
        raise OSError("injected fsync failure")

    def fail_temp_unlink(path: Path, *args: object, **kwargs: object) -> None:
        if path.suffix == ".tmp":
            raise OSError("injected cleanup failure")
        real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(os, "fsync", fail_fsync)
        context.setattr(Path, "unlink", fail_temp_unlink)
        with pytest.raises(RevisionBlobStorageError) as caught:
            store.save_revision_blob("kb-1", payload)

    assert caught.value.code == "REVISION_BLOB_TEMP_CLEANUP_FAILED"
    temporary_files = list(_revision_root(root).rglob(".rb-*.tmp"))
    assert len(temporary_files) == 1
    assert temporary_files[0].read_bytes() == b""
    temporary_files[0].unlink()


def test_legacy_overwrite_and_delete_do_not_touch_revision_blobs(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "raw")
    legacy_path = store.save("kb-1", "file-1", b"old", suffix=".txt")
    store.save("kb-1", "file-1", b"new", suffix=".txt")
    revision = store.save_revision_blob("kb-1", b"retained immutable revision")

    assert legacy_path.read_bytes() == b"new"
    assert store.delete("kb-1", "file-1") is True
    assert not legacy_path.exists()
    assert revision.path.exists()
    assert store.delete_kb("kb-1") == 0
    assert revision.path.exists()
    assert (
        store.read_revision_blob(
            "kb-1",
            revision.storage_ref,
            expected_content_hash=revision.content_hash,
        )
        == b"retained immutable revision"
    )


def test_legacy_path_inputs_cannot_address_revision_storage(tmp_path: Path) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    original = b"immutable source"
    revision = store.save_revision_blob("kb-1", original)
    scope_digest = hashlib.sha256(b"kb-1").hexdigest()

    with pytest.raises(ValueError):
        store.save(
            f".{root.name}_r",
            scope_digest,
            b"overwrite attempt",
            suffix=f"/{revision.content_hash}",
        )

    assert (
        store.read_revision_blob(
            "kb-1",
            revision.storage_ref,
            expected_content_hash=revision.content_hash,
        )
        == original
    )


def test_legacy_overwrite_replaces_hardlink_without_mutating_revision(tmp_path: Path) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    original = b"trusted immutable revision"
    revision = store.save_revision_blob("kb-1", original)
    legacy_target = root / "kb-legacy" / "file-1.txt"
    legacy_target.parent.mkdir(parents=True)
    os.link(revision.path, legacy_target)

    saved = store.save("kb-legacy", "file-1", b"new legacy bytes", suffix=".txt")

    assert saved.read_bytes() == b"new legacy bytes"
    assert revision.path.read_bytes() == original
    assert revision.path.stat().st_nlink == 1
    assert (
        store.read_revision_blob(
            "kb-1",
            revision.storage_ref,
            expected_content_hash=revision.content_hash,
        )
        == original
    )


def test_legacy_root_link_cannot_alias_revision_storage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    original = b"revision outside the legacy trust root"
    revision = store.save_revision_blob("kb-1", original)
    scope_digest = hashlib.sha256(b"kb-1").hexdigest()
    try:
        os.symlink(_revision_root(root), root, target_is_directory=True)
    except OSError:
        root.mkdir()
        real_lstat = os.lstat

        def reparse_lstat(path: object) -> os.stat_result | SimpleNamespace:
            if Path(path) == root:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
            return real_lstat(path)

        monkeypatch.setattr(os, "lstat", reparse_lstat)

    with pytest.raises(ValueError):
        store.save(scope_digest, revision.content_hash, b"corruption attempt")

    assert revision.path.read_bytes() == original


def test_legacy_delete_rejects_linked_kb_directory_and_preserves_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "raw"
    store = FileStore(root)
    revision = store.save_revision_blob("kb-1", b"must survive legacy delete")
    root.mkdir(parents=True, exist_ok=True)
    linked_kb = root / "kb-link"
    try:
        os.symlink(revision.path.parent, linked_kb, target_is_directory=True)
    except OSError:
        linked_kb.mkdir()
        real_lstat = os.lstat

        def reparse_lstat(path: object) -> os.stat_result | SimpleNamespace:
            if Path(path) == linked_kb:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
            return real_lstat(path)

        monkeypatch.setattr(os, "lstat", reparse_lstat)

    with pytest.raises(ValueError):
        store.delete_kb("kb-link")

    assert revision.path.read_bytes() == b"must survive legacy delete"
