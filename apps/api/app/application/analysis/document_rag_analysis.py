"""Framework-neutral failure contract for document RAG Analysis."""

from __future__ import annotations


class DocumentRagAnalysisUnavailable(RuntimeError):
    def __init__(self, reason_codes: tuple[str, ...]) -> None:
        self.reason_codes = tuple(dict.fromkeys(reason_codes))
        super().__init__(",".join(self.reason_codes) or "Document RAG Analysis unavailable")
