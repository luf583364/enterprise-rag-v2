"""Input-only budget; never tokenizes with an unrelated embedding model."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class EmbeddingInputBudget:
    max_bytes: int

    def fits(self, text: str) -> bool:
        return len(text.encode("utf-8")) <= self.max_bytes

    def prefix_length(self, text: str, *, context: str = "") -> int:
        remaining = self.max_bytes - len(context.encode("utf-8"))
        if remaining <= 0:
            return 0
        return len(text.encode("utf-8")[:remaining].decode("utf-8", errors="ignore"))


def zhipu_input_budget(
    model_id: str, context_tokens: int | None = None
) -> EmbeddingInputBudget | None:
    limit = {"embedding-2": 512, "embedding-3": 3072}.get(model_id)
    if limit is None:
        return None
    if context_tokens is not None:
        limit = min(limit, context_tokens)
    # shortcut: conservative UTF-8 allowance, not exact tokens; replace when an
    # official Embedding tokenizer is available. Reserve 32 units for framing.
    return EmbeddingInputBudget(max(0, limit - 32))


def split_embedding_text(
    text: str, budget: EmbeddingInputBudget, *, context: str = ""
) -> list[str]:
    """Pack complete sentences where possible, retaining all original characters."""
    parts = []
    while text:
        length = budget.prefix_length(text, context=context)
        if not length:
            raise ValueError("EMBEDDING_CONTEXT_TOO_LARGE: context leaves no room for content")
        if length < len(text):
            boundaries = list(re.finditer(r"[。！？!?\n]|(?<!\d)\.(?=\s|$)", text[:length]))
            if boundaries and boundaries[-1].end() >= length // 2:
                length = boundaries[-1].end()
        parts.append(context + text[:length])
        text = text[length:]
    return parts
