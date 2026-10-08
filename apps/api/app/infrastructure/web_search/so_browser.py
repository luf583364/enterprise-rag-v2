"""Fail-closed 360 Search page reader using a temporary local Chromium."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Protocol
from urllib.parse import urlencode, urlsplit, urlunsplit

from app.domain.web_search.ports import (
    MAX_SEARCH_RESULTS,
    WebSearchHitV1,
    WebSearchQueryV1,
    WebSearchResultV1,
)
from app.infrastructure.web_search.browser_common import (
    BrowserSearchBlocked,
    clean_search_text,
    safe_public_result_url,
)

_SEARCH_URL = "https://www.so.com/s"
_ALLOWED_NAVIGATION_HOSTS = frozenset({"www.so.com"})
_RESULT_SELECTOR = "li.res-list"
_BLOCK_MARKERS = ("验证码", "异常访问", "访问过于频繁")
_EMPTY_MARKERS = ("没有找到相关结果", "未找到相关结果")


class SoBrowserSession(Protocol):
    def search(
        self,
        query: str,
        limit: int,
        timeout_ms: int,
        authorize: Callable[[], None],
    ) -> Iterable[dict[str, str]]: ...


class SoBrowserSearchProvider:
    provider_id = "so_browser"

    def __init__(self, *, session: SoBrowserSession | None = None, timeout_ms: int = 8_000) -> None:
        if not 1_000 <= timeout_ms <= 30_000:
            raise ValueError("invalid browser search timeout")
        self._session = session or PlaywrightSoSession()
        self._timeout_ms = timeout_ms

    def search(
        self,
        request: WebSearchQueryV1,
        *,
        authorize: Callable[[], None],
    ) -> WebSearchResultV1:
        records = tuple(
            self._session.search(request.query, request.limit, self._timeout_ms, authorize)
        )
        hits: list[WebSearchHitV1] = []
        seen: set[str] = set()
        filtered = False
        for record in records:
            url = _safe_so_result_url(record.get("url", ""))
            title = clean_search_text(record.get("title", ""), 300)
            snippet = clean_search_text(record.get("snippet", ""), 1000)
            if url is None or not title or not snippet or url in seen:
                filtered = True
                continue
            seen.add(url)
            hits.append(
                WebSearchHitV1(
                    rank=len(hits) + 1,
                    title=title,
                    url=url,
                    snippet=snippet,
                )
            )
            if len(hits) == min(request.limit, MAX_SEARCH_RESULTS):
                break
        if records and not hits:
            raise BrowserSearchBlocked("SEARCH_RESULTS_UNSAFE")
        return WebSearchResultV1(
            provider_id=self.provider_id,
            query=request.query,
            hits=tuple(hits),
            partial=filtered,
        )


class PlaywrightSoSession:
    def search(
        self,
        query: str,
        limit: int,
        timeout_ms: int,
        authorize: Callable[[], None],
    ) -> tuple[dict[str, str], ...]:
        try:
            from playwright.sync_api import (
                Error as PlaywrightError,
                TimeoutError as PlaywrightTimeoutError,
                sync_playwright,
            )
        except ImportError:
            raise BrowserSearchBlocked("SEARCH_BROWSER_UNAVAILABLE") from None

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    context = browser.new_context(
                        accept_downloads=False,
                        java_script_enabled=False,
                        locale="zh-CN",
                        service_workers="block",
                    )
                    try:
                        page = context.new_page()

                        def route_request(route, request) -> None:
                            parts = urlsplit(request.url)
                            allowed = (
                                request.resource_type == "document"
                                and request.is_navigation_request()
                                and request.frame == page.main_frame
                                and parts.scheme == "https"
                                and (parts.hostname or "").lower() in _ALLOWED_NAVIGATION_HOSTS
                            )
                            if not allowed:
                                route.abort()
                                return
                            authorize()
                            route.continue_()

                        page.route("**/*", route_request)
                        authorize()
                        response = page.goto(
                            f"{_SEARCH_URL}?{urlencode({'q': query})}",
                            wait_until="domcontentloaded",
                            timeout=timeout_ms,
                        )
                        if response is None or response.status >= 400:
                            raise BrowserSearchBlocked("SEARCH_PROVIDER_REJECTED")
                        final = urlsplit(page.url)
                        if (
                            final.scheme != "https"
                            or (final.hostname or "").lower() not in _ALLOWED_NAVIGATION_HOSTS
                            or final.path != "/s"
                        ):
                            raise BrowserSearchBlocked("SEARCH_VERIFICATION_REQUIRED")
                        body = page.locator("body").inner_text(timeout=timeout_ms)[:8_000]
                        if any(marker in body for marker in _BLOCK_MARKERS):
                            raise BrowserSearchBlocked("SEARCH_VERIFICATION_REQUIRED")
                        nodes = page.locator(_RESULT_SELECTOR)
                        count = min(nodes.count(), max(limit * 4, limit))
                        records = tuple(
                            record
                            for index in range(count)
                            if (record := _read_record(nodes.nth(index))) is not None
                        )
                        if not records and not any(marker in body for marker in _EMPTY_MARKERS):
                            raise BrowserSearchBlocked("SEARCH_LAYOUT_UNAVAILABLE")
                        return records
                    finally:
                        context.close()
                finally:
                    browser.close()
        except BrowserSearchBlocked:
            raise
        except PlaywrightTimeoutError:
            raise BrowserSearchBlocked("SEARCH_TIMEOUT") from None
        except PlaywrightError:
            raise BrowserSearchBlocked("SEARCH_BROWSER_UNAVAILABLE") from None


def _read_record(node) -> dict[str, str] | None:
    title_node = node.locator(".res-title a, h3 a").first
    if title_node.count() == 0:
        return None
    return {
        "title": title_node.inner_text(timeout=1_000),
        "url": title_node.get_attribute("href") or "",
        "snippet": node.inner_text(timeout=1_000),
    }


def _safe_so_result_url(value: str) -> str | None:
    parts = urlsplit(value)
    if parts.scheme == "http":
        value = urlunsplit(("https", parts.netloc, parts.path, parts.query, ""))
    return safe_public_result_url(value)
