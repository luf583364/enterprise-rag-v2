from __future__ import annotations

from pydantic import BaseModel, Field


class AnalysisShadowPurgeResponse(BaseModel):
    deleted: int = Field(ge=0)

