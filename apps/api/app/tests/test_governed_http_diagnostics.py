"""Safe transport phase diagnostics; fake DNS/socket/response only, no network."""

import json
import logging
import socket
from types import SimpleNamespace

import pytest

from app.core.logging import JsonFormatter
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure import governed_http as http
from app.tests.test_governed_http import policy


@pytest.fixture
def transport(monkeypatch):
    state = SimpleNamespace(
        stage=None,
        error=TimeoutError,
        clock=100.0,
        status=200,
        body=[b'{"ok":true}', b""],
        connects=0,
    )

    def fail(stage):
        if state.stage == stage:
            state.clock = 100.25
            raise state.error("private upstream diagnostic must never appear")

    class Response:
        @property
        def status(self):
            return state.status

        def getheader(self, _name, default=None):
            return default

        def read1(self, _size):
            if not state.body:
                fail("body")
                return b""
            return state.body.pop(0)

        def close(self):
            pass

    class Connection:
        def __init__(self, *_):
            self.sock = SimpleNamespace(settimeout=lambda *_: None, shutdown=lambda *_: None)

        def connect(self):
            state.connects += 1
            fail("connect")

        def request(self, *_args, **_kwargs):
            fail("send")

        def getresponse(self):
            fail("headers")
            return Response()

        def close(self):
            pass

    def resolve(*_):
        fail("dns")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]

    monkeypatch.setattr(http, "_resolve", resolve)
    monkeypatch.setattr(http, "_PinnedHTTPSConnection", Connection)
    monkeypatch.setattr(http.time, "monotonic", lambda: state.clock)
    monkeypatch.setattr(
        http,
        "Timer",
        lambda *_: SimpleNamespace(
            daemon=False,
            start=lambda: None,
            cancel=lambda: None,
        ),
    )
    return state


def send(*, stream=False, authorize=lambda: None):
    client = http.GovernedHttpClient(request_id="synthetic-request-42")
    args = (policy(), "https://models.example.test/v1/private-path?private-query=1")
    kwargs = dict(
        authorize=authorize,
        payload={"text": "private attachment content"},
        headers={"Authorization": "Bearer private-key"},
    )
    if stream:
        return list(client.stream_json(*args, protocol="sse", **kwargs))
    return client.request_json(*args, **kwargs)


@pytest.mark.parametrize("stage", ["dns", "connect", "send", "headers", "body"])
@pytest.mark.parametrize(
    "error,code",
    [
        (TimeoutError, "MODEL_PROVIDER_TIMEOUT"),
        (OSError, "MODEL_PROVIDER_REJECTED"),
    ],
)
def test_transport_failures_log_phase_timing_bytes_without_content(
    transport,
    caplog,
    stage,
    error,
    code,
):
    transport.stage, transport.error = stage, error
    transport.body = [b"private response bytes"]
    with caplog.at_level(logging.WARNING, logger=http.__name__):
        with pytest.raises(http.ProviderRequestFailed) as caught:
            send()
    assert str(caught.value) == caught.value.code == code
    records = [record for record in caplog.records if record.name == http.__name__]
    assert len(records) == 1
    record = records[0]
    logged = json.loads(JsonFormatter().format(record))
    expected_bytes = len(b"private response bytes") if stage == "body" else 0
    assert logged["request_id"] == "synthetic-request-42"
    assert f"stage={stage} elapsed_ms=250 response_bytes={expected_bytes}" in logged["message"]
    assert "exception" not in logged
    for private in ["models.example.test", "private", "Authorization", "Bearer"]:
        assert private not in json.dumps(logged)


@pytest.mark.parametrize("stream", [False, True])
def test_decode_errors_preserve_error_code_and_log_only_byte_count(transport, caplog, stream):
    body = b"data: private-invalid-json\n\n" if stream else b"private-invalid-json"
    transport.body = [body, b""]
    with caplog.at_level(logging.WARNING, logger=http.__name__):
        with pytest.raises(http.ProviderRequestFailed, match="MODEL_PROVIDER_REJECTED"):
            send(stream=stream)
    assert len(caplog.records) == 1
    assert "stage=decode" in caplog.text
    assert f"response_bytes={len(body)}" in caplog.text
    assert "private" not in caplog.text


def test_http_status_and_incomplete_stream_keep_existing_failure_semantics(transport, caplog):
    transport.status = 429
    with pytest.raises(http.ProviderRequestFailed) as caught:
        send()
    assert caught.value.http_status == 429
    assert caught.value.code == "MODEL_PROVIDER_REJECTED"
    assert "stage=headers" in caplog.text and "http_status=429" in caplog.text
    caplog.clear()
    transport.status, transport.body = 200, [b'data: {"ok":true}\n\n', b""]
    with pytest.raises(http.ProviderRequestFailed, match="MODEL_STREAM_INCOMPLETE"):
        send(stream=True)
    assert len(caplog.records) == 1 and "stage=decode" in caplog.text


@pytest.mark.parametrize("denied_check", [1, 2])
def test_authorization_denials_are_not_relabelled_or_logged_as_transport_failure(
    transport,
    caplog,
    denied_check,
):
    checks = 0

    def authorize():
        nonlocal checks
        checks += 1
        if checks == denied_check:
            raise EgressPolicyDenied("private policy refusal")

    with pytest.raises(EgressPolicyDenied, match="private policy refusal"):
        send(authorize=authorize)
    assert transport.connects == 0
    assert not caplog.records


@pytest.mark.parametrize("slow_check", [1, 2])
def test_authorization_budget_exhaustion_is_not_reported_as_dns(transport, caplog, slow_check):
    checks = 0

    def authorize():
        nonlocal checks
        checks += 1
        if checks == slow_check:
            transport.clock += 11

    with pytest.raises(http.ProviderRequestFailed, match="MODEL_PROVIDER_TIMEOUT"):
        send(authorize=authorize)
    assert transport.connects == 0
    assert "stage=authorize" in caplog.text
    assert "stage=dns" not in caplog.text
