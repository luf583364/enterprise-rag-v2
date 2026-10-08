"""Fail-closed Bing search-page reader using a temporary local Chromium."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Iterable
from typing import Protocol
from urllib.parse import parse_qs, urlencode, urlsplit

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

_SEARCH_URL = "https://www.bing.com/search"
_ALLOWED_NAVIGATION_HOSTS = frozenset({"www.bing.com", "cn.bing.com"})
_VERIFICATION_MARKERS = (
    "verify you are human",
    "unusual traffic",
    "请输入验证码",
    "安全验证",
)
_EMPTY_MARKERS = ("there are no results for", "没有与此相关的结果")
_RESULT_SELECTOR = "li.b_algo"
_QUESTION_PREFIX_RE = re.compile(r"^(?:请)?(?:帮我)?(?:查一下|查询一下|搜索一下|搜一下)[，,：:\s]*")
_CURRENT_WEATHER_RE = re.compile(
    r"^(?:今天|今日|现在|当前)?\s*(?P<location>[\u4e00-\u9fff]{2,20}?)(?:的)?"
    r"(?:今天|今日|现在|当前)?\s*天气(?:预报)?"
    r"(?:是什么样的|是什么|怎么样|如何|怎样)?(?:啊|呀|吗|呢)?[？?。！!]*$"
)


class BingBrowserSession(Protocol):
    def search(
        self,
        query: str,
        limit: int,
        timeout_ms: int,
        authorize: Callable[[], None],
    ) -> Iterable[dict[str, str]]: ...


class BingBrowserSearchProvider:
    provider_id = "bing_browser"

    def __init__(
        self,
        *,
        session: BingBrowserSession | None = None,
        timeout_ms: int = 8_000,
    ) -> None:
        if not 1_000 <= timeout_ms <= 30_000:
            raise ValueError("invalid browser search timeout")
        self._session = session or PlaywrightBingSession()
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
            url = _safe_bing_result_url(record.get("url", ""))
            title = clean_search_text(record.get("title", ""), 300)
            if url is None or not title or url in seen:
                filtered = True
                continue
            seen.add(url)
            hits.append(
                WebSearchHitV1(
                    rank=len(hits) + 1,
                    title=title,
                    url=url,
                    snippet=clean_search_text(record.get("snippet", ""), 1000),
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


class PlaywrightBingSession:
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
                            f"{_SEARCH_URL}?{urlencode({'q': _bing_query(query), 'count': limit, 'mkt': 'zh-CN', 'setlang': 'zh-hans', 'cc': 'CN'})}",
                            wait_until="domcontentloaded",
                            timeout=timeout_ms,
                        )
                        if response is None or response.status >= 400:
                            raise BrowserSearchBlocked("SEARCH_PROVIDER_REJECTED")
                        final = urlsplit(page.url)
                        if (
                            final.scheme != "https"
                            or (final.hostname or "").lower() not in _ALLOWED_NAVIGATION_HOSTS
                            or final.path != "/search"
                        ):
                            raise BrowserSearchBlocked("SEARCH_VERIFICATION_REQUIRED")
                        body = page.locator("body").inner_text(timeout=timeout_ms)[:8_000]
                        lowered = body.lower()
                        if any(marker in lowered for marker in _VERIFICATION_MARKERS):
                            raise BrowserSearchBlocked("SEARCH_VERIFICATION_REQUIRED")

                        nodes = page.locator(_RESULT_SELECTOR)
                        count = min(nodes.count(), max(limit * 4, limit))
                        records = tuple(
                            record
                            for index in range(count)
                            if (record := _read_record(nodes.nth(index))) is not None
                        )
                        if not records and not any(marker in lowered for marker in _EMPTY_MARKERS):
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
    title_node = node.locator("h2 a").first
    if title_node.count() == 0:
        return None
    snippet_node = node.locator(".b_caption p, p").first
    return {
        "title": title_node.inner_text(timeout=1_000),
        "url": title_node.get_attribute("href") or "",
        "snippet": snippet_node.inner_text(timeout=1_000) if snippet_node.count() else "",
    }


def _bing_query(query: str) -> str:
    """Avoid Bing's answer-card-only path while preserving the user's query."""

    candidate = _QUESTION_PREFIX_RE.sub("", query.strip())
    weather = _CURRENT_WEATHER_RE.fullmatch(candidate)
    if weather is not None:
        return f"{weather.group('location')}天气"
    return candidate


def _safe_bing_result_url(value: str) -> str | None:
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if host in _ALLOWED_NAVIGATION_HOSTS and parts.path.startswith(("/ck/", "/aclick")):
        values = parse_qs(parts.query).get("u", ())
        if len(values) != 1 or not values[0].startswith("a1") or len(values[0]) > 4096:
            return None
        encoded = values[0][2:]
        try:
            padding = "=" * (-len(encoded) % 4)
            value = base64.urlsafe_b64decode(encoded + padding).decode("utf-8", errors="strict")
        except (ValueError, UnicodeDecodeError):
            return None
    return safe_public_result_url(value)
