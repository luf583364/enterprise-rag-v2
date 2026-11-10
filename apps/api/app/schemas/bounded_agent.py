"""Public task summary: no source text, input snapshots or internal checkpoints."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class BoundedAgentRunViewV1(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["bounded-chat-run.v1"] = "bounded-chat-run.v1"
    run_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    session_id: str
    request_id: str | None = None
    status: Literal[
        "accepted", "running", "recovering", "interrupted", "completed", "failed", "cancelled"
    ]
    created_at: float
    updated_at: float
    deadline: float | None
    attempt: int = Field(ge=0)
    model_calls: int = Field(ge=0)
    sequence: int = Field(ge=0)
    file_count: int = Field(ge=0)
    error: str | None = None
