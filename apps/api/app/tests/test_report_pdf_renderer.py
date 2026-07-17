from __future__ import annotations

import threading
from pathlib import Path

import fitz
import pytest

from app.core.config import FeatureFlags
from app.infrastructure.reporting.pdf_renderer import (
    PdfRenderBusy,
    PdfRenderSecurityError,
    PdfRenderTimeout,
    PdfReportRenderer,
)


class FitxPdfDriver:
    def __init__(self, *, block: threading.Event | None = None) -> None:
        self.block = block
        self.calls = 0
        self.network_blocked = False
        self.header_template = ""
        self.footer_template = ""

    def render(
        self,
        html: str,
        output_path: Path,
        *,
        timeout_ms: int,
        header_template: str,
        footer_template: str,
    ) -> None:
        self.calls += 1
        self.network_blocked = True
        self.header_template = header_template
        self.footer_template = footer_template
        if self.block is not None:
            self.block.wait(timeout=2)
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "Sales report 33775.89")
        document.save(output_path)
        document.close()

    def health(self) -> tuple[bool, str]:
        return True, "ready"


class TimeoutDriver(FitxPdfDriver):
    def render(self, *args, **kwargs) -> None:
        raise TimeoutError("controlled timeout")


class MissingChromiumDriver(FitxPdfDriver):
    def health(self) -> tuple[bool, str]:
        return False, "chromium_missing"


def test_pdf_feature_flag_defaults_off(monkeypatch):
    monkeypatch.delenv("FF_V2_REPORT_PDF", raising=False)

    assert FeatureFlags(_env_file=None).report_pdf is False


def test_pdf_renderer_produces_valid_offline_pdf_with_header_footer_and_text():
    driver = FitxPdfDriver()
    renderer = PdfReportRenderer(driver=driver, timeout_seconds=5, max_concurrency=1)

    content = renderer.render(
        "<!doctype html><html><head><title>销售分析报告</title></head>"
        "<body><h1>销售分析报告</h1><p>33775.89</p></body></html>",
        expected_text=["33775.89"],
    )

    assert content.startswith(b"%PDF-")
    assert driver.network_blocked is True
    assert "销售分析报告" in driver.header_template
    assert "pageNumber" in driver.footer_template
    with fitz.open(stream=content, filetype="pdf") as document:
        assert document.page_count == 1
        assert "33775.89" in "".join(page.get_text() for page in document)


@pytest.mark.parametrize(
    "html",
    [
        '<script src="https://evil.example/x.js"></script>',
        '<img src="https://evil.example/pixel.png">',
        '<a href="file:///etc/passwd">bad</a>',
        '<a href="javascript:alert(1)">bad</a>',
        "<div onclick=\"fetch('https://evil.example')\">bad</div>",
    ],
)
def test_pdf_renderer_rejects_active_or_external_content(html: str):
    with pytest.raises(PdfRenderSecurityError):
        PdfReportRenderer(driver=FitxPdfDriver()).render(html)


def test_pdf_renderer_converts_timeout_to_controlled_error():
    with pytest.raises(PdfRenderTimeout, match="超时"):
        PdfReportRenderer(driver=TimeoutDriver(), timeout_seconds=1).render(
            "<!doctype html><p>safe</p>"
        )


def test_pdf_renderer_enforces_process_concurrency_limit():
    release = threading.Event()
    driver = FitxPdfDriver(block=release)
    renderer = PdfReportRenderer(
        driver=driver,
        timeout_seconds=2,
        max_concurrency=1,
        acquire_timeout_seconds=0.05,
    )
    first_error: list[Exception] = []

    def first_render() -> None:
        try:
            renderer.render("<!doctype html><p>first</p>")
        except Exception as exc:  # pragma: no cover - diagnostic capture
            first_error.append(exc)

    thread = threading.Thread(target=first_render)
    thread.start()
    while driver.calls == 0:
        pass
    try:
        with pytest.raises(PdfRenderBusy, match="并发"):
            renderer.render("<!doctype html><p>second</p>")
    finally:
        release.set()
        thread.join(timeout=2)

    assert first_error == []


def test_pdf_renderer_health_is_delegated_without_installing_a_browser():
    health = PdfReportRenderer(driver=FitxPdfDriver()).health_check()

    assert health.ready is True
    assert health.code == "ready"


def test_pdf_renderer_reports_missing_chromium_without_downloading_it():
    health = PdfReportRenderer(driver=MissingChromiumDriver()).health_check()

    assert health.ready is False
    assert health.code == "chromium_missing"
    assert "未安装" in health.message
