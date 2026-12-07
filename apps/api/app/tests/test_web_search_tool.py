from __future__ import annotations

import pytest

from app.application.execution.web_search_tool import WebSearchDenied, WebSearchTool
from app.domain.web_search.ports import (
    WebSearchHitV1,
    WebSearchQueryV1,
    WebSearchResultV1,
)


class _Provider:
    def __init__(self) -> None:
        self.calls = 0

    def search(self, request, *, authorize):
        self.calls += 1
        authorize()
        return WebSearchResultV1(
            provider_id="baidu_browser",
            query=request.query,
            hits=(
                WebSearchHitV1(
                    rank=1,
                    title="Python 文档",
                    url="https://docs.python.org/3/",
                    snippet="Python 官方文档摘要",
                ),
            ),
        )


def test_disabled_search_makes_no_authorization_or_provider_call() -> None:
    provider = _Provider()
    authorized = False

    def authorize() -> None:
        nonlocal authorized
        authorized = True

    tool = WebSearchTool(provider, enabled=lambda: False)

    with pytest.raises(WebSearchDenied, match="WEB_SEARCH_DISABLED"):
        tool.search(WebSearchQueryV1(query="Python 官方文档"), authorize=authorize)

    assert provider.calls == 0
    assert authorized is False


def test_authorization_failure_happens_before_browser_search() -> None:
    provider = _Provider()

    def authorize() -> None:
        raise WebSearchDenied("WEB_SEARCH_NOT_AUTHORIZED")

    tool = WebSearchTool(provider, enabled=lambda: True)

    with pytest.raises(WebSearchDenied, match="WEB_SEARCH_NOT_AUTHORIZED"):
        tool.search(WebSearchQueryV1(query="Python 官方文档"), authorize=authorize)

    assert provider.calls == 0


@pytest.mark.parametrize(
    "query",
    (
        "password=secret123 搜索登录问题",
        "Authorization: Bearer abcdefghijklmnop",
        "api_key=abcdefghijklmnop",
    ),
)
def test_obvious_credentials_are_rejected_without_egress(query: str) -> None:
    provider = _Provider()
    tool = WebSearchTool(provider, enabled=lambda: True)

    with pytest.raises(WebSearchDenied, match="WEB_SEARCH_QUERY_SENSITIVE"):
        tool.search(WebSearchQueryV1(query=query), authorize=lambda: None)

    assert provider.calls == 0


def test_authorized_public_query_returns_bounded_search_metadata() -> None:
    provider = _Provider()
    authorizations = 0

    def authorize() -> None:
        nonlocal authorizations
        authorizations += 1

    result = WebSearchTool(provider, enabled=lambda: True).search(
        WebSearchQueryV1(query="  Python 官方文档  ", limit=3),
        authorize=authorize,
    )

    assert authorizations == 2
    assert provider.calls == 1
    assert result.query == "Python 官方文档"
    assert result.hits[0].content_fetched is False
