"""Read-only news input and provider-reported result, never original-text proof."""

from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AwareDatetime, Field, field_validator, model_validator

from app.domain.query_routing.query_envelope import ContractModel

NEWS_CAPABILITY = "external_news_read"
NEWS_PERMISSION = "network.news.read"
NEWS_SOURCE_CAPABILITY = "external_news_public_read"
NEWS_GOAL = "knowledge.news.lookup"
NEWS_MAX_ELAPSED_MS = 20_000
NEWS_MAX_RESPONSE_BYTES = 1_048_576
NEWS_FAILURE_CODES = frozenset(
    {
        "EXTERNAL_NEWS_RATE_LIMITED",
        "EXTERNAL_NEWS_UNAVAILABLE",
        "EXTERNAL_NEWS_CACHE_MISSING",
        "EXTERNAL_NEWS_TIMEOUT",
        "EXTERNAL_NEWS_REQUEST_FAILED",
        "EXTERNAL_NEWS_RESPONSE_TOO_LARGE",
        "EXTERNAL_NEWS_CONTRACT_MISMATCH",
    }
)


class AIHotReadError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class AIHotReadInputV1(ContractModel):
    schema_version: Literal["aihot-read-input.v1"] = "aihot-read-input.v1"
    operation: Literal["latest", "search", "hot"]
    q: str | None = Field(default=None, min_length=2, max_length=200)
    window: Literal["24h", "7d"] = "24h"
    limit: int = Field(default=10, strict=True, ge=1, le=10)

    @field_validator("q")
    @classmethod
    def _trim_query(cls, value: str | None) -> str | None:
        if value is not None and value != value.strip():
            raise ValueError("public query must be trimmed")
        return value

    @model_validator(mode="after")
    def _operation_slots(self) -> "AIHotReadInputV1":
        if (self.operation == "search") != (self.q is not None):
            raise ValueError("only search requires a public topic")
        if self.operation == "hot" and (self.window != "24h" or self.limit != 10):
            raise ValueError("hot uses the upstream fixed top-ten operation")
        return self

    def request_parts(self) -> tuple[str, dict[str, str | int]]:
        if self.operation == "hot":
            return "/api/v1/hot-topics", {}
        params: dict[str, str | int] = {
            "mode": "selected",
            "by": "published",
            "window": self.window,
            "limit": self.limit,
        }
        if self.q is not None:
            params["q"] = self.q
        return "/api/v1/items", params


class ExternalNewsItemV1(ContractModel):
    item_id: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=1000)
    summary: str | None = Field(default=None, max_length=16000)
    source_name: str = Field(min_length=1, max_length=256)
    service_url: str = Field(max_length=2048)
    original_url: str = Field(max_length=2048)
    published_at: AwareDatetime | None = None
    discovered_at: AwareDatetime | None = None
    latest_at: AwareDatetime | None = None
    upstream_rank: int | None = Field(default=None, strict=True, ge=1, le=10)
    source_count: int | None = Field(default=None, strict=True, ge=0)
    signal_count: int | None = Field(default=None, strict=True, ge=0)
    source_names: tuple[Annotated[str, Field(min_length=1, max_length=256)], ...] = Field(
        default=(), max_length=128
    )
    title_basis: Literal["provider_generated"] = "provider_generated"
    summary_basis: Literal["provider_generated"] = "provider_generated"
    counts_basis: Literal["provider_reported"] = "provider_reported"

    @field_validator("service_url", "original_url")
    @classmethod
    def _safe_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("news URLs must be credential-free HTTPS")
        return value


class ExternalNewsResultsPayloadV1(ContractModel):
    payload_kind: Literal["external_news_results.v1"] = "external_news_results.v1"
    request: AIHotReadInputV1
    provider_id: Literal["aihot"] = "aihot"
    source_id: str = Field(min_length=1, max_length=256)
    retrieved_at: AwareDatetime
    response_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    items: tuple[ExternalNewsItemV1, ...] = Field(max_length=10)
    truncated: bool = False

    @model_validator(mode="after")
    def _closed(self) -> "ExternalNewsResultsPayloadV1":
        if len({item.item_id for item in self.items}) != len(self.items):
            raise ValueError("news item identities must be unique")
        if len({item.service_url for item in self.items}) != len(self.items):
            raise ValueError("news service URLs must be unique")
        if self.request.operation == "hot":
            if tuple(item.upstream_rank for item in self.items) != tuple(
                range(1, len(self.items) + 1)
            ):
                raise ValueError("hot rankings must retain the provider order")
            if any(item.latest_at is None for item in self.items):
                raise ValueError("hot results require upstream latestAt")
        elif len(self.items) > self.request.limit or any(
            item.discovered_at is None for item in self.items
        ):
            raise ValueError("item results require discoveredAt and the requested limit")
        return self
