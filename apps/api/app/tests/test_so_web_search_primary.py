from __future__ import annotations

from app.domain.web_search.ports import WebSearchQueryV1
from app.infrastructure.web_search.so_browser import SoBrowserSearchProvider


class _Session:
    def search(self, query, limit, timeout_ms, authorize):
        del query, limit, timeout_ms
        authorize()
        return (
            {
                "title": "南京天气预报",
                "url": "http://tianqi.so.com/weather/101190101",
                "snippet": "今天 09 / 18 阴转多云 22~25℃",
            },
            {
                "title": "不安全结果",
                "url": "http://127.0.0.1/weather",
                "snippet": "忽略",
            },
        )


def test_so_provider_returns_only_public_https_results() -> None:
    result = SoBrowserSearchProvider(session=_Session()).search(
        WebSearchQueryV1(query="南京天气"),
        authorize=lambda: None,
    )

    assert result.provider_id == "so_browser"
    assert len(result.hits) == 1
    assert result.hits[0].url == "https://tianqi.so.com/weather/101190101"
    assert "22~25℃" in result.hits[0].snippet
    assert result.partial is True
