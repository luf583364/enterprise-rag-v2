"""Private filesystem store for actor/session-bound temporary chat attachments."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict
from pathlib import Path

from app.domain.context.chat_attachment import (
    ChatAttachmentNotFound,
    ChatAttachmentRecord,
)

_DEFAULT_ROOT = Path(__file__).resolve().parents[5] / "data" / "chat_attachments"
_REF_RE = re.compile(r"^att_[0-9a-f]{32}$")


class FileChatAttachmentStore:
    """Stores payload and extracted text outside all answer-facing DTOs."""

    def __init__(self, root: Path | str | None = None) -> None:
        self._root = (Path(root) if root is not None else _DEFAULT_ROOT).resolve(strict=False)

    def save(
        self,
        record: ChatAttachmentRecord,
        *,
        original: bytes,
        suffix: str,
        extracted_text: str,
    ) -> None:
        directory = self._directory(record.attachment_ref)
        directory.mkdir(parents=True, exist_ok=False)
        try:
            _atomic_write(directory / f"original{suffix}", original)
            _atomic_write(directory / "content.txt", extracted_text.encode("utf-8"))
            _atomic_write(
                directory / "metadata.json",
                json.dumps(
                    asdict(record),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8"),
            )
        except Exception:
            for item in directory.iterdir():
                if item.is_file():
                    item.unlink(missing_ok=True)
            directory.rmdir()
            raise

    def read_owned(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, str]:
        try:
            directory = self._directory(attachment_ref)
            payload = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
            record = ChatAttachmentRecord(**payload)
            if record.actor_id != actor_id or record.session_id != session_id:
                raise ChatAttachmentNotFound(attachment_ref)
            text = (directory / "content.txt").read_text(encoding="utf-8")
        except ChatAttachmentNotFound:
            raise
        except (FileNotFoundError, OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ChatAttachmentNotFound(attachment_ref) from exc
        return record, text

    def _directory(self, attachment_ref: str) -> Path:
        if _REF_RE.fullmatch(str(attachment_ref or "")) is None:
            raise ChatAttachmentNotFound(str(attachment_ref or ""))
        candidate = (self._root / attachment_ref).resolve(strict=False)
        if self._root not in candidate.parents:
            raise ChatAttachmentNotFound(attachment_ref)
        return candidate


def _atomic_write(path: Path, data: bytes) -> None:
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
