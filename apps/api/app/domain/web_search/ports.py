"""Provider-neutral, bounded contracts for public web search."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, Protocol
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.query_envelope import ContractModel

WEB_SEARCH_CONTRACT_VERSION = "web-search.v1"
MAX_SEARCH_QUERY_CHARS = 256
MAX_SEARCH_RESULTS = 5


class WebSearchQueryV1(ContractModel):
    contract_version: Literal["web-search.v1"] = WEB_SEARCH_CONTRACT_VERSION
    query: str = Field(min_length=2, max_length=MAX_SEARCH_QUERY_CHARS)
    limit: int = Field(default=5, ge=1, le=MAX_SEARCH_RESULTS)

    @field_validator("query")
    @classmethod
    def _plain_single_line_query(cls, value: str) -> str:
        value = value.strip()
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("search query must be plain single-line text")
        return value


class WebSearchHitV1(ContractModel):
    rank: int = Field(ge=1, le=MAX_SEARCH_RESULTS)
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=2048)
    snippet: str = Field(default="", max_length=1000)
    # Search-page snippets are discovery metadata. Evidence may only claim
    # original-page coverage after a separately governed fetch.
    content_fetched: Literal[False] = False

    @field_validator("title", "snippet")
    @classmethod
    def _normalize_text(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("url")
    @classmethod
    def _https_public_candidate(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("search result URL must be credential-free HTTPS")
        return value


class WebSearchResultV1(ContractModel):
    contract_version: Literal["web-search.v1"] = WEB_SEARCH_CONTRACT_VERSION
    provider_id: Literal["baidu_browser", "bing_browser", "so_browser"]
    query: str = Field(min_length=2, max_length=MAX_SEARCH_QUERY_CHARS)
    hits: tuple[WebSearchHitV1, ...] = Field(max_length=MAX_SEARCH_RESULTS)
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    partial: bool = False

    @model_validator(mode="after")
    def _ranked_unique_results(self) -> "WebSearchResultV1":
        if self.fetched_at.tzinfo is None or self.fetched_at.utcoffset() is None:
            raise ValueError("search timestamp must be timezone-aware")
        if tuple(item.rank for item in self.hits) != tuple(range(1, len(self.hits) + 1)):
            raise ValueError("search results must use contiguous ranks")
        if len({item.url for item in self.hits}) != len(self.hits):
            raise ValueError("search result URLs must be unique")
        return self


class WebSearchProvider(Protocol):
    def search(
        self,
        request: WebSearchQueryV1,
        *,
        authorize: Callable[[], None],
    ) -> WebSearchResultV1: ...
