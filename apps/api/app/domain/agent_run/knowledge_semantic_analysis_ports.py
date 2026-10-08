"""Bounded completion port owned by knowledge Analysis; no tools or memory."""

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class KnowledgeSemanticCompletionRequest:
    operation: Literal["knowledge_answer", "knowledge_verify"]
    prompt: str
    max_output_tokens: int
    timeout_ms: int

    def __post_init__(self) -> None:
        if not self.prompt.strip() or min(self.max_output_tokens, self.timeout_ms) < 1:
            raise ValueError("knowledge completion requires a prompt and positive budgets")


class KnowledgeSemanticCompletionPort(Protocol):
    provider_id: str
    provider_version: str

    def complete(self, request: KnowledgeSemanticCompletionRequest) -> str: ...
