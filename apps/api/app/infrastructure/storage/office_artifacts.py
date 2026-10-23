"""Inspect actual Office bytes and stage them in the existing immutable blob store."""

from __future__ import annotations

import io
import re
import stat
import zipfile
from hashlib import sha256
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from app.domain.skill_runtime.office import OFFICE_MEDIA_TYPES, OfficeArtifactCandidateV1, OfficeFormat
from app.infrastructure.storage.file_store import FileStore

MEDIA_TYPES = OFFICE_MEDIA_TYPES
MAX_OFFICE_BYTES = 50 * 1024 * 1024
_TEXT_TAGS = {"{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t",
              "{http://schemas.openxmlformats.org/drawingml/2006/main}t"}


class OfficeArtifactRejected(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _xml(data: bytes) -> ET.Element:
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise OfficeArtifactRejected("office_xml_entities_rejected")
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        raise OfficeArtifactRejected("office_xml_invalid") from None


def inspect_office_bytes(data: bytes, output_format: OfficeFormat) -> str:
    """Reject active/external content; extract visible text independently of DSH claims."""
    if not data or len(data) > MAX_OFFICE_BYTES or output_format not in MEDIA_TYPES:
        raise OfficeArtifactRejected("office_artifact_size_or_format_invalid")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            paths = [item.filename for item in entries]
            if (len(entries) > 2048 or len({name.casefold() for name in paths}) != len(paths)
                or sum(item.file_size for item in entries) > 200 * 1024 * 1024):
                raise OfficeArtifactRejected("office_archive_budget_exceeded")
            parts: dict[str, ET.Element] = {}
            for item in entries:
                path = PurePosixPath(item.filename)
                if (path.is_absolute() or path.as_posix().rstrip("/") != item.filename.rstrip("/")
                    or any(piece in {".", ".."} for piece in path.parts)
                    or "\\" in item.filename or ":" in item.filename
                    or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1
                    or item.file_size > MAX_OFFICE_BYTES
                    or item.file_size > max(1, item.compress_size) * 500):
                    raise OfficeArtifactRejected("office_archive_entry_rejected")
                lower = item.filename.lower()
                if any(marker in lower for marker in ("vbaproject", "activex/", "embeddings/", "externallinks/")):
                    raise OfficeArtifactRejected("office_active_content_rejected")
                if lower.endswith((".xml", ".rels")):
                    root = _xml(archive.read(item))
                    if any(node.get("TargetMode", "").lower() == "external" for node in root.iter()):
                        raise OfficeArtifactRejected("office_external_reference_rejected")
                    if any(node.tag.endswith("}instrText") for node in root.iter()):
                        raise OfficeArtifactRejected("office_field_code_rejected")
                    parts[item.filename] = root
            if "[Content_Types].xml" not in parts:
                raise OfficeArtifactRejected("office_package_invalid")
            if output_format == "docx":
                if "word/document.xml" not in parts:
                    raise OfficeArtifactRejected("office_package_type_mismatch")
                text_parts = [parts["word/document.xml"], *[root for name, root in sorted(parts.items())
                    if name.startswith("word/") and name != "word/document.xml"
                    and any(token in name for token in ("header", "footer", "footnotes", "endnotes", "comments"))]]
                text = "\n".join("".join(node.text or "" for node in paragraph.iter() if node.tag in _TEXT_TAGS)
                    for root in text_parts for paragraph in root.iter()
                    if paragraph.tag == "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p")
            elif output_format == "pptx":
                if "ppt/presentation.xml" not in parts:
                    raise OfficeArtifactRejected("office_package_type_mismatch")
                slides = sorted((name for name in parts if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
                                key=lambda name: int(re.search(r"slide(\d+)", name).group(1)))
                if not slides or len(slides) > 100:
                    raise OfficeArtifactRejected("office_slide_budget_exceeded")
                # All text parts, including notes/charts, participate in content verification.
                extra = [name for name in sorted(parts) if name.startswith(("ppt/notesSlides/", "ppt/charts/"))]
                text = "\n".join(node.text or "" for name in [*slides, *extra] for node in parts[name].iter()
                    if node.tag in _TEXT_TAGS or node.tag == "{http://schemas.openxmlformats.org/drawingml/2006/chart}v")
            else:
                if "xl/workbook.xml" not in parts:
                    raise OfficeArtifactRejected("office_package_type_mismatch")
                from openpyxl import load_workbook
                workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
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

    def stage(self, data: bytes, output_format: OfficeFormat, *, workspace_id: str,
              actor_id: str, run_id: str) -> OfficeArtifactCandidateV1:
        text = inspect_office_bytes(data, output_format)
        blob = self._blobs.save_revision_blob(self._scope(workspace_id=workspace_id, actor_id=actor_id, run_id=run_id), data)
        return OfficeArtifactCandidateV1(
            artifact_id=f"office-{blob.content_hash}", format=output_format, media_type=MEDIA_TYPES[output_format],
            byte_size=blob.byte_size, sha256=blob.content_hash,
            extracted_text=text, extracted_text_sha256=sha256(text.encode()).hexdigest(),
        )

    def read(self, artifact_id: str, *, expected_sha256: str, workspace_id: str,
             actor_id: str, run_id: str) -> bytes:
        if artifact_id != f"office-{expected_sha256}":
            raise OfficeArtifactRejected("office_artifact_not_found")
        return self._blobs.read_revision_blob(
            self._scope(workspace_id=workspace_id, actor_id=actor_id, run_id=run_id),
            f"sha256/{expected_sha256[:2]}/{expected_sha256}", expected_content_hash=expected_sha256,
        )
