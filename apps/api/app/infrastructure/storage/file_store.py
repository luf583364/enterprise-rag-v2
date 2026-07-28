"""Local raw-file storage (P2 dispatch item 2).

Stores uploaded bytes under `data/raw_documents/<kb_id>/<file_id><ext>`. Writes
are idempotent: the same file_id overwrites in place, so re-uploading or
replaying ingestion never scatters duplicates. Raw files are the migrated
*source of truth*; everything derived (chunks/vectors/table-facts) is rebuilt
from them (iron law #8)."""

from __future__ import annotations

import json
from pathlib import Path

_DEFAULT_ROOT = Path(__file__).resolve().parents[5] / "data" / "raw_documents"


class FileStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self._root = Path(root) if root else _DEFAULT_ROOT
        self._state_path = self._root.parent / f".{self._root.name}_file_state.json"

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

    def path_for_file(self, kb_id: str, file_id: str) -> Path | None:
        kb_dir = self._root / _safe_component(kb_id)
        safe_file_id = _safe_component(file_id)
        if not kb_dir.exists():
            return None
        matches = sorted(kb_dir.glob(f"{safe_file_id}*"))
        for match in matches:
            if match.is_file() and match.stem == safe_file_id:
                return _ensure_inside(match, self._root)
        return None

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

    def delete_kb(self, kb_id: str) -> int:
        kb_dir = self._root / _safe_component(kb_id)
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
    value = str(value or "").strip()
    if not value or value in {".", ".."} or Path(value).name != value:
        raise ValueError("unsafe storage key")
    if any(char in value for char in "*?[]"):
        raise ValueError("unsafe storage key")
    return value


def _state_key(kb_id: str, file_id: str) -> str:
    return f"{_safe_component(kb_id)}/{_safe_component(file_id)}"


def _ensure_inside(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    root_resolved = root.resolve()
    if root_resolved not in resolved.parents and resolved != root_resolved:
        raise ValueError("storage path escaped root")
    return resolved
