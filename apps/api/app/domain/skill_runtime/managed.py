"""Legacy Office history types kept for wire and stored-message compatibility."""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractModel

SkillRunStatus = Literal[
    "queued", "running", "verifying", "succeeded", "failed", "cancelling", "cancelled", "timed_out"
]


class ManagedSkillArtifactV1(ContractModel):
    artifact_id: str = Field(min_length=1, max_length=256)
    filename: str = Field(min_length=1, max_length=256)
    media_type: str = Field(min_length=1, max_length=128)
    size_bytes: int = Field(ge=1, le=50 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verified_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _safe_name(self):
        if any(c in self.filename for c in ("/", "\\", ":", "\0", "\r", "\n")) or self.filename in {
            ".",
            "..",
        }:
            raise ValueError("artifact filename cannot contain a path")
        return self
