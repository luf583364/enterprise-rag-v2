"""Deterministic rendering for flattened performance-indicator tables.

PDF text extraction commonly flattens merged cells into one model block.  A
free-form generator can then drop a shared column or copy only the few rows
that happened to arrive from another source.  This module recognizes the
published table schema, isolates the requested model block, validates every
shared metric, and renders all strand rows without asking the model to rebuild
the table.

The parser is deliberately fail-closed: evidence that lacks a required header,
target model, shared metric, or row shape is left to the normal answer path.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.domain.retrieval.identifiers import extract_identifiers, normalize_identifier
from app.domain.table_facts.normalize import normalize_text, split_header_name_and_unit

_PERFORMANCE_QUERY_RE = re.compile(r"(性能指标|性能参数|技术指标|力学性能|理化性能)")
_REQUIRED_HEADERS = (
    "丝束规格",
    "线密度",
    "拉伸强度",
    "拉伸弹性模量",
    "断裂伸长率",
    "密度",
    "含碳量",
)
_TABLE_TITLE_RE = re.compile(
    r"^[ \t]*表\s*(?P<number>\d+)[ \t]*"
    r"(?:[（(][ \t]*续[ \t]*[）)]|性能指标)[ \t]*$",
    re.MULTILINE,
)
_MODEL_LINE_RE = re.compile(
    r"(?mi)^[ \t]*(?P<model>[A-Z]{1,6}[A-Z0-9-]*\d[A-Z0-9-]*)[ \t]*$"
)
_STRAND_PAIR_RE = re.compile(
    r"(?m)^[ \t]*(?P<spec>\d+[ \t]*K)[ \t]*\r?\n"
    r"[ \t]*(?P<linear>\d+(?:\.\d+)?[ \t]*±[ \t]*\d+(?:\.\d+)?)[ \t]*$"
)
_SHARED_RANGES_RE = re.compile(
    r"(?P<strength_low>\d{4})[~～](?P<strength_lt><?)(?P<strength_high>\d{4})"
    r"(?P<modulus_low>\d{2,3})[~～](?P<modulus_lt><?)(?P<modulus_high>\d{2,3})"
)
_THRESHOLD_RE = re.compile(r"(?:≥|>=)\d+(?:\.\d+)?")
_PLUS_MINUS_RE = re.compile(r"\d+(?:\.\d+)?±\d+(?:\.\d+)?")
_REQUIREMENT_RE = re.compile(
    r"5\.3\.(?P<section>[124])[ \t]*(?P<body>.*?)(?=5\.3\.\d|表\s*2)",
    re.DOTALL,
)
_STRUCTURED_ROW_RE = re.compile(r"(?m)^row:\s*(?P<row>.+)$")
_STRUCTURED_TITLE_RE = re.compile(r"(?m)^table_title:\s*(?P<title>.+)$")
_FIELD_ALIASES = {
    "model": {"力学性能分类", "型号", "产品型号", "牌号"},
    "strand_spec": {"丝束规格", "规格"},
    "linear_density": {"线密度"},
    "tensile_strength": {"拉伸强度"},
    "tensile_modulus": {"拉伸弹性模量", "弹性模量"},
    "elongation": {"断裂伸长率", "伸长率"},
    "density": {"密度"},
    "carbon_content": {"含碳量"},
}


@dataclass(frozen=True)
class PerformanceRow:
    strand_spec: str
    linear_density: str


@dataclass(frozen=True)
class PerformanceMatrix:
    table_label: str
    model: str
    tensile_strength: str
    tensile_modulus: str
    elongation: str
    density: str
    carbon_content: str
    rows: tuple[PerformanceRow, ...]
    other_requirements: tuple[str, ...] = ()


def render_performance_indicator_answer(query: str, items: Iterable[Any]) -> str | None:
    """Render complete single-model or multi-model performance matrices.

    Returning ``None`` is intentional and means the existing generation path
    should remain in control.
    """

    if not is_performance_indicator_query(query):
        return None
    targets = _target_identifiers(query)
    if not targets:
        return None
    materialized = tuple(items)
    matrices: list[PerformanceMatrix] = []
    for target in targets:
        matrix = _parse_structured_matrix(materialized, target)
        if matrix is None:
            for item in materialized:
                text = str(getattr(item, "text", "") or "")
                matrix = _parse_matrix(text, target)
                if matrix is not None:
                    break
        # A comparison is only safe when every requested target is covered.
        # Returning a partial first-target table would falsely satisfy the turn.
        if matrix is None:
            return None
        matrices.append(matrix)
    if len(matrices) == 1:
        return _render_matrix(matrices[0])
    return _render_comparison(tuple(matrices))


def is_performance_indicator_query(query: str) -> bool:
    """Return whether the specialized fail-closed renderer owns this query."""

    return bool(_PERFORMANCE_QUERY_RE.search(query))


def _parse_structured_matrix(items: tuple[Any, ...], target: str) -> PerformanceMatrix | None:
    parsed_rows: list[dict[str, str]] = []
    table_labels: list[str] = []
    for item in items:
        text = str(getattr(item, "text", "") or "")
        row_match = _STRUCTURED_ROW_RE.search(text)
        if row_match is None:
            continue
        row = _parse_structured_row(row_match.group("row"))
        if normalize_identifier(row.get("model", "")) != target:
            continue
        if not all(row.get(field) for field in _FIELD_ALIASES):
            continue
        parsed_rows.append(row)
        title_match = _STRUCTURED_TITLE_RE.search(text)
        if title_match:
            title = normalize_text(title_match.group("title"))
            if title and title not in table_labels:
                table_labels.append(title)
    if not parsed_rows:
        return None

    shared_fields = (
        "tensile_strength",
        "tensile_modulus",
        "elongation",
        "density",
        "carbon_content",
    )
    signatures = {
        tuple(_normalize_measure(row[field]) for field in shared_fields)
        for row in parsed_rows
    }
    if len(signatures) != 1:
        return None
    signature = next(iter(signatures))

    rows_by_spec: dict[str, PerformanceRow] = {}
    for row in parsed_rows:
        spec = _normalize_measure(row["strand_spec"]).upper()
        rows_by_spec.setdefault(
            spec,
            PerformanceRow(
                strand_spec=spec,
                linear_density=_normalize_measure(row["linear_density"]),
            ),
        )
    ordered_rows = tuple(sorted(rows_by_spec.values(), key=_strand_sort_key))
    if not ordered_rows:
        return None
    label = next((title for title in table_labels if "表" in title), "结构化性能表")
    return PerformanceMatrix(
        table_label=label,
        model=normalize_text(parsed_rows[0]["model"]).upper(),
        tensile_strength=signature[0],
        tensile_modulus=signature[1],
        elongation=_normalize_threshold(signature[2]),
        density=signature[3],
        carbon_content=_normalize_threshold(signature[4]),
        rows=ordered_rows,
    )


def _parse_structured_row(payload: str) -> dict[str, str]:
    row: dict[str, str] = {}
    for part in payload.split(";"):
        key, separator, value = part.partition("=")
        if not separator:
            continue
        field = _canonical_field(key)
        normalized_value = normalize_text(value)
        if field and normalized_value:
            row[field] = normalized_value
    return row


def _canonical_field(header: str) -> str | None:
    name, _unit = split_header_name_and_unit(header)
    compact = re.sub(r"\s+", "", name)
    for field, aliases in _FIELD_ALIASES.items():
        if compact in aliases:
            return field
    return None


def _normalize_measure(value: str) -> str:
    return re.sub(r"\s+", "", normalize_text(value)).replace("～", "~").replace("＜", "<")


def _strand_sort_key(row: PerformanceRow) -> tuple[int, str]:
    match = re.match(r"(?i)^(\d+(?:\.\d+)?)K$", row.strand_spec)
    if match is None:
        return (10**9, row.strand_spec)
    return (int(float(match.group(1)) * 1000), row.strand_spec)


def _target_identifiers(query: str) -> tuple[str, ...]:
    return tuple(
        identifier
        for identifier in extract_identifiers(query)
        if not identifier.startswith("GBT") and not re.fullmatch(r"\d+K", identifier)
    )


def _parse_matrix(text: str, target: str) -> PerformanceMatrix | None:
    model_matches = list(_MODEL_LINE_RE.finditer(text))
    target_position = next(
        (
            index
            for index, match in enumerate(model_matches)
            if normalize_identifier(match.group("model")) == target
        ),
        None,
    )
    if target_position is None:
        return None
    target_match = model_matches[target_position]
    table_title = next(
        (
            match
            for match in reversed(list(_TABLE_TITLE_RE.finditer(text)))
            if match.start() < target_match.start()
        ),
        None,
    )
    if table_title is None:
        return None
    first_table_model = _MODEL_LINE_RE.search(text, table_title.end())
    if first_table_model is None or first_table_model.start() > target_match.start():
        return None
    header_text = re.sub(
        r"\s+", "", text[table_title.start() : first_table_model.start()]
    )
    if not all(header in header_text for header in _REQUIRED_HEADERS):
        return None
    block_end = (
        model_matches[target_position + 1].start()
        if target_position + 1 < len(model_matches)
        else len(text)
    )
    block = text[target_match.end() : block_end]
    strand_matches = list(_STRAND_PAIR_RE.finditer(block))
    if not strand_matches:
        return None

    shared_text = block[: strand_matches[0].start()]
    compact_shared_text = re.sub(r"\s+", "", shared_text)
    ranges = _SHARED_RANGES_RE.search(compact_shared_text)
    thresholds = _THRESHOLD_RE.findall(shared_text)
    density = _PLUS_MINUS_RE.search(shared_text)
    if ranges is None or len(thresholds) < 2 or density is None:
        return None

    rows = tuple(
        PerformanceRow(
            strand_spec=re.sub(r"\s+", "", match.group("spec")).upper(),
            linear_density=re.sub(r"\s+", "", match.group("linear")),
        )
        for match in strand_matches
    )
    return PerformanceMatrix(
        table_label=f"表{table_title.group('number')}",
        model=target_match.group("model").upper(),
        tensile_strength=_format_range(ranges, "strength"),
        tensile_modulus=_format_range(ranges, "modulus"),
        elongation=_normalize_threshold(thresholds[0]),
        density=density.group(0),
        carbon_content=_normalize_threshold(thresholds[1]),
        rows=rows,
        other_requirements=_extract_requirements(text),
    )


def _format_range(match: re.Match[str], prefix: str) -> str:
    marker = "<" if match.group(f"{prefix}_lt") else ""
    return f"{match.group(f'{prefix}_low')}~{marker}{match.group(f'{prefix}_high')}"


def _normalize_threshold(value: str) -> str:
    return value.replace(">=", "≥")


def _extract_requirements(text: str) -> tuple[str, ...]:
    requirements: list[str] = []
    for match in _REQUIREMENT_RE.finditer(text):
        body = re.sub(r"\s+", "", match.group("body")).strip("。；; ")
        if body:
            requirements.append(body)
    return tuple(requirements)


def _render_matrix(matrix: PerformanceMatrix) -> str:
    lines = [
        f"根据知识库{matrix.table_label}，{matrix.model}的性能指标如下：",
        "",
        "| 丝束规格 | 线密度 (g/km) | 拉伸强度 (MPa) | 拉伸弹性模量 (GPa) | "
        "断裂伸长率 (%) | 密度 (g/cm³) | 含碳量 (%) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in matrix.rows:
        lines.append(
            f"| {row.strand_spec} | {row.linear_density} | {matrix.tensile_strength} | "
            f"{matrix.tensile_modulus} | {matrix.elongation} | {matrix.density} | "
            f"{matrix.carbon_content} |"
        )
    if matrix.other_requirements:
        lines.extend(["", "其他理化性能要求：", ""])
        lines.extend(f"- {requirement}" for requirement in matrix.other_requirements)
    return "\n".join(lines)


def _render_comparison(matrices: tuple[PerformanceMatrix, ...]) -> str:
    labels = list(dict.fromkeys(matrix.table_label for matrix in matrices))
    lines = [
        f"根据知识库{'、'.join(labels)}，各型号性能指标对比如下：",
        "",
        "| 型号 | 丝束规格与线密度 (g/km) | 拉伸强度 (MPa) | "
        "拉伸弹性模量 (GPa) | 断裂伸长率 (%) | 密度 (g/cm³) | 含碳量 (%) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for matrix in matrices:
        strands = "；".join(f"{row.strand_spec}: {row.linear_density}" for row in matrix.rows)
        lines.append(
            f"| {matrix.model} | {strands} | {matrix.tensile_strength} | "
            f"{matrix.tensile_modulus} | {matrix.elongation} | {matrix.density} | "
            f"{matrix.carbon_content} |"
        )

    dimensions = (
        ("拉伸强度", "tensile_strength"),
        ("拉伸弹性模量", "tensile_modulus"),
        ("断裂伸长率", "elongation"),
        ("密度", "density"),
        ("含碳量", "carbon_content"),
    )
    differences = [
        (
            label,
            tuple(str(getattr(matrix, field)) for matrix in matrices),
        )
        for label, field in dimensions
        if len({str(getattr(matrix, field)) for matrix in matrices}) > 1
    ]
    strand_signatures = {
        tuple((row.strand_spec, row.linear_density) for row in matrix.rows) for matrix in matrices
    }
    if differences or len(strand_signatures) > 1:
        lines.extend(["", "主要差异：", ""])
        for label, values in differences:
            lines.append(
                f"- {label}："
                + "；".join(
                    f"{matrix.model}={value}"
                    for matrix, value in zip(matrices, values, strict=True)
                )
            )
        if len(strand_signatures) > 1:
            lines.append(
                "- 丝束规格与线密度："
                + "；".join(
                    f"{matrix.model}="
                    + "、".join(
                        f"{row.strand_spec}({row.linear_density})" for row in matrix.rows
                    )
                    for matrix in matrices
                )
            )
    else:
        lines.extend(["", "上述证据中的各项性能指标一致。"])
    return "\n".join(lines)
