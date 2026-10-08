from __future__ import annotations

import pytest

from app.domain.web_search.ports import WebSearchQueryV1
from app.infrastructure.web_search.baidu_browser import (
    BaiduBrowserSearchProvider,
    BrowserSearchBlocked,
    _safe_public_result_url,
)


class _Session:
    def __init__(self, records=(), *, error: Exception | None = None) -> None:
        self.records = tuple(records)
        self.error = error
        self.calls = []

    def search(self, query, limit, timeout_ms, authorize):
        self.calls.append((query, limit, timeout_ms))
        authorize()
        if self.error is not None:
            raise self.error
        return self.records


def test_baidu_provider_keeps_only_direct_public_https_results() -> None:
    session = _Session(
        (
            {
                "title": "Python 文档",
                "url": "https://docs.python.org/3/",
                "snippet": "  Python   官方\n文档  ",
            },
            {
                "title": "百度跳转",
                "url": "https://www.baidu.com/link?url=opaque",
                "snippet": "不能作为直接来源",
            },
            {
                "title": "私网地址",
                "url": "https://127.0.0.1/admin",
                "snippet": "不能进入结果",
            },
        )
    )
    provider = BaiduBrowserSearchProvider(session=session)

    result = provider.search(
        WebSearchQueryV1(query="Python 官方文档", limit=5), authorize=lambda: None
    )

    assert [item.url for item in result.hits] == ["https://docs.python.org/3/"]
    assert result.hits[0].snippet == "Python 官方 文档"
    assert result.hits[0].content_fetched is False
    assert result.partial is True


def test_verification_page_is_reported_without_bypass() -> None:
    provider = BaiduBrowserSearchProvider(
        session=_Session(error=BrowserSearchBlocked("SEARCH_VERIFICATION_REQUIRED"))
    )

    with pytest.raises(BrowserSearchBlocked, match="SEARCH_VERIFICATION_REQUIRED"):
        provider.search(WebSearchQueryV1(query="Python 官方文档"), authorize=lambda: None)


@pytest.mark.parametrize(
    "url",
    (
        "http://example.com/",
        "https://localhost/",
        "https://10.0.0.2/",
        "https://[::1]/",
        "https://www.baidu.com/link?url=opaque",
        "https://user:pass@example.com/",
    ),
)
def test_unsafe_or_opaque_result_urls_are_rejected(url: str) -> None:
    assert _safe_public_result_url(url) is None


def test_query_contract_is_bounded_and_single_line() -> None:
    with pytest.raises(ValueError):
        WebSearchQueryV1(query="a\nb")
    with pytest.raises(ValueError):
        WebSearchQueryV1(query="x" * 257)
