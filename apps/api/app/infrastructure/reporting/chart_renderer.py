"""Offline static chart rendering from normalized frozen chart specifications."""

from __future__ import annotations

import base64
import io
import math
import re
from decimal import Decimal, InvalidOperation
from typing import Literal
from threading import RLock
from xml.etree import ElementTree

import matplotlib

from app.domain.reporting.chart_spec import NormalizedChartSpec

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402


_MATPLOTLIB_SVG_DOCTYPE_RE = re.compile(
    rb'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1\.1//EN"\s+'
    rb'"http://www\.w3\.org/Graphics/SVG/1\.1/DTD/svg11\.dtd">\s*'
)
_PLOT_LOCK = RLock()  # Matplotlib rc_context and pyplot state are process-global.


class ChartRenderError(ValueError):
    pass


class ChartRenderer:
    def render_data_uri(self, spec: NormalizedChartSpec) -> str:
        svg = self.render_svg(spec)
        encoded = base64.b64encode(svg).decode("ascii")
        return f"data:image/svg+xml;base64,{encoded}"

    def render_svg(self, spec: NormalizedChartSpec) -> bytes:
        svg = _remove_known_matplotlib_doctype(self._render_figure(spec, "svg"))
        return _sanitize_svg(svg)

    def render_png_data_uri(self, spec: NormalizedChartSpec) -> str:
        png = self.render_png(spec)
        encoded = base64.b64encode(png).decode("ascii")
        return f"data:image/png;base64,{encoded}"

    def render_png(self, spec: NormalizedChartSpec) -> bytes:
        png = self._render_figure(spec, "png")
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ChartRenderError("chart renderer did not produce PNG")
        return png

    def _render_figure(
        self,
        spec: NormalizedChartSpec,
        image_format: Literal["svg", "png"],
    ) -> bytes:
        if spec.chart_type == "table" or not spec.labels or not spec.series:
            raise ChartRenderError("chart has no renderable frozen series")

        with (
            _PLOT_LOCK,
            matplotlib.rc_context(
                {
                    "font.family": _available_font_family(),
                    "axes.unicode_minus": False,
                    "svg.hashsalt": "enterprise-rag-report-v1",
                    "axes.prop_cycle": plt.cycler(
                        color=["#5a6f8d", "#8f9ead", "#b3a392", "#74818e", "#c4cbd3"]
                    ),
                }
            ),
        ):
            figure, axis = plt.subplots(figsize=(9.2, 4.6), dpi=120)
            figure.patch.set_facecolor("#ffffff")
            axis.set_facecolor("#ffffff")
            try:
                self._draw(axis, spec)
                axis.set_title(spec.title, loc="left", fontsize=13, fontweight="bold", pad=14)
                if spec.x_axis_label:
                    axis.set_xlabel(spec.x_axis_label)
                if spec.y_axis_label:
                    axis.set_ylabel(spec.y_axis_label)
                figure.tight_layout()
                buffer = io.BytesIO()
                figure.savefig(
                    buffer,
                    format=image_format,
                    bbox_inches="tight",
                    metadata=(
                        {"Date": None, "Creator": "enterprise-rag-v2"}
                        if image_format == "svg"
                        else {"Software": "enterprise-rag-v2"}
                    ),
                )
            finally:
                plt.close(figure)
        return buffer.getvalue()

    def _draw(self, axis, spec: NormalizedChartSpec) -> None:
        if spec.chart_type == "line":
            positions = list(range(len(spec.labels)))
            for series in spec.series:
                axis.plot(
                    positions,
                    _display_numbers(series.decimal_values),
                    marker="o",
                    linewidth=2.2,
                    markersize=5,
                    label=series.name,
                )
            axis.grid(axis="y", color="#e0e1e3", linewidth=0.8)
            axis.legend(frameon=False, loc="best")
            axis.set_xticks(positions, spec.labels, rotation=25, ha="right")
            return

        if spec.chart_type == "bar":
            width = 0.72 / max(len(spec.series), 1)
            positions = list(range(len(spec.labels)))
            for index, series in enumerate(spec.series):
                offset = (index - (len(spec.series) - 1) / 2) * width
                axis.bar(
                    [position + offset for position in positions],
                    _display_numbers(series.decimal_values),
                    width=width,
                    label=series.name,
                    color="#2f6d55" if index == 0 else "#7aa38f",
                )
            axis.set_xticks(positions, spec.labels, rotation=25, ha="right")
            axis.grid(axis="y", color="#dce4df", linewidth=0.8)
            if len(spec.series) > 1:
                axis.legend(frameon=False, loc="best")
            return

        if spec.chart_type == "pie":
            if len(spec.labels) > 8:
                raise ChartRenderError("pie chart category count exceeds limit")
            values = _display_numbers(spec.series[0].decimal_values)
            if not any(value > 0 for value in values if not math.isnan(value)):
                raise ChartRenderError("pie chart has no positive values")
            axis.pie(
                values,
                labels=spec.labels,
                autopct="%1.1f%%",
                startangle=90,
                textprops={"fontsize": 9},
            )
            axis.axis("equal")
            return

        raise ChartRenderError(f"unsupported chart type: {spec.chart_type}")


def _display_numbers(values: list[str]) -> list[float]:
    result: list[float] = []
    for value in values:
        try:
            result.append(float(Decimal(value)))
        except (InvalidOperation, ValueError):
            result.append(math.nan)
    return result


def _available_font_family() -> str:
    installed = {font.name for font in font_manager.fontManager.ttflist}
    for family in ("Microsoft YaHei", "Noto Sans SC", "SimHei", "DejaVu Sans"):
        if family in installed:
            return family
    return "DejaVu Sans"


def _remove_known_matplotlib_doctype(svg: bytes) -> bytes:
    sanitized, count = _MATPLOTLIB_SVG_DOCTYPE_RE.subn(b"", svg, count=1)
    if b"<!DOCTYPE" in sanitized.upper() or count != 1:
        raise ChartRenderError("unexpected SVG document declaration")
    return sanitized


def _sanitize_svg(svg: bytes) -> bytes:
    if b"<!DOCTYPE" in svg.upper() or b"<!ENTITY" in svg.upper():
        raise ChartRenderError("unsafe SVG document declaration")
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as exc:
        raise ChartRenderError("invalid SVG output") from exc
    if not root.tag.endswith("svg"):
        raise ChartRenderError("chart renderer did not produce SVG")
    forbidden_tags = {"script", "foreignObject", "iframe", "object", "embed"}
    for element in root.iter():
        local_name = element.tag.rsplit("}", 1)[-1]
        if local_name in forbidden_tags:
            raise ChartRenderError("unsafe SVG element")
        for name, value in element.attrib.items():
            attribute = name.rsplit("}", 1)[-1].lower()
            lowered = value.strip().lower()
            if attribute.startswith("on"):
                raise ChartRenderError("unsafe SVG event attribute")
            if attribute in {"href", "src"} and lowered and not lowered.startswith("#"):
                raise ChartRenderError("external SVG resource is forbidden")
            if "url(" in lowered and "url(#" not in lowered:
                raise ChartRenderError("external SVG URL is forbidden")
    # ElementTree's default parser drops comments. Matplotlib records source
    # labels in comments, so reserializing avoids carrying untrusted label text
    # that is not needed for the static chart.
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
