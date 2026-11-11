"""Atomic local objects; no ownership decisions or answer-facing paths."""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
from pathlib import Path

from app.domain.context.chat_attachment import ChatAttachmentNotFound

_REF = re.compile(r"att_[0-9a-f]{32}\Z")
_NAMES = {"metadata.json", "content.txt", "analysis_manifest.json", "retrieval_index.json"}
_NAMES.update(
    f"original{s}"
    for s in (".png", ".jpg", ".jpeg", ".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv")
)
DEFAULT_ROOT = Path(__file__).resolve().parents[5] / "data" / "chat_attachments"


def _reject_link(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ChatAttachmentNotFound("attachment path rejected")


class FileAttachmentBlobStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root or DEFAULT_ROOT).absolute()
        self._check_root()

    def _check_root(self) -> None:
        for path in (*reversed(self.root.parents), self.root):
            _reject_link(path)

    def directory(self, ref: str) -> Path:
        self._check_root()
        if not _REF.fullmatch(ref):
            raise ChatAttachmentNotFound("attachment not found")
        path = self.root / ref
        _reject_link(path)
        if path.resolve(strict=False).parent != self.root.resolve(strict=False):
            raise ChatAttachmentNotFound("attachment path rejected")
        return path

    def _path(self, ref: str, name: str) -> Path:
        if name not in _NAMES:
            raise ChatAttachmentNotFound("attachment object rejected")
        path = self.directory(ref) / name
        _reject_link(path)
        return path

    def create(self, ref: str) -> None:
        self.directory(ref).mkdir(parents=True, exist_ok=False)

    def read(self, ref: str, name: str) -> bytes:
        return self._path(ref, name).read_bytes()

    def write(self, ref: str, name: str, data: bytes) -> None:
        atomic_write(self._path(ref, name), data)

    def delete(self, ref: str) -> None:
        directory = self.directory(ref)
        if not directory.exists():
            return
        # Attachment bundles are flat: refuse unexpected subtrees and reparse points.
        for child in directory.iterdir():
            _reject_link(child)
            if not child.is_file():
                raise ChatAttachmentNotFound("attachment subtree rejected")
        shutil.rmtree(directory)

    def refs(self) -> list[str]:
        self._check_root()
        if not self.root.exists():
            return []
        return sorted(p.name for p in self.root.iterdir() if _REF.fullmatch(p.name))


class FileAttachmentIndexStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self._objects = FileAttachmentBlobStore(root)

    def read(self, ref: str) -> bytes:
        return self._objects.read(ref, "retrieval_index.json")

    def write(self, ref: str, data: bytes) -> None:
        self._objects.write(ref, "retrieval_index.json", data)

    def delete(self, ref: str) -> None:
        self._objects._path(ref, "retrieval_index.json").unlink(missing_ok=True)


def atomic_write(path: Path, data: bytes) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=".attachment-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
