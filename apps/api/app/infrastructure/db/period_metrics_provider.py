"""One bounded conditional read from the configured business platform."""

import json
from datetime import UTC, datetime
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import ssl
from urllib.parse import urlsplit

import httpx

from app.domain.analytics.period_dataset import (
    PERIOD_PATH,
    PeriodDelegation,
    PeriodOutsideCoverage,
    PeriodReceipt,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.db.sales_provider import sign_delegation


class PeriodSourceUnavailable(RuntimeError):
    code = "period_source_unavailable"


class PeriodMetricsProvider:
    def __init__(self, settings):
        url = urlsplit(settings.period_provider_url)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.path != PERIOD_PATH
            or url.query
            or url.fragment
            or not settings.period_provider_binding.strip()
        ):
            raise ValueError("invalid period provider binding")
        if not all(
            (
                settings.period_provider_ca,
                settings.period_provider_cert,
                settings.period_provider_key,
            )
        ):
            raise ValueError("missing period provider TLS configuration")
        self.url = settings.period_provider_url
        self.binding = settings.period_provider_binding
        self.tls = ssl.create_default_context(cafile=str(settings.period_provider_ca))
        self.tls.load_cert_chain(settings.period_provider_cert, settings.period_provider_key)
        if not settings.period_provider_signing_key:
            raise ValueError("missing node delegation key")
        self.signer = serialization.load_pem_private_key(
            settings.period_provider_signing_key.read_bytes(), password=None
        )
        if not isinstance(self.signer, Ed25519PrivateKey):
            raise ValueError("invalid node delegation key")
        self.cert_digest = (
            x509.load_pem_x509_certificate(settings.period_provider_cert.read_bytes())
            .fingerprint(hashes.SHA256())
            .hex()
        )

    async def fetch(self, payload):
        try:
            return await self._fetch(payload)
        except httpx.TimeoutException as exc:
            raise TimeoutError("period_source_timeout") from exc
        except httpx.NetworkError as exc:
            raise ConnectionError("period_source_unavailable") from exc

    async def _fetch(self, payload):
        claim = PeriodDelegation(
            body_hash=canonical_sha256(payload),
            certificate_sha256=self.cert_digest,
            issued_at=datetime.now(UTC),
            expires_at=payload["expires_at"],
        )
        headers = {
            "Accept-Encoding": "identity",
            "Authorization": "Bearer " + sign_delegation(claim, self.signer),
            "X-Request-ID": payload["request_id"],
        }
        async with httpx.AsyncClient(verify=self.tls, trust_env=False, timeout=8) as client:
            async with client.stream("POST", self.url, json=payload, headers=headers) as response:
                if response.status_code in {401, 403}:
                    raise PermissionError("period_provider_denied")
                if response.status_code == 504:
                    raise TimeoutError("period_source_timeout")
                if response.status_code in {502, 503}:
                    raise ConnectionError("period_source_unavailable")
                if (
                    response.status_code not in (200, 422)
                    or response.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise PeriodSourceUnavailable()
                body = bytearray()
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > 2_000_000:
                        raise PeriodSourceUnavailable()
                    body.extend(chunk)
        document = json.loads(body)
        if response.status_code == 422:
            if (
                isinstance(document, dict)
                and document.get("request_id") == payload["request_id"]
                and document.get("code") == "PERIOD_OUTSIDE_COVERAGE"
            ):
                raise PeriodOutsideCoverage()
            raise PeriodSourceUnavailable()
        return PeriodReceipt.model_validate(document)
