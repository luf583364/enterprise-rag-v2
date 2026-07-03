"""P11-2: export adapter seam (NullAdapter WORKING; FileAdapter is the
skeleton Codex implements).

Platform-agnostic on purpose: the owner has not picked an external
observability platform yet (platform doc §6.4) — FileAdapter (JSONL to a
configured directory) is the landing format until then, and the protocol is
what a LangSmith/Phoenix/OTel adapter would implement later. Adapters only
ever see projector OUTPUT (already classified/redacted/HMAC'd) — an adapter
must never receive a raw record.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ExportAdapter(Protocol):
    def emit(self, batch: list[dict[str, Any]]) -> None: ...

    def health(self) -> dict[str, Any]: ...


class NullAdapter:
    """Default: exports configured off. Accepts and discards batches so the
    drain path needs no special-casing."""

    def emit(self, batch: list[dict[str, Any]]) -> None:
        return None

    def health(self) -> dict[str, Any]:
        return {"adapter": "null", "last_emit_at": None, "failure_count": 0}


class FileAdapter:
    def __init__(self, out_dir: str | Path) -> None:
        self._out_dir = Path(out_dir)

    def emit(self, batch: list[dict[str, Any]]) -> None:
        """Append each record as one JSON line to
        {out_dir}/trace_export.jsonl (mkdir parents, utf-8, ensure_ascii
        False). Raise on I/O failure — the outbox drain marks the row failed
        and retries; a swallowed error here would silently lose the
        must-not-lose export class (iron law #9)."""
        raise NotImplementedError("P11-2 Codex")

    def health(self) -> dict[str, Any]:
        """{"adapter": "file", "last_emit_at": ISO|None, "failure_count": n}
        tracked in-process (this is a health pill, not an audit record)."""
        raise NotImplementedError("P11-2 Codex")
