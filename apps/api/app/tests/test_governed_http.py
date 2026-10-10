"""Exercise DNS, socket and response boundaries with synthetic local data only."""

import json
import socket
import socketserver
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import BoundedSemaphore, Event, Thread

import pytest

from app.domain.network_policy.targets import DestinationDenied, DestinationPolicy
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure import governed_http as http


def policy(**changes):
    return DestinationPolicy.model_validate(
        {
            "destination_id": "synthetic",
            "destination_revision": 1,
            "display_name": "Synthetic provider",
            "network_mode": "connected",
            "base_url": "https://models.example.test/v1",
            **changes,
        }
    )


@pytest.mark.parametrize("stream", [False, True])
def test_second_authorization_denial_survives_transport_and_opens_no_socket(monkeypatch, stream):
    checks = []

    def authorize():
        checks.append(1)
        if len(checks) == 2:
            raise EgressPolicyDenied("source_revoked")

    monkeypatch.setattr(
        http, "_resolve", lambda *_: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr(socket, "socket", lambda *_: pytest.fail("socket opened after denial"))
    with pytest.raises(EgressPolicyDenied, match="source_revoked"):
        if stream:
            list(
                http.GovernedHttpClient().stream_json(
                    policy(), "https://models.example.test/v1", protocol="sse", authorize=authorize
                )
            )
        else:
            http.GovernedHttpClient().request_json(
                policy(), "https://models.example.test/v1", authorize=authorize
            )
    assert len(checks) == 2


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "10.1.2.3",
        "192.168.1.1",
        "172.16.0.1",
        "198.18.0.110",
        "169.254.169.254",
        "100.100.100.200",
        "168.63.129.16",
        "fd00:ec2::254",
        "::ffff:127.0.0.1",
        "::ffff:10.1.2.3",
        "0.0.0.0",
        "224.0.0.1",
        "::",
    ],
)
def test_external_destinations_never_accept_local_or_platform_addresses(address):
    with pytest.raises(DestinationDenied):
        policy().check_ip(address)


def test_local_ollama_requires_exact_ip_and_explicit_port():
    local = policy(
        network_mode="intranet",
        base_url="http://localhost:11434",
        allowed_ip_ranges=["127.0.0.1/32", "::1/128"],
    )
    local.check_ip("127.0.0.1")
    local.check_ip("::1")
    local.check_url("http://localhost:11434/api/chat")
    for candidate in [
        local.model_copy(update={"allowed_ip_ranges": ("127.0.0.0/8",)}),
        local.model_copy(update={"base_url": "http://localhost"}),
    ]:
        with pytest.raises(DestinationDenied):
            candidate.check_ip("127.0.0.1")
    for url in ["http://localhost:11435/api/chat", "http://127.0.0.1:11434/api/chat"]:
        with pytest.raises(DestinationDenied):
            local.check_url(url)
    with pytest.raises(DestinationDenied):
        local.check_ip("127.0.0.2")


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example.test/v1/models",
        "http://models.example.test/v1/models",
        "https://secret@models.example.test/v1/models",
        "https://models.example.test:0/v1",
        "https://models.example.test/v1/../admin",
        "https://models.example.test/v1/%2e%2e/admin",
        "https://models.example.test/v1/%252e%252e/admin",
        "https://models.example.test/v1evil",
        "https://models.example.test/v1#",
        "https://models.example.test./v1",
    ],
)
def test_origin_port_and_path_prefix_are_exact(url):
    with pytest.raises(DestinationDenied):
        policy().check_url(url)


def test_all_dns_answers_are_checked_before_connecting(monkeypatch):
    monkeypatch.setattr(
        http,
        "_resolve",
        lambda *_: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443)),
        ],
    )
    calls = []
    monkeypatch.setattr(http._PinnedHTTPSConnection, "connect", lambda _: calls.append("connect"))
    with pytest.raises(DestinationDenied):
        http.GovernedHttpClient().request_json(
            policy(),
            "https://models.example.test/v1/models",
            authorize=lambda: None,
        )
    assert calls == []


def test_revoked_authority_is_rechecked_after_dns_before_connect(monkeypatch):
    monkeypatch.setattr(
        http,
        "_resolve",
        lambda *_: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        ],
    )
    calls = []

    def authorize():
        calls.append("authorize")
        if len(calls) == 2:
            raise DestinationDenied()

    monkeypatch.setattr(http._PinnedHTTPSConnection, "connect", lambda _: calls.append("connect"))
    with pytest.raises(DestinationDenied):
        http.GovernedHttpClient().request_json(
            policy(),
            "https://models.example.test/v1/models",
            authorize=authorize,
        )
    assert calls == ["authorize", "authorize"]


def test_pinned_tls_uses_original_hostname_without_second_dns_lookup(monkeypatch):
    events = []

    class FakeSocket:
        def settimeout(self, timeout):
            assert 0 < timeout <= 10

        def connect(self, target):
            events.append(target)

        def close(self):
            pass

    class FakeContext:
        def wrap_socket(self, sock, *, server_hostname):
            events.append(server_hostname)
            return sock

    monkeypatch.setattr(http.socket, "socket", lambda *_: FakeSocket())
    monkeypatch.setattr(http.ssl, "create_default_context", lambda: FakeContext())
    monkeypatch.setattr(http.socket, "getaddrinfo", lambda *_: pytest.fail("second DNS lookup"))
    connection = http._PinnedHTTPSConnection("models.example.test", 443, "93.184.216.34", 10)
    connection.connect()
    connection.close()
    assert events == [("93.184.216.34", 443), "models.example.test"]


def test_dns_timeout_has_no_unbounded_workers_or_waiting_queue(monkeypatch):
    release = Event()
    calls = []

    def slow_resolve(*args, **kwargs):
        calls.append(args)
        release.wait(2)
        return []

    with ThreadPoolExecutor(max_workers=1) as pool:
        monkeypatch.setattr(http, "_DNS_POOL", pool)
        monkeypatch.setattr(http, "_DNS_SLOTS", BoundedSemaphore(1))
        monkeypatch.setattr(http.socket, "getaddrinfo", slow_resolve)
        try:
            with pytest.raises(TimeoutError):
                http._resolve("slow.example.test", 443, 0.02)
            started = time.monotonic()
            with pytest.raises(TimeoutError):
                http._resolve("next.example.test", 443, 1)
            assert time.monotonic() - started < 0.2
            assert len(calls) == 1
        finally:
            release.set()


@contextmanager
def synthetic_server(respond):
    stopped = Event()
    requests = []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(1)
            requests.append(self.request.recv(4096))
            try:
                respond(self.request, stopped)
            except (OSError, TimeoutError):
                pass

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        local = policy(
            network_mode="intranet",
            base_url=f"http://127.0.0.1:{server.server_address[1]}/v1",
            allowed_ip_ranges=["127.0.0.1/32"],
        )
        try:
            yield local, requests
        finally:
            stopped.set()
            server.shutdown()
            thread.join(timeout=2)


def test_actual_http_ignores_ambient_proxy_and_resolves_only_once(monkeypatch):
    getaddrinfo = socket.getaddrinfo
    dns_calls = []

    def resolve(*args, **kwargs):
        dns_calls.append(args)
        return getaddrinfo(*args, **kwargs)

    monkeypatch.setattr(http.socket, "getaddrinfo", resolve)
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    with synthetic_server(
        lambda sock, _: sock.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\n{"ok":true}')
    ) as (local, requests):
        result = http.GovernedHttpClient().request_json(
            local,
            local.base_url + "/models",
            authorize=lambda: None,
            method="GET",
        )
    assert result == {"ok": True}
    assert len(dns_calls) == len(requests) == 1


@pytest.mark.parametrize(
    "response,code",
    [
        (
            b"HTTP/1.1 302 Found\r\nLocation: http://169.254.169.254/\r\n\r\n",
            "MODEL_PROVIDER_REJECTED",
        ),
        (
            b"HTTP/1.1 401 Unauthorized\r\n\r\nupstream-secret-and-private-diagnostics",
            "MODEL_PROVIDER_REJECTED",
        ),
        (b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\n\r\n", "MODEL_PROVIDER_REJECTED"),
        (b"HTTP/1.1 200 OK\r\nContent-Length: 40\r\n\r\n" + b"x" * 40, "MODEL_RESPONSE_TOO_LARGE"),
        (b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\n{}", "MODEL_PROVIDER_REJECTED"),
        (b"HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\nsecret-body", "MODEL_PROVIDER_REJECTED"),
    ],
)
def test_redirect_errors_encoding_and_byte_overflow_are_sanitized(response, code):
    with synthetic_server(lambda sock, _: sock.sendall(response)) as (local, requests):
        with pytest.raises(http.ProviderRequestFailed) as error:
            http.GovernedHttpClient().request_json(
                local,
                local.base_url,
                authorize=lambda: None,
                max_bytes=32,
                headers={"Authorization": "Bearer synthetic-secret"},
            )
    assert error.value.code == code
    assert str(error.value) == code
    assert len(requests) == 1


@pytest.mark.parametrize("phase", ["headers", "body", "fixed_body"])
def test_total_deadline_interrupts_slow_headers_and_close_delimited_body(phase):
    def dribble(sock, stopped):
        data = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"
        if phase in {"body", "fixed_body"}:
            data = json.dumps({"value": "x" * 100}).encode()
            header = (
                b"Connection: close" if phase == "body" else f"Content-Length: {len(data)}".encode()
            )
            sock.sendall(b"HTTP/1.1 200 OK\r\n" + header + b"\r\n\r\n")
        for byte in data:
            if stopped.wait(0.02):
                break
            sock.sendall(bytes([byte]))

    with synthetic_server(dribble) as (local, _):
        started = time.monotonic()
        with pytest.raises(http.ProviderRequestFailed) as error:
            http.GovernedHttpClient().request_json(
                local,
                local.base_url,
                authorize=lambda: None,
                timeout=0.15,
            )
        elapsed = time.monotonic() - started
    assert error.value.code == "MODEL_PROVIDER_TIMEOUT"
    assert elapsed < 0.75


def test_ndjson_stream_handles_utf8_split_across_socket_reads():
    def respond(sock, stopped):
        body = '{"message":{"content":"你好"},"done":false}\n{"message":{"content":""},"done":true}'.encode()
        sock.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
        position = body.index("你".encode()) + 1
        sock.sendall(body[:position])
        stopped.wait(0.02)
        sock.sendall(body[position:])

    with synthetic_server(respond) as (local, _):
        frames = list(
            http.GovernedHttpClient().stream_json(
                local,
                local.base_url,
                protocol="ndjson",
                authorize=lambda: None,
            )
        )
    assert frames[0]["message"]["content"] == "你好"
    assert frames[-1]["done"] is True


@pytest.mark.parametrize(
    "body,protocol,code",
    [
        (b'data: {"choices":[]}\n\n', "sse", "MODEL_STREAM_INCOMPLETE"),
        (b"data: secret-invalid-json\n\n", "sse", "MODEL_PROVIDER_REJECTED"),
        (b"secret-invalid-json\n", "ndjson", "MODEL_PROVIDER_REJECTED"),
        (b"x" * 65, "ndjson", "MODEL_RESPONSE_TOO_LARGE"),
    ],
)
def test_stream_protocol_errors_and_size_limits_are_controlled(body, protocol, code):
    with synthetic_server(
        lambda sock, _: sock.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + body)
    ) as (local, _):
        with pytest.raises(http.ProviderRequestFailed) as error:
            list(
                http.GovernedHttpClient().stream_json(
                    local,
                    local.base_url,
                    protocol=protocol,
                    authorize=lambda: None,
                    max_bytes=64,
                )
            )
    assert str(error.value) == code
