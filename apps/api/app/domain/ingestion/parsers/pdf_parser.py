"""Text-first PDF parser backed by PyMuPDF (P2.5).

This parser extracts embedded text only. It does not detect PDF table structure,
run OCR, or infer business fields. Scanned/image PDFs with no usable text raise
``NeedsOcrError`` so ingestion can land in an explicit controlled state instead
of creating an empty ready index.
"""

from __future__ import annotations

from pathlib import Path

import fitz

from app.domain.ingestion.parsers.base import NeedsOcrError, ParsedBlock, ParsedDocument

_PDF_TYPES = {"application/pdf"}
MIN_USABLE_PDF_TEXT_CHARS = 20


class PdfTextParser:
    def supports(self, content_type: str, file_name: str) -> bool:
        return content_type.lower() in _PDF_TYPES or file_name.lower().endswith(".pdf")

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        blocks: list[ParsedBlock] = []
        total_text = ""

        with fitz.open(path) as document:
            for index, page in enumerate(document, start=1):
                text = _normalize_page_text(page.get_text("text"))
                if not text:
                    continue
                total_text += text
                blocks.append(
                    ParsedBlock(
                        block_id=f"p{index}",
                        kind="paragraph",
                        text=text,
                        page=index,
                        source_span=f"page:{index}",
                    )
                )

        if len(total_text.strip()) < MIN_USABLE_PDF_TEXT_CHARS:
            raise NeedsOcrError(
                "NEEDS_OCR: no usable embedded text extracted; "
                "the PDF may be scanned or image-based"
            )

        return ParsedDocument(
            file_id=file_id,
            file_name=file_name or Path(path).name,
            content_type=content_type,
            blocks=blocks,
            tables=[],
        )


def _normalize_page_text(text: str) -> str:
    lines = [line.strip() for line in text.replace("\xa0", " ").splitlines()]
    return "\n".join(line for line in lines if line)
