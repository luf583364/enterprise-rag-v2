"""Unwired copy.v1 experiment: verify candidate bytes, never authorize or publish."""

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from openpyxl import load_workbook

MAX_BYTES = 8 * 1024 * 1024


NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class _SafeXML(ET.TreeBuilder):
    def doctype(self, *args):
        raise ValueError("copy_xml_doctype_rejected")


def validate_copy_bytes(data):
    from pathlib import PurePosixPath
    from openpyxl.utils.cell import coordinate_to_tuple

    if not data or len(data) > MAX_BYTES:
        raise ValueError("copy_budget_exceeded")
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 5000 or sum(i.file_size for i in entries) > 64 * 1024 * 1024:
            raise ValueError("copy_package_budget_exceeded")
        if len({i.filename for i in entries}) != len(entries):
            raise ValueError("copy_duplicate_package_part")
        total_cells = 0
        for info in entries:
            path = PurePosixPath(info.filename)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in info.filename
                or info.flag_bits & 1
            ):
                raise ValueError("copy_package_path_rejected")
            if not info.filename.endswith((".xml", ".rels")):
                raise ValueError("copy_complex_feature_unsupported")
            root = ET.fromstring(archive.read(info), parser=ET.XMLParser(target=_SafeXML()))
            cells = list(root.iter(NS + "c"))
            total_cells += len(cells)
            if total_cells > 100000:
                raise ValueError("copy_cell_budget_exceeded")
            for cell in cells:
                row, column = coordinate_to_tuple(cell.attrib["r"])
                if row > 10000 or column > 128:
                    raise ValueError("copy_cell_budget_exceeded")
            if any(n.attrib.get("TargetMode") == "External" for n in root.iter()):
                raise ValueError("copy_external_relationship_rejected")
        if "xl/workbook.xml" not in archive.namelist():
            raise ValueError("copy_workbook_required")


def apply_workbook_copy(original, *, original_sha256, changes, cache_clears=()):
    """Fixed scalar writes only. Invoked in the isolated fixed worker, never Agent."""
    from math import isfinite

    validate_copy_bytes(original)
    if sha256(original).hexdigest() != original_sha256:
        raise ValueError("copy_original_version_changed")
    if not changes:
        return original, check_workbook_copy(
            original,
            original,
            original_sha256=original_sha256,
            changes=(),
            cache_clears=cache_clears,
        )
    book = load_workbook(BytesIO(original), data_only=False, keep_links=False)
    try:
        part_names = {}
        with ZipFile(BytesIO(original)) as archive:
            rels = {
                r.attrib["Id"]: r.attrib["Target"]
                for r in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
            }
            for sheet in ET.fromstring(archive.read("xl/workbook.xml")).find(NS + "sheets"):
                target = rels[
                    sheet.attrib[
                        "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                    ]
                ]
                part_names[target.lstrip("/") if target.startswith("/") else "xl/" + target] = (
                    sheet.attrib["name"]
                )
            output = BytesIO()
            with ZipFile(output, "w") as target:
                for info in archive.infolist():
                    data = archive.read(info)
                    sheet = part_names.get(info.filename)
                    edits = [c for c in changes if c.sheet == sheet]
                    clears = [c for c in cache_clears if c.sheet == sheet]
                    if edits or clears:
                        root = ET.fromstring(data)
                        cells = {c.attrib["r"]: c for c in root.iter(NS + "c")}
                        for change in edits:
                            cell = cells.get(change.coordinate)
                            if cell is None:
                                raise ValueError("copy_new_cell_unsupported")
                            old = book[sheet][change.coordinate]
                            if old.data_type in {"f", "e"} or (type(old.value), old.value) != (
                                type(change.before),
                                change.before,
                            ):
                                raise ValueError("copy_old_value_mismatch")
                            value = change.after
                            if type(value) not in (str, int, float, bool, type(None)) or (
                                type(value) is float and not isfinite(value)
                            ):
                                raise ValueError("copy_scalar_type_unsupported")
                            if isinstance(value, str) and len(value) > 32767:
                                raise ValueError("copy_scalar_text_too_long")
                            for child in list(cell):
                                if child.tag in {NS + "v", NS + "is"}:
                                    cell.remove(child)
                            cell.attrib.pop("t", None)
                            if type(value) is str:
                                cell.set("t", "inlineStr")
                                ET.SubElement(
                                    ET.SubElement(cell, NS + "is"),
                                    NS + "t",
                                    {"{http://www.w3.org/XML/1998/namespace}space": "preserve"},
                                ).text = value
                            elif value is not None:
                                cell.set("t", "b" if type(value) is bool else "n")
                                ET.SubElement(cell, NS + "v").text = (
                                    str(int(value)) if type(value) is bool else str(value)
                                )
                        for clear in clears:
                            cell = cells.get(clear.coordinate)
                            if cell is None or cell.find(NS + "f") is None:
                                raise ValueError("copy_cache_clear_mismatch")
                            cached = cell.find(NS + "v")
                            if (
                                cached is None
                                or ET.tostring(cached, encoding="unicode") != clear.before_xml
                            ):
                                raise ValueError("copy_cache_clear_mismatch")
                            cell.remove(cached)
                        data = ET.tostring(root)
                    target.writestr(info, data)
    finally:
        book.close()
    candidate = output.getvalue()
    return candidate, check_workbook_copy(
        original,
        candidate,
        original_sha256=original_sha256,
        changes=changes,
        cache_clears=cache_clears,
    )


@dataclass(frozen=True)
class CopyCellChange:
    sheet: str
    coordinate: str
    before: object
    after: object


@dataclass(frozen=True)
class CopyCacheClear:
    sheet: str
    coordinate: str
    before_xml: str


def check_workbook_copy(
    original: bytes,
    candidate: bytes,
    *,
    original_sha256: str,
    changes: tuple[CopyCellChange, ...],
    cache_clears: tuple[CopyCacheClear, ...] = (),
) -> dict:
    """Caller must independently authorize full-file delivery and approve changes.

    This deliberately strict subset verifies existing cells and package parts;
    it does not claim general Excel round-trip fidelity or recalculation.
    """
    if sha256(original).hexdigest() != original_sha256:
        raise ValueError("copy_original_version_changed")
    if len(original) > MAX_BYTES or len(candidate) > MAX_BYTES:
        raise ValueError("copy_budget_exceeded")
    if not changes and (cache_clears or candidate != original):
        raise ValueError("copy_no_changes_mismatch")
    for data in (original, candidate):
        validate_copy_bytes(data)
    allowed = {(c.sheet, c.coordinate): c for c in changes}
    if len(allowed) != len(changes):
        raise ValueError("copy_duplicate_change")
    clears = {(c.sheet, c.coordinate): c for c in cache_clears}
    if len(clears) != len(cache_clears):
        raise ValueError("copy_duplicate_cache_clear")
    before = load_workbook(BytesIO(original), data_only=False)
    after = load_workbook(BytesIO(candidate), data_only=False)
    try:
        if before.sheetnames != after.sheetnames:
            raise ValueError("copy_sheet_structure_changed")
        for change in changes:
            if change.sheet not in before.sheetnames:
                raise ValueError("copy_sheet_missing")
            a, b = before[change.sheet][change.coordinate], after[change.sheet][change.coordinate]
            if a.data_type in {"f", "e"} or b.data_type in {"f", "e"}:
                raise ValueError("copy_formula_write_unsupported")
            if (type(a.value), a.value) != (type(change.before), change.before):
                raise ValueError("copy_old_value_mismatch")
            if (type(b.value), b.value) != (type(change.after), change.after):
                raise ValueError("copy_new_value_mismatch")
    finally:
        before.close()
        after.close()
    formulas = 0
    regions, parts = [], []
    with ZipFile(BytesIO(original)) as left, ZipFile(BytesIO(candidate)) as right:
        if left.namelist() != right.namelist():
            raise ValueError("copy_package_structure_changed")
        names = left.namelist()
        if any(
            token in name
            for name in names
            for token in (
                "drawings/",
                "charts/",
                "pivot",
                "externalLinks/",
                "vba",
                "embeddings/",
                "slicer",
            )
        ):
            raise ValueError("copy_complex_feature_unsupported")
        # Resolve sheet part names from workbook relationships, never assume sheet1.
        rels = {
            r.attrib["Id"]: r.attrib["Target"]
            for r in ET.fromstring(left.read("xl/_rels/workbook.xml.rels"))
        }
        sheets = ET.fromstring(left.read("xl/workbook.xml")).find(NS + "sheets")
        part_sheets = {}
        for sheet in sheets:
            target = rels[
                sheet.attrib[
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                ]
            ]
            part_sheets[target.lstrip("/") if target.startswith("/") else "xl/" + target] = (
                sheet.attrib["name"]
            )
        seen, cleared = set(), []
        for name in names:
            part_record = {
                "name": name,
                "before_sha256": sha256(left.read(name)).hexdigest(),
                "after_sha256": sha256(right.read(name)).hexdigest(),
                "business_writes": [],
                "cache_clears": [],
            }
            if name not in part_sheets:
                if left.read(name) != right.read(name):
                    raise ValueError("copy_unmodified_package_part_changed")
                parts.append(
                    {**part_record, "unchanged_structure_sha256": part_record["before_sha256"]}
                )
                continue
            a, b = ET.fromstring(left.read(name)), ET.fromstring(right.read(name))
            if any(a.iter(NS + "extLst")) or any(a.iter(NS + "mergeCell")):
                raise ValueError("copy_complex_sheet_unsupported")
            original_cells = {c.attrib["r"]: c for c in a.iter(NS + "c")}
            for cell in b.iter(NS + "c"):
                key = (part_sheets[name], cell.attrib["r"])
                formula = cell.find(NS + "f")
                if formula is not None:
                    if formula.attrib:
                        raise ValueError("copy_complex_formula_unsupported")
                    formulas += 1
                    if key in clears:
                        old = original_cells.get(key[1])
                        cached = old.find(NS + "v") if old is not None else None
                        if (
                            cached is None
                            or ET.tostring(cached, encoding="unicode") != clears[key].before_xml
                            or cell.find(NS + "v") is not None
                        ):
                            raise ValueError("copy_cache_clear_mismatch")
                        old.remove(cached)
                        cleared.append(
                            {
                                "sheet": key[0],
                                "coordinate": key[1],
                                "part": name,
                                "reason": "dependent_values_changed",
                                "before_xml": clears[key].before_xml,
                                "after_xml": None,
                            }
                        )
                if key in allowed:
                    old = original_cells.get(key[1])
                    if old is None:
                        raise ValueError("copy_new_cell_unsupported")
                    # Keep style/address and all non-value metadata independently checked.
                    if {k: v for k, v in old.attrib.items() if k != "t"} != {
                        k: v for k, v in cell.attrib.items() if k != "t"
                    }:
                        raise ValueError("copy_style_changed")
                    if [ET.tostring(n) for n in old if n.tag not in {NS + "v", NS + "is"}] != [
                        ET.tostring(n) for n in cell if n.tag not in {NS + "v", NS + "is"}
                    ]:
                        raise ValueError("copy_cell_metadata_changed")
                    cell.attrib.clear()
                    cell.attrib.update(old.attrib)
                    cell[:] = deepcopy(list(old))
                    seen.add(key)
            # Only explicitly registered cache clears are masked; retained caches compare exactly.
            if ET.tostring(a) != ET.tostring(b):
                raise ValueError("copy_unmodified_region_changed")
            from openpyxl.utils.cell import coordinate_to_tuple
            import json

            def coordinate(address):
                row, column = coordinate_to_tuple(address)
                return {"sheet": part_sheets[name], "row": row, "column": column}

            exclusions = [coordinate(c.coordinate) for c in changes if c.sheet == part_sheets[name]]
            unchanged = [
                c for c in a.iter(NS + "c") if (part_sheets[name], c.attrib["r"]) not in allowed
            ]

            def checksum(kind):
                values = []
                for c in unchanged:
                    if kind == "types":
                        value = c.attrib.get("t", "n")
                    elif kind == "styles":
                        value = c.attrib.get("s", "0")
                    else:
                        tags = {NS + "f"} if kind == "formulas" else {NS + "v", NS + "is"}
                        value = [ET.tostring(n, encoding="unicode") for n in c if n.tag in tags]
                    values.append((c.attrib["r"], value))
                return sha256(
                    json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
                ).hexdigest()

            positions = [coordinate_to_tuple(c.attrib["r"]) for c in a.iter(NS + "c")]
            regions.append(
                {
                    "sheet": part_sheets[name],
                    "first_row": 1,
                    "first_column": 1,
                    "last_row": max((p[0] for p in positions), default=1),
                    "last_column": max((p[1] for p in positions), default=1),
                    "excluded_writes": exclusions,
                    "materialized_cell_count": len(positions),
                    **{
                        "unchanged_" + k + "_sha256": checksum(k)
                        for k in ("values", "types", "formulas", "styles")
                    },
                }
            )
            parts.append(
                {
                    **part_record,
                    "business_writes": exclusions,
                    "cache_clears": [
                        coordinate(c.coordinate)
                        for c in cache_clears
                        if c.sheet == part_sheets[name]
                    ],
                    "unchanged_structure_sha256": sha256(ET.tostring(a)).hexdigest(),
                }
            )
        if seen != set(allowed):
            raise ValueError("copy_changes_not_covered")
        if {(c["sheet"], c["coordinate"]) for c in cleared} != set(clears):
            raise ValueError("copy_cache_changes_not_covered")
    return {
        "candidate_sha256": sha256(candidate).hexdigest(),
        "changed_cells": len(changes),
        "formula_count": formulas,
        "cache_state": ("invalidated" if changes else "preserved_unaffected")
        if formulas
        else "not_applicable",
        "cache_changes": cleared,
        "status": "checked" if changes else "no_changes",
        "regions": regions,
        "package_parts": parts,
        "recalculated": False,
        "verification": "candidate_copy_structure_checked",
    }
