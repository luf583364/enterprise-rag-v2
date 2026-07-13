"""Shared Batch 2 time-period contracts; period resolution lands in Batch 5."""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Literal

from pydantic import BaseModel, model_validator

ANALYTICS_TIMEZONE = "Asia/Shanghai"


class TimeRange(BaseModel):
    period_type: Literal["day", "week", "month", "quarter", "half_year", "year", "custom"]
    start: date
    end: date
    timezone: Literal["Asia/Shanghai"] = ANALYTICS_TIMEZONE

    @model_validator(mode="after")
    def _validate_range(self) -> "TimeRange":
        if self.end < self.start:
            raise ValueError("time range end must not precede start")
        return self


class ComparisonType(str, Enum):
    none = "none"
    previous_period = "previous_period"
    yoy = "yoy"
    mom = "mom"
