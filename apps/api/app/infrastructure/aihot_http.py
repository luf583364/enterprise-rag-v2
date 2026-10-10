"""AIHOT uses the original governed, DNS-pinned HTTP transport."""

from collections.abc import Callable
from urllib.parse import urlencode

from app.domain.network_policy.targets import DestinationPolicy
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.skill_runtime.external_news import (
    AIHotReadError,
    AIHotReadInputV1,
    NEWS_MAX_RESPONSE_BYTES,
)
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed


class AIHotHttpReader:
    def __init__(
        self, destination: DestinationPolicy, client: GovernedHttpClient | None = None
    ) -> None:
        self.destination, self.client = destination, client or GovernedHttpClient()

    def read(self, request: AIHotReadInputV1, *, authorize: Callable[[], None]) -> bytes:
        path, params = request.request_parts()
        url = self.destination.base_url.rstrip("/") + path
        if params:
            url += "?" + urlencode(params)

        def authorize_transport():
            try:
                authorize()
            except PermissionError as exc:
                # Preserve authorization refusal through the shared transport's
                # OSError handler using its existing policy exception contract.
                raise EgressPolicyDenied(
                    getattr(exc, "code", "EXTERNAL_NEWS_SOURCE_DENIED")
                ) from exc

        try:
            return self.client.request_bytes(
                self.destination,
                url,
                method="GET",
                authorize=authorize_transport,
                timeout=20,
                max_bytes=NEWS_MAX_RESPONSE_BYTES,
                headers={
                    "Accept-Encoding": "identity",
                    "User-Agent": "enterprise-rag-v2/aihot-read-v1",
                },
            )
        except ProviderRequestFailed as exc:
            code = {
                429: "EXTERNAL_NEWS_RATE_LIMITED",
                503: "EXTERNAL_NEWS_UNAVAILABLE",
                304: "EXTERNAL_NEWS_CACHE_MISSING",
            }.get(
                exc.http_status,
                {
                    "MODEL_PROVIDER_TIMEOUT": "EXTERNAL_NEWS_TIMEOUT",
                    "MODEL_RESPONSE_TOO_LARGE": "EXTERNAL_NEWS_RESPONSE_TOO_LARGE",
                }.get(exc.code, "EXTERNAL_NEWS_REQUEST_FAILED"),
            )
            raise AIHotReadError(code) from exc
