"""Narrow model-completion boundary owned by attachment Analysis.

The port deliberately carries prompt text and bounded call controls only.  It
does not expose retrieval DTOs, attachment stores, tools, provider clients, or
model-specific response objects to the Analysis implementation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable


AttachmentSemanticOperation = Literal[
    "proposal_map",
    "proposal_reduce",
    "proposal_retry",
    "proposal_repair",
    "verification_map",
    "verification_reduce",
    "verification_repair",
    "targeted_answer",
]


@dataclass(frozen=True)
class AttachmentSemanticCompletionRequest:
    operation: AttachmentSemanticOperation
    prompt: str
    max_output_tokens: int
    timeout_ms: int

    def __post_init__(self) -> None:
        if not self.prompt.strip():
            raise ValueError("attachment semantic completion prompt is required")
        if self.max_output_tokens < 1:
            raise ValueError("attachment semantic completion output budget must be positive")
        if self.timeout_ms < 1:
            raise ValueError("attachment semantic completion timeout must be positive")


@runtime_checkable
class AttachmentSemanticCompletionPort(Protocol):
    provider_id: str
    provider_version: str

    def complete(self, request: AttachmentSemanticCompletionRequest) -> str: ...


__all__ = [
    "AttachmentSemanticCompletionPort",
    "AttachmentSemanticCompletionRequest",
    "AttachmentSemanticOperation",
]
