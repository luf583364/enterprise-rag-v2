from pathlib import Path

import fitz
import yaml

from app.core.config import FeatureFlags, Settings
from app.domain.ingestion.parsers.pdf_layout_noise import (
    DeterministicPdfLayoutNoiseFilter,
    PdfTextLine,
)
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser
from app.infrastructure.ocr.factory import build_advanced_pdf_parser, build_parser_router

PDF_TYPE = "application/pdf"


def test_repeated_margin_lines_and_page_numbers_are_removed() -> None:
    pages = []
    for page_number in range(1, 5):
        pages.append(
            [
                _line("ACME Carbon Fiber Project", page_number, y0=20, y1=32),
                _line(f"Unique body evidence {page_number}", page_number, y0=180, y1=195),
                _line(str(page_number), page_number, y0=780, y1=792),
            ]
        )

    filtered = DeterministicPdfLayoutNoiseFilter().filter_pages(pages)

    assert [[line.text for line in page] for page in filtered] == [
        [f"Unique body evidence {page_number}"] for page_number in range(1, 5)
    ]


def test_one_off_margin_text_and_repeated_body_text_are_preserved() -> None:
    pages = [
        [
            _line("Executive summary", 1, y0=20, y1=32),
            _line("Shared table heading", 1, y0=180, y1=195),
        ],
        [
            _line("Shared table heading", 2, y0=180, y1=195),
            _line("Second page evidence", 2, y0=220, y1=235),
        ],
        [
            _line("Shared table heading", 3, y0=180, y1=195),
            _line("Third page evidence", 3, y0=220, y1=235),
        ],
    ]

    filtered = DeterministicPdfLayoutNoiseFilter().filter_pages(pages)
    text = [line.text for page in filtered for line in page]

    assert "Executive summary" in text
    assert text.count("Shared table heading") == 3


def test_two_page_document_does_not_guess_repeated_header() -> None:
    pages = [
        [_line("Repeated title", 1, y0=20, y1=32), _line("Body one", 1, y0=180, y1=195)],
        [_line("Repeated title", 2, y0=20, y1=32), _line("Body two", 2, y0=180, y1=195)],
    ]

    filtered = DeterministicPdfLayoutNoiseFilter().filter_pages(pages)

    assert all(page[0].text == "Repeated title" for page in filtered)


def test_pdf_parser_filter_is_enabled_path_and_disabled_path_is_rollback(
    tmp_path: Path,
) -> None:
    path = _repeated_header_pdf(tmp_path)
    parse_args = {
        "file_id": "file-1",
        "file_name": "project.pdf",
        "content_type": PDF_TYPE,
    }

    legacy = PdfTextParser().parse(str(path), **parse_args)
    governed = PdfTextParser(layout_noise_filter=DeterministicPdfLayoutNoiseFilter()).parse(
        str(path), **parse_args
    )

    assert all("ACME Carbon Fiber Project" in block.text for block in legacy.blocks)
    assert all("ACME Carbon Fiber Project" not in block.text for block in governed.blocks)
    assert [block.page for block in governed.blocks] == [1, 2, 3, 4]
    assert all("Unique body evidence" in block.text for block in governed.blocks)


def test_pdf_layout_noise_flag_defaults_off_and_wires_both_pdf_paths(
    monkeypatch,
) -> None:
    # The local verification profile intentionally enables this feature in
    # the repository-root .env.  Pin the process environment here so the
    # default-off assertion remains isolated from that operator setting.
    monkeypatch.setenv("FF_V2_PDF_LAYOUT_NOISE_FILTER", "false")
    assert FeatureFlags(_env_file=None).pdf_layout_noise_filter is False
    legacy = build_parser_router(Settings(_env_file=None)).select(PDF_TYPE, "x.pdf")
    assert isinstance(legacy, PdfTextParser)
    assert legacy._layout_noise_filter is None

    monkeypatch.setenv("FF_V2_PDF_LAYOUT_NOISE_FILTER", "true")
    governed = build_parser_router(Settings(_env_file=None)).select(PDF_TYPE, "x.pdf")
    assert isinstance(governed, PdfTextParser)
    assert isinstance(governed._layout_noise_filter, DeterministicPdfLayoutNoiseFilter)

    advanced = build_advanced_pdf_parser(Settings(pdf_table_provider="pymupdf", _env_file=None))
    assert advanced is not None
    assert isinstance(advanced._text._layout_noise_filter, DeterministicPdfLayoutNoiseFilter)


def test_pdf_layout_noise_flag_is_declared_on_safe_config_surfaces() -> None:
    root = Path(__file__).resolve().parents[4]
    example_env = (root / ".env.example").read_text(encoding="utf-8")
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert "FF_V2_PDF_LAYOUT_NOISE_FILTER=false" in example_env
    assert example_yaml["feature_flags"]["pdf_layout_noise_filter"] is False


def _line(text: str, page: int, *, y0: float, y1: float) -> PdfTextLine:
    return PdfTextLine(
        text=text,
        page=page,
        bbox=(72.0, y0, 520.0, y1),
        page_width=595.0,
        page_height=842.0,
    )


def _repeated_header_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "repeated-header.pdf"
    document = fitz.open()
    for page_number in range(1, 5):
        page = document.new_page()
        page.insert_text((72, 28), "ACME Carbon Fiber Project")
        page.insert_text(
            (72, 180),
            f"Unique body evidence {page_number} contains enough searchable text.",
        )
        page.insert_text((290, 820), str(page_number))
    document.save(path)
    document.close()
    return path
