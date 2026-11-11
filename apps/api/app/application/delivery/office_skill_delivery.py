"""On-demand deterministic derivatives of an already verified, owned artifact."""

from hashlib import sha256

from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.skill_runtime.managed import ManagedSkillError
from app.infrastructure.storage.office_artifacts import inspect_office_bytes


def _xlsx_pdf_text(data):
    # LibreOffice displays typed booleans as TRUE/FALSE; literal strings stay exact.
    from io import BytesIO
    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        return "\n".join(
            str(cell.value).upper()
            if cell.data_type == "b" and type(cell.value) is bool
            else str(cell.value)
            for sheet in workbook
            for row in sheet
            for cell in row
            if cell.value is not None
        )
    finally:
        workbook.close()


def _xlsx_pdf_cells_match(data, document):
    """Strict all-page grid check when native drawing order differs from reading order.

    Every non-whitespace glyph must belong to exactly one complete cell; every
    cell is compared in worksheet/row/column order. No dropped/repeated headers.
    Legacy PDFs without grids retain the existing exact whole-text check.
    """
    from decimal import Decimal
    from io import BytesIO
    import re
    import fitz
    from openpyxl import load_workbook

    if not 1 <= len(document) <= 200:
        return False
    grids = [page.find_tables(strategy="lines_strict").tables for page in document]
    if not any(grids):
        return "".join(_xlsx_pdf_text(data).split()) == "".join(
            "".join(page.get_text() for page in document).split()
        )
    if any(len(tables) != 1 for tables in grids):
        return False
    book = load_workbook(BytesIO(data), data_only=False, keep_links=True)
    try:
        if (
            book._external_links
            or any(s.sheet_state != "visible" or s.merged_cells.ranges for s in book)
            or any(s.max_row > 10000 or s.max_column > 128 for s in book)
            or sum(s.max_row * s.max_column for s in book) > 100000
        ):
            return False

        def displayed(cell):
            value = cell.value
            if value is None:
                return ""
            if cell.data_type == "f":
                raise ValueError("formula_not_supported")
            if cell.data_type == "b" and type(value) is bool:
                return str(value).upper()
            if isinstance(value, str):
                return value
            if type(value) in {int, float}:
                if cell.number_format == "General":
                    return str(value)
                if re.fullmatch(r"0(?:\.0{1,8})?", cell.number_format):
                    precision = len(cell.number_format.partition(".")[2])
                    original = Decimal(str(value))
                    shown = format(original, f".{precision}f")
                    if Decimal(shown) == original:
                        return shown
            raise ValueError("display_format_not_supported")

        expected = [tuple("".join(displayed(c).split()) for c in row) for s in book for row in s]
    except ValueError:
        return False
    finally:
        book.close()
    actual = []
    for page, tables in zip(document, grids, strict=True):
        cells = []
        widths = []
        for row in tables[0].rows:
            if any(cell is None for cell in row.cells):
                return False
            rectangles = [fitz.Rect(cell) for cell in row.cells]
            if any(r.is_empty or not page.rect.contains(r) for r in rectangles):
                return False
            widths.append(len(rectangles))
            cells.extend(rectangles)
        if page.get_images():
            return False
        # Find-table extraction can ignore text outside a grid; never ignore it here.
        content = [[] for _ in cells]
        for block in page.get_text("rawdict")["blocks"]:
            for line in block.get("lines", ()):
                for span in line["spans"]:
                    for char in span["chars"]:
                        if char["c"].isspace():
                            continue
                        bounds = fitz.Rect(char["bbox"])
                        owners = [i for i, r in enumerate(cells) if r.contains(bounds)]
                        if len(owners) != 1:
                            return False
                        content[owners[0]].append(char["c"])
        # Use the single full-page glyph stream. Re-extracting a clipped cell can
        # produce spurious partial glyphs at a clip boundary in the native PDF.
        offset = 0
        for width in widths:
            actual.append(tuple("".join(chars) for chars in content[offset : offset + width]))
            offset += width
    return actual == expected


async def derive_office_artifact(bridge, actor, run_id, session_id, artifact_id, output):
    metadata, data = bridge.runs.download(actor, run_id, session_id, artifact_id, derivative=True)
    kind = metadata.filename.rsplit(".", 1)[-1]
    source_text = inspect_office_bytes(data, kind)
    if sha256(source_text.encode()).hexdigest() != metadata.verified_content_hash:
        raise ManagedSkillError("skill_verified_artifact_changed", status_code=409)
    cancellation = ExecutionCancellation()
    operations = bridge.operations
    if getattr(bridge, "agent_runtime", None) is not None:
        run = bridge.catalog.owned_run(actor, run_id, session_id=session_id)
        version, _ = bridge.catalog.store.get_version(
            run.skill_pin.skill_id, run.skill_pin.revision
        )
        operations = bridge.agent_runtime.operations(version)
    if output == "pdf":
        result = await operations.convert(data, kind, cancellation=cancellation)
        if len(result.files) != 1 or result.files[0].media_type != "application/pdf":
            raise ManagedSkillError("skill_conversion_unverifiable", status_code=409)
        import fitz

        with fitz.open(stream=result.files[0].data, filetype="pdf") as document:
            text = "\n".join(page.get_text() for page in document)
            matches = (
                _xlsx_pdf_cells_match(data, document)
                if kind == "xlsx"
                else ("".join(text.split()) == "".join(source_text.split()))
            )
            if not matches:
                raise ManagedSkillError("skill_conversion_content_changed", status_code=409)
    elif output == "png":
        result = await operations.render_images(data, kind, cancellation=cancellation)
        if not result.files or result.files[0].media_type != "image/png":
            raise ManagedSkillError("skill_preview_unverifiable", status_code=409)
        import io
        from PIL import Image

        with Image.open(io.BytesIO(result.files[0].data)) as image:
            if image.format != "PNG" or image.width * image.height > 24_000_000:
                raise ManagedSkillError("skill_preview_unverifiable", status_code=409)
            image.verify()
    else:
        raise ManagedSkillError("skill_artifact_format_unsupported")
    if result.source_sha256 != metadata.sha256:
        raise ManagedSkillError("skill_conversion_source_changed", status_code=409)
    # Recheck grants and exact source bytes after the native operation completes.
    current, current_data = bridge.runs.download(
        actor, run_id, session_id, artifact_id, derivative=True
    )
    if current != metadata or current_data != data:
        raise ManagedSkillError("skill_verified_artifact_changed", status_code=409)
    return result.files[0]
