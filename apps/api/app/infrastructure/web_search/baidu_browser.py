"""Fail-closed Baidu search-page reader using a temporary local Chromium."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Protocol
from urllib.parse import urlencode, urlsplit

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

_SEARCH_URL = "https://www.baidu.com/s"
_ALLOWED_NAVIGATION_HOSTS = frozenset({"www.baidu.com", "wappass.baidu.com"})
_VERIFICATION_MARKERS = (
    "百度安全验证",
    "安全验证",
    "请输入验证码",
    "完成验证",
)
_EMPTY_MARKERS = ("没有找到相关结果", "抱歉没有找到")
_RESULT_SELECTOR = "#content_left .result, #content_left .result-op"
_SNIPPET_SELECTORS = (".c-abstract", ".content-right_8Zs40", ".c-span-last")


class BaiduBrowserSession(Protocol):
    def search(
        self,
        query: str,
        limit: int,
        timeout_ms: int,
        authorize: Callable[[], None],
    ) -> Iterable[dict[str, str]]: ...


class BaiduBrowserSearchProvider:
    provider_id = "baidu_browser"

    def __init__(
        self,
        *,
        session: BaiduBrowserSession | None = None,
        timeout_ms: int = 8_000,
    ) -> None:
        if not 1_000 <= timeout_ms <= 30_000:
            raise ValueError("invalid browser search timeout")
        self._session = session or PlaywrightBaiduSession()
        self._timeout_ms = timeout_ms

    def search(
        self,
        request: WebSearchQueryV1,
        *,
        authorize: Callable[[], None],
    ) -> WebSearchResultV1:
        records = tuple(
            self._session.search(
                request.query,
                request.limit,
                self._timeout_ms,
                authorize,
            )
        )
        hits: list[WebSearchHitV1] = []
        seen: set[str] = set()
        filtered = False
        for record in records:
            url = _safe_public_result_url(record.get("url", ""))
            title = _clean(record.get("title", ""), 300)
            if url is None or not title or url in seen:
                filtered = True
                continue
            seen.add(url)
            hits.append(
                WebSearchHitV1(
                    rank=len(hits) + 1,
                    title=title,
                    url=url,
                    snippet=_clean(record.get("snippet", ""), 1000),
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


class PlaywrightBaiduSession:
    """Uses no persistent profile, login, proxy, download or CAPTCHA bypass."""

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
                            f"{_SEARCH_URL}?{urlencode({'wd': query, 'rn': limit})}",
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
                        if any(marker in body for marker in _VERIFICATION_MARKERS):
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
    title_node = node.locator("h3 a").first
    if title_node.count() == 0:
        return None
    title = title_node.inner_text(timeout=1_000)
    url = (
        node.get_attribute("mu")
        or node.get_attribute("data-landurl")
        or title_node.get_attribute("data-landurl")
        or title_node.get_attribute("href")
        or ""
    )
    snippet = ""
    for selector in _SNIPPET_SELECTORS:
        candidate = node.locator(selector).first
        if candidate.count():
            snippet = candidate.inner_text(timeout=1_000)
            break
    return {"title": title, "url": url, "snippet": snippet}


def _safe_public_result_url(value: str) -> str | None:
    parts = urlsplit(value)
    if (parts.hostname or "").lower() == "www.baidu.com" and parts.path.startswith("/link"):
        return None
    return safe_public_result_url(value)


def _clean(value: str, limit: int) -> str:
    return clean_search_text(value, limit)
