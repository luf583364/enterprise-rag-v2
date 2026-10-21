"""Payload-safe failures for ordinary retrieval execution problems."""

from __future__ import annotations


class RetrievalOperationalError(RuntimeError):
    """An allowlisted non-security failure for one pinned retrieval target.

    Callers may omit this target and continue with other authorized targets.
    Snapshot, authorization, artifact-binding, lineage, and unknown failures
    must never be converted to this type.
    """

    CODES = frozenset(
        {
            "RETRIEVAL_BACKEND_UNAVAILABLE",
            "RETRIEVAL_READ_FAILURE",
            "RETRIEVAL_TIMEOUT",
        }
    )
    RETRYABLE_CODES = CODES - {"RETRIEVAL_READ_FAILURE"}

    def __init__(self, code: str) -> None:
        if code not in self.CODES:
            raise ValueError("unknown retrieval operational error code")
        self.code = code
        super().__init__(code)
