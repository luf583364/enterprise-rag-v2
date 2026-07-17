"""Offline Playwright PDF rendering for frozen business reports."""

from __future__ import annotations

import html as html_module
import re
import tempfile
import threading
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Protocol

import fitz

_ACTIVE_TAGS = {"script", "iframe", "object", "embed", "link", "base"}
_RESOURCE_ATTRIBUTES = {"src", "href", "action", "formaction", "poster"}
_EXTERNAL_SCHEMES = (
    "http:",
    "https:",
    "file:",
    "ftp:",
    "ws:",
    "wss:",
    "javascript:",
    "data:text/html",
    "//",
)
_URL_PATTERN = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)


class PdfRenderError(RuntimeError):
    """Base class for controlled PDF failures."""


class PdfRenderSecurityError(PdfRenderError):
    pass


class PdfRenderTimeout(PdfRenderError):
    pass


class PdfRenderBusy(PdfRenderError):
    pass


class PdfRendererUnavailable(PdfRenderError):
    pass


class PdfRenderValidationError(PdfRenderError):
    pass


@dataclass(frozen=True)
class PdfRendererHealth:
    ready: bool
    code: str
    message: str


class PdfBrowserDriver(Protocol):
    def render(
        self,
        html: str,
        output_path: Path,
        *,
        timeout_ms: int,
        header_template: str,
        footer_template: str,
    ) -> None: ...

    def health(self) -> tuple[bool, str]: ...


class PlaywrightChromiumDriver:
    """Lazy Playwright adapter; importing it never installs a browser."""

    def render(
        self,
        html: str,
        output_path: Path,
        *,
        timeout_ms: int,
        header_template: str,
        footer_template: str,
    ) -> None:
        try:
            from playwright.sync_api import (
                Error as PlaywrightError,
                TimeoutError as PlaywrightTimeoutError,
                sync_playwright,
            )
        except ImportError as exc:
            raise PdfRendererUnavailable("Playwright 未安装，请先安装后端依赖") from exc

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    context = browser.new_context(service_workers="block")
                    try:
                        context.route(
                            "**/*",
                            lambda route: route.abort(error_code="blockedbyclient"),
                        )
                        page = context.new_page()
                        page.set_default_timeout(timeout_ms)
                        page.emulate_media(media="print")
                        page.set_content(html, wait_until="load", timeout=timeout_ms)
                        page.pdf(
                            path=str(output_path),
                            format="A4",
                            print_background=True,
                            display_header_footer=True,
                            header_template=header_template,
                            footer_template=footer_template,
                            margin={
                                "top": "20mm",
                                "right": "14mm",
                                "bottom": "18mm",
                                "left": "14mm",
                            },
                            prefer_css_page_size=True,
                        )
                    finally:
                        context.close()
                finally:
                    browser.close()
        except PlaywrightTimeoutError as exc:
            raise PdfRenderTimeout("PDF 生成超时，请稍后重试") from exc
        except PlaywrightError as exc:
            message = str(exc).lower()
            if "executable doesn't exist" in message or "browser_type.launch" in message:
                raise PdfRendererUnavailable(
                    "Chromium 未安装，请运行 python -m playwright install chromium"
                ) from exc
            raise PdfRenderError("Chromium PDF 渲染失败") from exc

    def health(self) -> tuple[bool, str]:
        try:
            from playwright.sync_api import Error as PlaywrightError, sync_playwright
        except ImportError:
            return False, "playwright_missing"
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                browser.close()
        except PlaywrightError:
            return False, "chromium_missing"
        return True, "ready"


class PdfReportRenderer:
    """Render and validate one PDF inside an isolated temporary directory."""

    def __init__(
        self,
        *,
        driver: PdfBrowserDriver | None = None,
        timeout_seconds: float = 30,
        max_concurrency: int = 2,
        acquire_timeout_seconds: float = 1,
        max_file_size_bytes: int = 25 * 1024 * 1024,
    ) -> None:
        if timeout_seconds <= 0 or max_concurrency <= 0:
            raise ValueError("PDF timeout and concurrency must be positive")
        self._driver = driver or PlaywrightChromiumDriver()
        self.timeout_seconds = timeout_seconds
        self.acquire_timeout_seconds = acquire_timeout_seconds
        self.max_file_size_bytes = max_file_size_bytes
        self._semaphore = threading.BoundedSemaphore(max_concurrency)

    def render(self, html: str | bytes, *, expected_text: list[str] | None = None) -> bytes:
        document = html.decode("utf-8") if isinstance(html, bytes) else html
        title = _validate_offline_html(document)
        acquired = self._semaphore.acquire(timeout=self.acquire_timeout_seconds)
        if not acquired:
            raise PdfRenderBusy("PDF 生成并发已满，请稍后重试")
        started = time.monotonic()
        try:
            with tempfile.TemporaryDirectory(prefix="enterprise-report-pdf-") as temp_dir:
                output_path = Path(temp_dir) / "report.pdf"
                try:
                    self._driver.render(
                        document,
                        output_path,
                        timeout_ms=max(1, int(self.timeout_seconds * 1000)),
                        header_template=_header_template(title),
                        footer_template=_footer_template(),
                    )
                except TimeoutError as exc:
                    raise PdfRenderTimeout("PDF 生成超时，请稍后重试") from exc
                if time.monotonic() - started > self.timeout_seconds:
                    raise PdfRenderTimeout("PDF 生成超时，请稍后重试")
                content = output_path.read_bytes() if output_path.is_file() else b""
                self._validate_pdf(content, expected_text or [])
                return content
        finally:
            self._semaphore.release()

    def health_check(self) -> PdfRendererHealth:
        ready, code = self._driver.health()
        messages = {
            "ready": "Playwright Chromium 可用",
            "playwright_missing": "Playwright 依赖未安装",
            "chromium_missing": "Playwright Chromium 未安装",
        }
        return PdfRendererHealth(
            ready=ready,
            code=code,
            message=messages.get(code, "PDF 渲染器不可用"),
        )

    def _validate_pdf(self, content: bytes, expected_text: list[str]) -> None:
        if not content.startswith(b"%PDF-"):
            raise PdfRenderValidationError("PDF 文件结构无效")
        if len(content) > self.max_file_size_bytes:
            raise PdfRenderValidationError("PDF 文件超过大小上限，请缩小范围后重试")
        try:
            with fitz.open(stream=content, filetype="pdf") as document:
                if document.page_count < 1:
                    raise PdfRenderValidationError("PDF 没有可用页面")
                text = "".join(page.get_text() for page in document)
        except PdfRenderValidationError:
            raise
        except Exception as exc:
            raise PdfRenderValidationError("PDF 文件无法验证") from exc
        normalized = "".join(text.split())
        for expected in expected_text:
            if expected and "".join(str(expected).split()) not in normalized:
                raise PdfRenderValidationError("PDF 关键内容校验失败")


class _OfflineHtmlPolicyParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered_tag = tag.lower()
        if lowered_tag in _ACTIVE_TAGS:
            raise PdfRenderSecurityError(f"PDF HTML 禁止标签：{lowered_tag}")
        if lowered_tag == "title":
            self._in_title = True
        for name, value in attrs:
            lowered_name = name.lower()
            text = (value or "").strip()
            if lowered_name.startswith("on"):
                raise PdfRenderSecurityError("PDF HTML 禁止事件处理器")
            if lowered_name in _RESOURCE_ATTRIBUTES and _is_external(text):
                raise PdfRenderSecurityError("PDF HTML 禁止外部资源")
            if lowered_name == "style":
                for match in _URL_PATTERN.finditer(text):
                    if _is_external(match.group(2).strip()):
                        raise PdfRenderSecurityError("PDF HTML 禁止外部 CSS 资源")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)


def _validate_offline_html(document: str) -> str:
    parser = _OfflineHtmlPolicyParser()
    try:
        parser.feed(document)
        parser.close()
    except PdfRenderSecurityError:
        raise
    except Exception as exc:
        raise PdfRenderSecurityError("PDF HTML 结构无效") from exc
    return "".join(parser.title_parts).strip() or "业务分析报告"


def _is_external(value: str) -> bool:
    lowered = value.strip().lower()
    return lowered.startswith(_EXTERNAL_SCHEMES)


def _header_template(title: str) -> str:
    safe_title = html_module.escape(title, quote=True)
    return f'<div style="width:100%;font-size:8px;color:#657169;padding:0 14mm;">{safe_title}</div>'


def _footer_template() -> str:
    return (
        '<div style="width:100%;font-size:8px;color:#657169;padding:0 14mm;'
        'text-align:right;">第 <span class="pageNumber"></span> / '
        '<span class="totalPages"></span> 页</div>'
    )
