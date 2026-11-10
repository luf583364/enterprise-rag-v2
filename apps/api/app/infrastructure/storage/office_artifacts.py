"""Inspect actual Office bytes and stage them in the existing immutable blob store."""

from __future__ import annotations

import io
import re
import stat
import zipfile
from hashlib import sha256
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from app.domain.skill_runtime.office import (
    OFFICE_MEDIA_TYPES,
    OfficeArtifactCandidateV1,
    OfficeFormat,
)
from app.infrastructure.storage.file_store import FileStore

MEDIA_TYPES = OFFICE_MEDIA_TYPES
MAX_OFFICE_BYTES = 50 * 1024 * 1024
_FORMULA_FUNCTIONS = frozenset(
    {
        "SUM",
        "AVERAGE",
        "MIN",
        "MAX",
        "COUNT",
        "COUNTA",
        "ABS",
        "ROUND",
        "ROUNDUP",
        "ROUNDDOWN",
        "IF",
        "AND",
        "OR",
        "NOT",
    }
)
_TEXT_TAGS = {
    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t",
    "{http://schemas.openxmlformats.org/drawingml/2006/main}t",
}


class OfficeArtifactRejected(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class _OfficeXMLBuilder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        # Parser callbacks enforce the boundary for every supported XML encoding.
        raise OfficeArtifactRejected("office_xml_entities_rejected")


def _xml(data: bytes) -> ET.Element:
    try:
        return ET.fromstring(data, parser=ET.XMLParser(target=_OfficeXMLBuilder()))
    except ET.ParseError:
        raise OfficeArtifactRejected("office_xml_invalid") from None


def _check_slide_text_bounds(parts, slides):
    ns = {
        "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    }
    size = parts["ppt/presentation.xml"].find("p:sldSz", ns)
    if size is None:
        raise OfficeArtifactRejected("office_pptx_geometry_unverifiable")
    try:
        width, height = int(size.attrib["cx"]), int(size.attrib["cy"])
        if min(width, height) <= 0:
            raise ValueError()
        for name in slides:
            # shortcut: explicit direct text boxes only; grouped/inherited layouts still need visual acceptance.
            for shape in parts[name].findall("p:cSld/p:spTree/p:sp", ns):
                if not any((node.text or "").strip() for node in shape.findall(".//a:t", ns)):
                    continue
                transform = shape.find("p:spPr/a:xfrm", ns)
                if transform is None:
                    continue
                offset, extent = transform.find("a:off", ns), transform.find("a:ext", ns)
                if offset is None or extent is None:
                    raise ValueError()
                x, y, w, h = (
                    int(node.attrib[key])
                    for node, key in ((offset, "x"), (offset, "y"), (extent, "cx"), (extent, "cy"))
                )
                if (
                    min(x, y) < 0
                    or min(w, h) <= 0
                    or x + w > width + 12700
                    or y + h > height + 12700
                ):
                    raise OfficeArtifactRejected("office_pptx_text_outside_slide")
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, OfficeArtifactRejected):
            raise
        raise OfficeArtifactRejected("office_pptx_geometry_unverifiable") from None


def inspect_office_bytes(data: bytes, output_format: OfficeFormat) -> str:
    """Reject active/external content; extract visible text independently of DSH claims."""
    if not data or len(data) > MAX_OFFICE_BYTES or output_format not in MEDIA_TYPES:
        raise OfficeArtifactRejected("office_artifact_size_or_format_invalid")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            paths = [item.filename for item in entries]
            if (
                len(entries) > 2048
                or len({name.casefold() for name in paths}) != len(paths)
                or sum(item.file_size for item in entries) > 200 * 1024 * 1024
            ):
                raise OfficeArtifactRejected("office_archive_budget_exceeded")
            parts: dict[str, ET.Element] = {}
            for item in entries:
                path = PurePosixPath(item.filename)
                if (
                    path.is_absolute()
                    or path.as_posix().rstrip("/") != item.filename.rstrip("/")
                    or any(piece in {".", ".."} for piece in path.parts)
                    or "\\" in item.filename
                    or ":" in item.filename
                    or stat.S_ISLNK(item.external_attr >> 16)
                    or item.flag_bits & 1
                    or item.file_size > MAX_OFFICE_BYTES
                    or item.file_size > max(1, item.compress_size) * 500
                ):
                    raise OfficeArtifactRejected("office_archive_entry_rejected")
                lower = item.filename.lower()
                if any(
                    marker in lower
                    for marker in ("vbaproject", "activex/", "embeddings/", "externallinks/")
                ):
                    raise OfficeArtifactRejected("office_active_content_rejected")
                if lower.endswith((".xml", ".rels")):
                    root = _xml(archive.read(item))
                    if any(
                        node.get("TargetMode", "").lower() == "external" for node in root.iter()
                    ):
                        raise OfficeArtifactRejected("office_external_reference_rejected")
                    if any(node.tag.endswith("}instrText") for node in root.iter()):
                        raise OfficeArtifactRejected("office_field_code_rejected")
                    for node in root.iter():
                        if (
                            node.tag
                            == "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}f"
                        ):
                            formula = node.text or ""
                            functions = set(re.findall(r"([A-Za-z_.]+)\s*\(", formula.upper()))
                            if (
                                not functions <= _FORMULA_FUNCTIONS
                                or not re.fullmatch(r"[A-Za-z0-9$():,+*/^%<>=. \-]+", formula)
                                or any(
                                    token in formula for token in ("[", "]", "!", "|", "\\", '"')
                                )
                            ):
                                raise OfficeArtifactRejected("office_formula_not_allowed")
                    parts[item.filename] = root
            if "[Content_Types].xml" not in parts:
                raise OfficeArtifactRejected("office_package_invalid")
            if output_format == "docx":
                if "word/document.xml" not in parts:
                    raise OfficeArtifactRejected("office_package_type_mismatch")
                text_parts = [
                    parts["word/document.xml"],
                    *[
                        root
                        for name, root in sorted(parts.items())
                        if name.startswith("word/")
                        and name != "word/document.xml"
                        and any(
                            token in name
                            for token in ("header", "footer", "footnotes", "endnotes", "comments")
                        )
                    ],
                ]
                text = "\n".join(
                    "".join(node.text or "" for node in paragraph.iter() if node.tag in _TEXT_TAGS)
                    for root in text_parts
                    for paragraph in root.iter()
                    if paragraph.tag
                    == "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
                )
            elif output_format == "pptx":
                if "ppt/presentation.xml" not in parts:
                    raise OfficeArtifactRejected("office_package_type_mismatch")
                slides = sorted(
                    (name for name in parts if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
                    key=lambda name: int(re.search(r"slide(\d+)", name).group(1)),
                )
                if not slides or len(slides) > 100:
                    raise OfficeArtifactRejected("office_slide_budget_exceeded")
                _check_slide_text_bounds(parts, slides)
                # All text parts, including notes/charts, participate in content verification.
                extra = [
                    name
                    for name in sorted(parts)
                    if name.startswith(("ppt/notesSlides/", "ppt/charts/"))
                ]
                text = "\n".join(
                    node.text or ""
                    for name in [*slides, *extra]
                    for node in parts[name].iter()
                    if node.tag in _TEXT_TAGS
                    or node.tag == "{http://schemas.openxmlformats.org/drawingml/2006/chart}v"
                )
            else:
                if "xl/workbook.xml" not in parts:
                    raise OfficeArtifactRejected("office_package_type_mismatch")
                from openpyxl import load_workbook

                workbook = load_workbook(
                    io.BytesIO(data), read_only=True, data_only=True, keep_links=False
                )
                try:
                    if len(workbook.worksheets) > 32:
                        raise OfficeArtifactRejected("office_sheet_budget_exceeded")
                    values = []
                    for sheet in workbook.worksheets:
                        if sheet.max_row > 10000 or sheet.max_column > 128:
                            raise OfficeArtifactRejected("office_cell_budget_exceeded")
                        for row in sheet.iter_rows(values_only=True):
                            values.extend(str(value) for value in row if value is not None)
                    text = "\n".join(values)
                finally:
                    workbook.close()
            if not text.strip() or len(text) > 1_000_000:
                raise OfficeArtifactRejected("office_artifact_text_unverifiable")
            return text.strip()
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        raise OfficeArtifactRejected("office_artifact_corrupt") from None


class OfficeArtifactStore:
    """Uses FileStore's immutable scoped primitives, under a separate Office root.

    Staging grants no download authority. The caller must load the owning successful
    run and revalidate its skill/input authorization before reading a returned ID.
    """

    def __init__(self, root: Path):
        self._blobs = FileStore(root)

    @staticmethod
    def _scope(*, workspace_id: str, actor_id: str, run_id: str) -> str:
        return sha256("\0".join((workspace_id, actor_id, run_id)).encode()).hexdigest()

    def stage(
        self,
        data: bytes,
        output_format: OfficeFormat,
        *,
        workspace_id: str,
        actor_id: str,
        run_id: str,
    ) -> OfficeArtifactCandidateV1:
        text = inspect_office_bytes(data, output_format)
        blob = self._blobs.save_revision_blob(
            self._scope(workspace_id=workspace_id, actor_id=actor_id, run_id=run_id), data
        )
        return OfficeArtifactCandidateV1(
            artifact_id=f"office-{blob.content_hash}",
            format=output_format,
            media_type=MEDIA_TYPES[output_format],
            byte_size=blob.byte_size,
            sha256=blob.content_hash,
            extracted_text=text,
            extracted_text_sha256=sha256(text.encode()).hexdigest(),
        )

    def read(
        self,
        artifact_id: str,
        *,
        expected_sha256: str,
        workspace_id: str,
        actor_id: str,
        run_id: str,
    ) -> bytes:
        if artifact_id != f"office-{expected_sha256}":
            raise OfficeArtifactRejected("office_artifact_not_found")
        return self._blobs.read_revision_blob(
            self._scope(workspace_id=workspace_id, actor_id=actor_id, run_id=run_id),
            f"sha256/{expected_sha256[:2]}/{expected_sha256}",
            expected_content_hash=expected_sha256,
        )
