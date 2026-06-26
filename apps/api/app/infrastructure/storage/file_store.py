"""Local raw-file storage (P2 dispatch item 2).

Stores uploaded bytes under `data/raw_documents/<kb_id>/<file_id><ext>`. Writes
are idempotent: the same file_id overwrites in place, so re-uploading or
replaying ingestion never scatters duplicates. Raw files are the migrated
*source of truth*; everything derived (chunks/vectors/table-facts) is rebuilt
from them (iron law #8)."""

from __future__ import annotations

from pathlib import Path

_DEFAULT_ROOT = Path(__file__).resolve().parents[5] / "data" / "raw_documents"


class FileStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self._root = Path(root) if root else _DEFAULT_ROOT

    def save(self, kb_id: str, file_id: str, data: bytes, *, suffix: str = "") -> Path:
        target_dir = self._root / kb_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{file_id}{suffix}"
        target.write_bytes(data)
        return target

    def path_for(self, kb_id: str, file_id: str, *, suffix: str = "") -> Path:
        return self._root / kb_id / f"{file_id}{suffix}"

    def exists(self, kb_id: str, file_id: str, *, suffix: str = "") -> bool:
        return self.path_for(kb_id, file_id, suffix=suffix).exists()
