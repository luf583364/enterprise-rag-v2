"""Build TM-3 advanced-PDF parsers + the parser router from Settings.

Both engines are config seams. PyMuPDF table extraction uses the core PDF
dependency; pdfplumber and OCR remain optional extras. If a configured provider
is unavailable, ingestion keeps the text-first + needs_ocr default unchanged.
"""

from __future__ import annotations

import logging

from app.core.config import Settings
from app.domain.ingestion.parsers.advanced import (
    AdvancedPdfParser,
    OcrEngine,
    PdfTableExtractor,
)
from app.domain.ingestion.parsers.docx_parser import DocxParserReal
from app.domain.ingestion.parsers.markdown_parser import MarkdownParser
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.ingestion.parsers.text_parser import TextParser
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser

logger = logging.getLogger(__name__)


def build_ocr_engine(settings: Settings) -> OcrEngine | None:
    provider = settings.ocr_provider.strip().lower()
    if not provider:
        return None
    if provider == "rapidocr":
        try:
            from app.infrastructure.ocr.rapidocr_engine import RapidOcrEngine  # noqa: I001

            return RapidOcrEngine(lang=settings.ocr_lang)
        except ImportError:
            logger.warning("ocr_provider=rapidocr but engine/deps missing; OCR disabled")
            return None
    logger.warning("unknown ocr_provider=%r; OCR disabled", provider)
    return None


def build_pdf_table_extractor(settings: Settings) -> PdfTableExtractor | None:
    provider = settings.pdf_table_provider.strip().lower()
    if not provider:
        return None
    if provider == "pymupdf":
        try:
            from app.infrastructure.ocr.pymupdf_extractor import PymupdfTableExtractor

            return PymupdfTableExtractor()
        except ImportError:
            logger.warning(
                "pdf_table_provider=pymupdf but dependency missing; table extract disabled"
            )
            return None
    if provider == "pdfplumber":
        try:
            from app.infrastructure.ocr.pdfplumber_extractor import PdfplumberTableExtractor

            return PdfplumberTableExtractor()
        except ImportError:
            logger.warning("pdf_table_provider=pdfplumber but deps missing; table extract disabled")
            return None
    logger.warning("unknown pdf_table_provider=%r; table extract disabled", provider)
    return None


def build_advanced_pdf_parser(settings: Settings) -> AdvancedPdfParser | None:
    ocr_engine = build_ocr_engine(settings)
    table_extractor = build_pdf_table_extractor(settings)
    if ocr_engine is None and table_extractor is None:
        return None
    return AdvancedPdfParser(
        table_extractor=table_extractor, ocr_engine=ocr_engine, lang=settings.ocr_lang
    )


def build_parser_router(settings: Settings) -> ParserRouter:
    """Text-first default; the advanced PDF parser replaces PdfTextParser only
    when an OCR engine or table extractor is configured + installed."""
    advanced = build_advanced_pdf_parser(settings)
    pdf_parser = advanced if advanced is not None else PdfTextParser()
    parsers = [XlsxParser(), DocxParserReal(), pdf_parser]
    if settings.flags.markdown_structural_ingestion:
        parsers.append(MarkdownParser())
    parsers.append(TextParser())
    return ParserRouter(parsers)
