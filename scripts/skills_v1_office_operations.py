"""Fixed Office commands. No agents, models, package scripts or resource downloads.

One process owns one private working directory. The API parent kills this entire
process tree on timeout/cancel. Child CLI processes inherit its POSIX process
group (unlike the SDK's interactive Ctrl+C wrapper).
"""

from __future__ import annotations

import base64
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import signal
import threading
import time

VERSION = "0.2.1rc2"
MAX_BYTES = 50 * 1024 * 1024
MAX_WIRE = 72 * 1024 * 1024
MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "png": "image/png",
}


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def tree_digest(root):
    result = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("office_resource_link_rejected")
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        result.update(path.relative_to(root).as_posix().encode() + b"\0")
        result.update(digest(path).encode() + b"\n")
    return result.hexdigest()


def health():
    import deepseek_harness_runtime as runtime
    import docx
    import openpyxl
    import pptx

    if any(
        importlib.metadata.version(name) != VERSION
        for name in ("deepseek-harness-sdk", "deepseek-harness-runtime-bin")
    ):
        raise ValueError("office_sdk_version_mismatch")
    node, cli = map(Path, runtime.resolve_office_launch_args())  # Never downloads.
    office_root = node.parents[2]
    cache = Path(os.environ["DSH_RESOURCE_CACHE"]).resolve(strict=True)
    if not office_root.resolve(strict=True).is_relative_to(cache):
        raise ValueError("office_resource_scope_mismatch")
    target = "win-x64" if os.name == "nt" else "linux-x64"
    distribution = Path(runtime.__file__).parent / "runtime" / target
    skills = distribution / "office-skills"
    hashes = {
        "office-worker.py": digest(Path(__file__)),
        "office-sidecar.tree": tree_digest(office_root),
        "dsh-downloads.json": digest(distribution / "downloads.json"),
        "dsh-runtime-python.tree": tree_digest(
            Path(runtime.__file__).parent.parent / "deepseek_harness_runtime"
        ),
    }
    for module in (docx, openpyxl, pptx):
        hashes[f"renderer/{module.__name__}.tree"] = tree_digest(Path(module.__file__).parent)
    files = []
    for path in sorted(skills.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink() or path.stat().st_size > 128 * 1024:
            raise ValueError("office_skill_resource_invalid")
        relative = path.relative_to(skills).as_posix()
        hashes[relative] = digest(path)
        files.append({"path": relative, "data": base64.b64encode(path.read_bytes()).decode()})
    if (
        not all(
            any(item["path"] == f"office-{kind}/SKILL.md" for item in files)
            for kind in ("docx", "pptx", "xlsx")
        )
        or not cli.is_file()
    ):
        raise ValueError("office_resources_missing")
    return {
        "sdk_version": VERSION,
        "runtime_version": VERSION,
        "resource_hashes": hashes,
        "skill_files": files,
    }


def output_file(path, root, *, kind, backend="python", missing_fonts=(), image_info=None):
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError("office_output_scope_rejected")
    if not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("office_output_budget_exceeded")
    data = path.read_bytes()
    if kind == "pdf" and not data.startswith(b"%PDF-"):
        raise ValueError("office_pdf_invalid")
    if kind == "png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("office_png_invalid")
    if kind == "png":
        from PIL import Image

        with Image.open(path) as image:
            if (
                image_info is None
                or image.size != (image_info["width"], image_info["height"])
                or len(data) != image_info["byteLength"]
                or image.width * image.height > 12000000
            ):
                raise ValueError("office_render_manifest_mismatch")
            image.verify()
    return {
        "name": path.name,
        "format": kind,
        "media_type": MEDIA[kind],
        "sha256": hashlib.sha256(data).hexdigest(),
        "byte_size": len(data),
        "data": base64.b64encode(data).decode(),
        "backend": backend,
        "missing_fonts": sorted(set(missing_fonts)),
        "page": image_info.get("page") if image_info else None,
        "width": image_info["width"] if image_info else None,
        "height": image_info["height"] if image_info else None,
    }


def copy_command(task, root):
    import importlib.util
    spec = importlib.util.spec_from_file_location("office_workbook_copy_core", Path(__file__).with_name("office_workbook_copy_core.py"))
    core = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = core
    spec.loader.exec_module(core)
    if task["format"] != "xlsx" or set(task["copy_plan"]) != {"original_sha256", "changes", "cache_clears"}:
        raise ValueError("office_copy_plan_invalid")
    plan = task["copy_plan"]
    if len(plan["changes"]) > 100000 or len(plan["cache_clears"]) > 100000:
        raise ValueError("office_copy_plan_budget_exceeded")
    data = base64.b64decode(task["data"], validate=True)
    candidate, check = core.apply_workbook_copy(data, original_sha256=plan["original_sha256"],
        changes=tuple(core.CopyCellChange(**c) for c in plan["changes"]),
        cache_clears=tuple(core.CopyCacheClear(**c) for c in plan["cache_clears"]))
    output = root / "result.xlsx"
    output.write_bytes(candidate)
    return [output_file(output, root, kind="xlsx")], check


def _chunks(text, maximum):
    for line in text.splitlines():
        if not line.strip():
            continue
        for offset in range(0, len(line), maximum):
            yield line[offset : offset + maximum]


def generate(task, root):
    """Generic blocks -> format; this module contains no business interpretation."""
    kind, blocks = task["format"], task["blocks"]
    if (
        kind not in {"docx", "pptx", "xlsx"}
        or not isinstance(blocks, list)
        or not 1 <= len(blocks) <= 512
    ):
        raise ValueError("office_blocks_invalid")
    if any(
        set(item) != {"kind", "text"}
        or item["kind"] not in {"heading", "fact", "unknown", "policy_diff"}
        or not isinstance(item["text"], str)
        or not 0 < len(item["text"]) <= 32000
        for item in blocks
    ):
        raise ValueError("office_blocks_invalid")
    if sum(len(item["text"]) for item in blocks) > 1_000_000:
        raise ValueError("office_text_budget_exceeded")
    output = root / f"result.{kind}"
    if kind == "docx":
        from docx import Document
        from docx.shared import Cm, Pt, RGBColor
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        document = Document()
        section = document.sections[0]
        section.top_margin = section.bottom_margin = Cm(2.3)
        section.left_margin = section.right_margin = Cm(2.5)
        normal = document.styles["Normal"]
        normal.font.name = "Microsoft YaHei"
        normal.font.size = Pt(10.5)
        normal.paragraph_format.space_after = Pt(8)
        normal.paragraph_format.line_spacing = 1.35
        for index, block in enumerate(blocks):
            paragraph = document.add_paragraph()
            run = paragraph.add_run(block["text"])
            run.font.name = "Microsoft YaHei"
            fonts = OxmlElement("w:rFonts")
            fonts.set(qn("w:eastAsia"), "Microsoft YaHei")
            run._element.get_or_add_rPr().append(fonts)
            if block["kind"] == "heading":
                run.bold = True
                run.font.size = Pt(22 if index == 0 else 13)
                run.font.color.rgb = RGBColor.from_string("203F3A")
                paragraph.paragraph_format.keep_with_next = True
                paragraph.paragraph_format.space_before = Pt(12 if index else 0)
            elif block["kind"] == "unknown":
                run.font.color.rgb = RGBColor.from_string("72766F")
        document.save(output)
    elif kind == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "内容"
        sheet.sheet_view.showGridLines = False
        sheet.freeze_panes = "A2"
        sheet.column_dimensions["A"].width = 95
        number = 0
        for block in blocks:
            for text in _chunks(block["text"], 280):
                number += 1
                if number > 10000:
                    raise ValueError("office_row_budget_exceeded")
                cell = sheet.cell(number, 1, text)
                cell.data_type = "s"  # Source text beginning '=' is never executable.
                heading = block["kind"] == "heading"
                cell.font = Font(
                    name="Microsoft YaHei", size=15 if heading else 11, bold=heading, color="203F3A"
                )
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                cell.fill = PatternFill("solid", fgColor="E8EFEA" if heading else "FFFFFF")
                sheet.row_dimensions[number].height = max(30, min(155, (len(text) // 45 + 1) * 21))
        workbook.save(output)
        workbook.close()
    else:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches, Pt

        presentation = Presentation()
        presentation.slide_width, presentation.slide_height = Inches(13.333), Inches(7.5)
        frame, used = None, 0
        for block in blocks:
            for text in _chunks(block["text"], 84):
                cost = 2 if block["kind"] == "heading" else 1
                if frame is None or used + cost > 10:
                    if len(presentation.slides) >= 100:
                        raise ValueError("office_slide_budget_exceeded")
                    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
                    bar = slide.shapes.add_shape(
                        MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.12), Inches(7.5)
                    )
                    bar.fill.solid()
                    bar.fill.fore_color.rgb = RGBColor.from_string("527565")
                    bar.line.fill.background()
                    frame = slide.shapes.add_textbox(
                        Inches(0.65), Inches(0.55), Inches(12), Inches(6.4)
                    ).text_frame
                    frame.word_wrap = True
                    used = 0
                paragraph = frame.paragraphs[0] if used == 0 else frame.add_paragraph()
                paragraph.text = text
                paragraph.font.name = "Microsoft YaHei"
                paragraph.font.size = Pt(27 if block["kind"] == "heading" else 17)
                paragraph.font.bold = block["kind"] == "heading"
                paragraph.font.color.rgb = RGBColor.from_string("203F3A")
                paragraph.space_after = Pt(10)
                used += cost
        presentation.save(output)
    return [output_file(output, root, kind=kind)]


def prepare_xlsx_print_copy(source, root):
    """Layout-only derivative of a simple, fully inspected values workbook.

    The verified input remains byte-identical. Full baseline copies never reach
    this operation; formulas and hidden/complex workbook features fail closed.
    """
    import math
    import unicodedata
    from copy import copy
    from openpyxl import load_workbook
    from openpyxl.styles import Border, Side
    from openpyxl.worksheet.page import PageMargins

    original_hash = digest(source)
    book = load_workbook(source, data_only=False, keep_links=True)
    grid = Border(left=Side(style="thin", color="CCD5DA"), right=Side(style="thin", color="CCD5DA"),
                  top=Side(style="thin", color="CCD5DA"), bottom=Side(style="thin", color="CCD5DA"))

    def identity(workbook):
        return tuple((sheet.title, tuple((cell.coordinate, cell.value, cell.data_type, cell.number_format)
            for row in sheet for cell in row if cell.value is not None)) for sheet in workbook)

    def units(value):
        return sum(2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1 for char in str(value))

    try:
        if book._external_links or len(book.worksheets) > 32:
            raise ValueError("office_print_layout_unsupported")
        if any(s.max_row > 10000 or s.max_column > 128 for s in book) or sum(s.max_row * s.max_column for s in book) > 100000:
            raise ValueError("office_print_layout_budget_exceeded")
        before = identity(book)
        for sheet in book:
            if (sheet.sheet_state != "visible" or sheet.merged_cells.ranges or sheet._charts or sheet._images
                or any(d.hidden for d in sheet.row_dimensions.values())
                or any(d.hidden for d in sheet.column_dimensions.values())
                or any(c.data_type == "f" for row in sheet for c in row)):
                raise ValueError("office_print_layout_unsupported")
            widths = {}
            for column in sheet.columns:
                letter = column[0].column_letter
                width = min(24, max(12, max((units(c.value) for c in column if c.value is not None), default=0) + 2))
                sheet.column_dimensions[letter].width = width
                widths[letter] = width
            for row in sheet:
                height = 18.0
                for cell in row:
                    cell.border = grid
                    alignment = copy(cell.alignment)
                    alignment.wrap_text, alignment.shrink_to_fit, alignment.vertical = True, False, "top"
                    cell.alignment = alignment
                    if cell.value is not None:
                        line_count = sum(max(1, math.ceil(units(line) / (widths[cell.column_letter] - 3)))
                                         for line in str(cell.value).split("\n"))
                        height = max(height, line_count * float(cell.font.sz or 11) * 1.55 + 8)
                if height > 400:
                    raise ValueError("office_print_row_too_tall")
                sheet.row_dimensions[row[0].row].height = height
            sheet.page_setup.orientation = "landscape"
            sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
            sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
            sheet.sheet_properties.pageSetUpPr.fitToPage = True
            sheet.page_margins = PageMargins(left=0.25, right=0.25, top=0.25, bottom=0.25, header=0, footer=0)
            sheet.print_area = sheet.calculate_dimension()
            sheet.print_title_rows = None
            sheet.print_title_cols = None
        result = root / "print-input.xlsx"
        book.save(result)
    finally:
        book.close()
    checked = load_workbook(result, data_only=False, keep_links=True)
    try:
        if identity(checked) != before or digest(source) != original_hash:
            raise ValueError("office_print_content_changed")
    finally:
        checked.close()
    return result


def office_command(task, root):
    import deepseek_harness_runtime as runtime

    operation, kind = task["operation"], task["format"]
    if kind not in {"docx", "pptx", "xlsx"} or operation not in {
        "convert",
        "recalculate",
        "render_images",
    }:
        raise ValueError("office_operation_invalid")
    data = base64.b64decode(task["data"], validate=True)
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("office_input_budget_exceeded")
    # Parent has inspected OOXML and source verification before any Delivery call.
    source = root / f"input.{kind}"
    source.write_bytes(data)
    if kind == "xlsx" and operation in {"convert", "render_images"}:
        source = prepare_xlsx_print_copy(source, root)
    timeout = task["timeout_ms"]
    if type(timeout) is not int or not 100 <= timeout <= 120000:
        raise ValueError("office_timeout_invalid")
    launch = list(runtime.resolve_office_launch_args())
    options = [
        "--timeout-ms",
        str(timeout),
        "--max-input-bytes",
        str(MAX_BYTES),
        "--max-output-bytes",
        str(MAX_BYTES),
        "--max-archive-entries",
        "2048",
        "--max-uncompressed-bytes",
        str(200 * 1024 * 1024),
    ]
    if os.name == "nt":
        fonts = Path(os.environ["SystemRoot"]) / "Fonts"
        if fonts.is_dir():
            options += ["--font-directory", str(fonts)]
    if operation == "convert":
        output = root / "result.pdf"
        arguments = ["convert", "--input", str(source), "--output", str(output)]
    elif operation == "recalculate":
        if kind != "xlsx":
            raise ValueError("office_recalculate_requires_xlsx")
        output = root / "result.xlsx"
        arguments = ["recalculate", "--input", str(source), "--output", str(output)]
    else:
        output = root / "images"
        arguments = [
            "render",
            "--input",
            str(source),
            "--output-dir",
            str(output),
            "--dpi",
            "96",
            "--max-pages",
            "4",
            "--max-pixels",
            "12000000",
            "--max-dimension",
            "4096",
        ]
    # Keep the worker's process group so parent cancellation kills CLI and native children.
    completed = subprocess.run(
        [*launch, *arguments, *options],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if completed.returncode:
        try:
            code = json.loads(completed.stderr).get("code")
        except (ValueError, AttributeError):
            code = None
        if code == "timeout":
            raise TimeoutError("office_operation_timed_out")
        raise ValueError("office_conversion_failed")
    metadata = json.loads(completed.stdout)
    if metadata.get("backend") not in {"native", "wasm"}:
        raise ValueError("office_backend_invalid")
    common = {"backend": metadata["backend"], "missing_fonts": metadata.get("missingFonts", ())}
    if operation != "render_images":
        if Path(metadata["outputPath"]).resolve() != output.resolve():
            raise ValueError("office_output_scope_rejected")
        return [
            output_file(
                output, root, kind="xlsx" if operation == "recalculate" else "pdf", **common
            )
        ]
    if metadata.get("sourceSha256") != digest(source):
        raise ValueError("office_render_source_mismatch")
    entries = metadata["images"]
    if not 1 <= len(entries) <= 4:
        raise ValueError("office_preview_page_budget_exceeded")
    return [
        output_file(Path(item["path"]), output.resolve(), kind="png", image_info=item, **common)
        for item in entries
    ]


def main():
    root = Path.cwd().resolve(strict=True)
    if not (root / ".office-workspace").is_file():
        raise ValueError("office_workspace_marker_missing")
    if os.name != "nt":
        parent = int(os.environ["OFFICE_PARENT_PID"])

        def watch_parent():
            while True:
                if os.getppid() != parent:
                    os.killpg(os.getpgrp(), signal.SIGKILL)
                time.sleep(0.2)

        threading.Thread(target=watch_parent, daemon=True).start()
    if sys.argv[1:] == ["--health"]:
        return {"health": health()}
    if sys.argv[1:]:
        raise ValueError("office_arguments_rejected")
    raw = sys.stdin.buffer.read(MAX_WIRE + 1)
    if len(raw) > MAX_WIRE:
        raise ValueError("office_input_budget_exceeded")
    task = json.loads(raw)
    expected = (
        {"operation", "format", "blocks"}
        if task.get("operation") == "generate"
        else {"operation", "format", "data", "timeout_ms"}
    )
    if set(task) != expected:
        raise ValueError("office_task_invalid")
    files = generate(task, root) if task["operation"] == "generate" else office_command(task, root)
    if sum(item["byte_size"] for item in files) > MAX_BYTES:
        raise ValueError("office_output_budget_exceeded")
    return {"files": files}


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, separators=(",", ":")))
    except Exception as error:
        code = str(error)
        if not re.fullmatch(r"office_[a-z_]+", code):
            code = "office_fixed_worker_failed"
        print(json.dumps({"error": code}))
        raise SystemExit(1)
