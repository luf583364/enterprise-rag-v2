"""Replaceable PDF layout-noise governance for text-first ingestion.

The default implementation is intentionally deterministic and conservative:
only text in the physical page margins can be classified as a repeated
header/footer, while standalone page-number markers are removed independently.
One-off margin text is retained.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math
import re
from typing import Protocol, runtime_checkable
import unicodedata

_PAGE_NUMBER_RE = re.compile(
    r"^(?:第\s*)?(?:\d{1,5}|[ivxlcdm]{1,8})(?:\s*页)?"
    r"(?:\s*[/／共]\s*(?:\d{1,5}|[ivxlcdm]{1,8})\s*页?)?$",
    re.IGNORECASE,
)
_EXPLICIT_PAGE_TOKEN_RE = re.compile(
    r"(?:第\s*)?\d{1,5}\s*页(?:\s*[/／共]\s*\d{1,5}\s*页?)?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PdfTextLine:
    """One positioned line extracted from a PDF text layer."""

    text: str
    page: int
    bbox: tuple[float, float, float, float]
    page_width: float
    page_height: float


@runtime_checkable
class PdfLayoutNoiseFilter(Protocol):
    """Stable seam for deterministic or future model-backed layout filters."""

    def filter_pages(self, pages: list[list[PdfTextLine]]) -> list[list[PdfTextLine]]: ...


@dataclass(frozen=True, slots=True)
class DeterministicPdfLayoutNoiseFilter:
    """Remove repeated margin lines without learning document-specific terms."""

    top_margin_ratio: float = 0.10
    bottom_margin_ratio: float = 0.90
    minimum_repeated_pages: int = 3
    repeated_page_ratio: float = 0.50

    def filter_pages(self, pages: list[list[PdfTextLine]]) -> list[list[PdfTextLine]]:
        repeated = self._repeated_margin_signatures(pages)
        return [
            [
                line
                for line in page_lines
                if not self._is_standalone_page_number(line)
                and not self._is_repeated_margin_line(line, repeated)
            ]
            for page_lines in pages
        ]

    def _is_repeated_margin_line(self, line: PdfTextLine, repeated: dict[str, set[str]]) -> bool:
        margin_kind = self._margin_kind(line)
        return margin_kind is not None and _line_signature(line.text) in repeated[margin_kind]

    def _repeated_margin_signatures(self, pages: list[list[PdfTextLine]]) -> dict[str, set[str]]:
        signature_pages: dict[tuple[str, str], set[int]] = defaultdict(set)
        for page_lines in pages:
            for line in page_lines:
                margin_kind = self._margin_kind(line)
                signature = _line_signature(line.text)
                if margin_kind is None or len(signature) < 2:
                    continue
                signature_pages[(margin_kind, signature)].add(line.page)

        page_count = len(pages)
        threshold = max(
            self.minimum_repeated_pages,
            math.ceil(page_count * self.repeated_page_ratio),
        )
        repeated: dict[str, set[str]] = {"header": set(), "footer": set()}
        for (margin_kind, signature), seen_pages in signature_pages.items():
            if len(seen_pages) >= threshold:
                repeated[margin_kind].add(signature)
        return repeated

    def _margin_kind(self, line: PdfTextLine) -> str | None:
        if line.page_height <= 0:
            return None
        if line.bbox[3] <= line.page_height * self.top_margin_ratio:
            return "header"
        if line.bbox[1] >= line.page_height * self.bottom_margin_ratio:
            return "footer"
        return None

    def _is_standalone_page_number(self, line: PdfTextLine) -> bool:
        return self._margin_kind(line) is not None and bool(
            _PAGE_NUMBER_RE.fullmatch(_normalized_text(line.text))
        )


def _line_signature(text: str) -> str:
    normalized = _normalized_text(text)
    normalized = _EXPLICIT_PAGE_TOKEN_RE.sub("<page>", normalized)
    return re.sub(r"\s+", "", normalized).casefold()


def _normalized_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())
