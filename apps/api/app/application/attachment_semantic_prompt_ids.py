"""Private model-prompt references; governed Evidence IDs never leave their DTOs."""

from collections.abc import Iterable
from itertools import count
import re

from app.domain.context.attachment_analysis import CHUNKER_VERSION
from app.domain.evidence.candidates import AttachmentChunkSupportContentV1


def structural_chunk_ordinal(content: AttachmentChunkSupportContentV1) -> int | None:
    """Only the current structural chunker's bound ID defines source order."""
    if content.chunker_version != CHUNKER_VERSION:
        return None
    match = re.fullmatch(
        re.escape(content.attachment_ref) + r":chunk:([1-9][0-9]*):[0-9a-f]{16}",
        content.chunk_id,
    )
    return int(match[1]) if match else None


class EvidencePromptScopeError(ValueError):
    pass


class EvidencePromptIds:
    """One stable numbering per proposal, restricted to each call's supplied group."""

    def __init__(self, evidence_ids: Iterable[str]) -> None:
        canonical = dict.fromkeys(evidence_ids)
        aliases = (f"E{index}" for index in count(1) if f"E{index}" not in canonical)
        self._encoded = {value: next(aliases) for value in canonical}
        self._decoded = {alias: value for value, alias in self._encoded.items()}

    def encode(self, evidence_id: str) -> str:
        return self._encoded[evidence_id]

    def restore(self, values: Iterable[str], *, allowed: set[str]) -> tuple[str, ...]:
        restored = []
        for value in values:
            # Existing completion implementations may return canonical IDs;
            # either spelling must name an exact member of this call's group.
            canonical = value if value in self._encoded else self._decoded.get(value)
            if canonical is None or canonical not in allowed:
                raise EvidencePromptScopeError("model reference outside supplied Evidence")
            if canonical in restored:
                raise ValueError("model references duplicate the same Evidence")
            restored.append(canonical)
        return tuple(restored)
