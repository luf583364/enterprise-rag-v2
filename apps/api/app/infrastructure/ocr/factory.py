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
from app.domain.ingestion.parsers.pdf_layout_noise import (
    DeterministicPdfLayoutNoiseFilter,
)
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.ingestion.parsers.text_parser import TextParser
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser

logger = logging.getLogger(__name__)


def build_pdf_text_parser(settings: Settings) -> PdfTextParser:
    layout_noise_filter = (
        DeterministicPdfLayoutNoiseFilter() if settings.flags.pdf_layout_noise_filter else None
    )
    return PdfTextParser(layout_noise_filter=layout_noise_filter)


def build_ocr_engine(settings: Settings) -> OcrEngine | None:
    if settings.flags.network_modes_v1:
        from app.infrastructure.llm.model_runtime_scope import PurposeOcrProxy

        # Published tasks resolve at use time; startup must not initialize an
        # unrelated legacy OCR model or trigger its optional model downloads.
        return PurposeOcrProxy()
    provider = settings.ocr_provider.strip().lower()
    if not provider:
        return None
    if provider in {"glm", "glm_ocr", "glm-ocr"}:
        if not settings.flags.glm_ocr_ingestion:
            logger.info("ocr_provider=glm_ocr but FF_V2_GLM_OCR_INGESTION is off")
            return None
        api_key = settings.ocr_api_key.get_secret_value().strip()
        if not api_key:
            logger.warning("ocr_provider=glm_ocr but OCR_API_KEY is missing; OCR disabled")
            return None
        from app.infrastructure.ocr.glm_ocr_engine import GlmOcrEngine

        return GlmOcrEngine(
            api_key=api_key,
            model=settings.ocr_model,
            base_url=settings.ocr_base_url,
            timeout_seconds=settings.ocr_timeout_seconds,
            max_file_size_bytes=settings.ocr_max_file_size_bytes,
        )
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


def build_advanced_pdf_parser(
    settings: Settings, *, allow_ocr: bool = True
) -> AdvancedPdfParser | None:
    ocr_engine = build_ocr_engine(settings) if allow_ocr else None
    table_extractor = build_pdf_table_extractor(settings)
    if ocr_engine is None and table_extractor is None:
        return None
    return AdvancedPdfParser(
        table_extractor=table_extractor,
        ocr_engine=ocr_engine,
        lang=settings.ocr_lang,
        text_parser=build_pdf_text_parser(settings),
    )


def build_parser_router(
    settings: Settings,
    *,
    allow_csv: bool = False,
    allow_ocr: bool = True,
) -> ParserRouter:
    """Text-first default; the advanced PDF parser replaces PdfTextParser only
    when an OCR engine or table extractor is configured + installed. Known
    image inputs still select an AdvancedPdfParser fallback so missing OCR is
    represented by the existing ``needs_ocr`` ingestion state."""
    advanced = build_advanced_pdf_parser(settings, allow_ocr=allow_ocr)
    pdf_parser = advanced if advanced is not None else build_pdf_text_parser(settings)
    parsers = [
        XlsxParser(
            enhanced_normalization=settings.flags.enhanced_xlsx_normalization,
        ),
        DocxParserReal(),
        pdf_parser,
    ]
    if advanced is None:
        # Keep the default PDF selection unchanged: PdfTextParser appears first.
        # This fallback only wins for image inputs and raises NeedsOcrError.
        parsers.append(AdvancedPdfParser(text_parser=pdf_parser, lang=settings.ocr_lang))
    if settings.flags.markdown_structural_ingestion:
        parsers.append(MarkdownParser())
    parsers.append(TextParser())
    return ParserRouter(parsers, allow_csv=allow_csv)
