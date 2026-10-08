from __future__ import annotations

import base64

import pytest

from app.domain.web_search.ports import WebSearchQueryV1
from app.infrastructure.web_search.bing_browser import BingBrowserSearchProvider, _bing_query
from app.infrastructure.web_search.browser_common import BrowserSearchBlocked


class _Session:
    def __init__(self, records=(), *, error: Exception | None = None) -> None:
        self.records = tuple(records)
        self.error = error

    def search(self, query, limit, timeout_ms, authorize):
        authorize()
        if self.error is not None:
            raise self.error
        return self.records


def test_bing_provider_keeps_only_direct_public_https_results() -> None:
    target = "https://docs.python.org/3/"
    redirect = "https://www.bing.com/ck/a?u=a1" + base64.urlsafe_b64encode(
        target.encode()
    ).decode().rstrip("=")
    provider = BingBrowserSearchProvider(
        session=_Session(
            (
                {"title": "Python 文档", "url": redirect, "snippet": " 官方 文档 "},
                {"title": "未知跳转", "url": "https://www.bing.com/ck/a?x=1", "snippet": "忽略"},
                {"title": "私网", "url": "https://127.0.0.1/admin", "snippet": "忽略"},
            )
        )
    )

    result = provider.search(WebSearchQueryV1(query="Python 官方文档"), authorize=lambda: None)

    assert result.provider_id == "bing_browser"
    assert [item.url for item in result.hits] == ["https://docs.python.org/3/"]
    assert result.hits[0].snippet == "官方 文档"
    assert result.hits[0].content_fetched is False
    assert result.partial is True


def test_bing_compacts_current_weather_question_for_search_page() -> None:
    assert _bing_query("今天南京的天气是什么样的啊？") == "南京天气"
    assert _bing_query("请帮我查一下今天上海天气") == "上海天气"
    assert _bing_query("今天 OpenAI 发布了什么") == "今天 OpenAI 发布了什么"


def test_bing_verification_is_reported_without_bypass() -> None:
    provider = BingBrowserSearchProvider(
        session=_Session(error=BrowserSearchBlocked("SEARCH_VERIFICATION_REQUIRED"))
    )

    with pytest.raises(BrowserSearchBlocked, match="SEARCH_VERIFICATION_REQUIRED"):
        provider.search(WebSearchQueryV1(query="Python 官方文档"), authorize=lambda: None)
