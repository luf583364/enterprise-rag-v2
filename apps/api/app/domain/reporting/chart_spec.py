"""Renderer-neutral chart contracts derived only from frozen report data."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class NormalizedChartSeries(BaseModel):
    name: str
    decimal_values: list[str] = Field(default_factory=list)
    display_values: list[str] = Field(default_factory=list)


class NormalizedChartSpec(BaseModel):
    chart_id: str
    title: str
    chart_type: Literal["line", "bar", "pie", "table"]
    labels: list[str] = Field(default_factory=list)
    series: list[NormalizedChartSeries] = Field(default_factory=list)
    unit: str | None = None
    x_axis_label: str | None = None
    y_axis_label: str | None = None
    render_warning: str | None = None
