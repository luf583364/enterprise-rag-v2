"""Export adapter protocol and default-off NullAdapter.

External export remains unimplemented. Adapters may only receive projector
output (already classified/redacted/HMAC'd), never raw records.
"""

from __future__ import annotations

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
