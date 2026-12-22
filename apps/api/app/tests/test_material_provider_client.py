"""Exercise the signed wire request and transport failure contract without network access."""

import asyncio
import hashlib
import json
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.domain.agent_run.material_lookup import MaterialFailure
from app.infrastructure.db.material_provider import MaterialsClient


def client(monkeypatch, handler):
    # Only the socket/TLS and deployment files are replaced. Sign and parse real bytes.
    instance = MaterialsClient.__new__(MaterialsClient)
    instance.tls = True
    instance.scope = SimpleNamespace(scope_ref="b" * 64)
    instance.endpoint = "https://127.0.0.1:8867"
    instance.signer = Ed25519PrivateKey.generate()
    cls = httpx.AsyncClient

    def build(**kwargs):
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        return cls(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", build)
    return instance


def test_sign_catalog(monkeypatch):
    def respond(request):
        assert str(request.url) == "https://127.0.0.1:8867/v1/materials/catalog"
        assert request.method == "GET" and request.content == b""
        headers = request.headers
        scope, issued, signature = headers["authorization"].removeprefix("Bearer ").split(".")
        assert (
            scope == "b" * 64
            and headers["x-request-id"] == "req"
            and headers["x-trace-id"] == "trace"
        )
        payload = [
            "materials/v1",
            scope,
            issued,
            "GET",
            "/v1/materials/catalog",
            "req",
            "trace",
            headers["x-deadline-at"],
            hashlib.sha256(b"").hexdigest(),
        ]
        instance.signer.public_key().verify(
            bytes.fromhex(signature), json.dumps(payload, separators=(",", ":")).encode()
        )
        raw = json.dumps(dict(release_id="a" * 64, rules_version="pp1")).encode()
        return httpx.Response(
            200, stream=httpx.ByteStream(raw), headers={"content-type": "application/json"}
        )

    instance = client(monkeypatch, respond)
    assert asyncio.run(instance.catalog("req", "trace")).release_id == "a" * 64


@pytest.mark.parametrize(
    "status,expected",
    [
        (301, "UNAVAILABLE"),
        (401, "DENIED"),
        (403, "DENIED"),
        (409, "CHANGED"),
        (422, "INVALID"),
        (503, "UNAVAILABLE"),
        (504, "TIMEOUT"),
        (200, "INVALID"),
    ],
)
def test_http_fail_closed(monkeypatch, status, expected):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            status, headers={"location": "https://other.invalid", "content-type": "text/html"}
        )

    with pytest.raises(MaterialFailure) as error:
        asyncio.run(client(monkeypatch, respond).catalog("req", "trace"))
    assert error.value.code == expected and len(calls) == 1


@pytest.mark.parametrize(
    "failure,code", [(httpx.ReadTimeout, "TIMEOUT"), (httpx.ConnectError, "UNAVAILABLE")]
)
def test_network_failure(monkeypatch, failure, code):
    def fail(request):
        raise failure("private diagnostic")

    with pytest.raises(MaterialFailure) as error:
        asyncio.run(client(monkeypatch, fail).catalog("req", "trace"))
    assert str(error.value) == code
