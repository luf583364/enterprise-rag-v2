"""Bounded stdlib HTTP with validated, pinned DNS and no redirect/proxy fallback."""

from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import socket
import ssl
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Event, Timer
from typing import Literal
from urllib.parse import urlsplit

from app.domain.network_policy.targets import DestinationDenied, DestinationPolicy
from app.domain.network_policy.errors import EgressPolicyDenied


# getaddrinfo cannot be cancelled in portable Python. A timed-out lookup keeps
# its slot until the OS returns; at most four DNS jobs exist and no jobs queue.
# Saturation fails closed. Process shutdown may still wait for OS DNS timeout.
_DNS_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="governed-dns")
_DNS_SLOTS = BoundedSemaphore(4)
logger = logging.getLogger(__name__)


def _resolve(host: str, port: int, timeout: float) -> list:
    if timeout <= 0 or not _DNS_SLOTS.acquire(blocking=False):
        raise TimeoutError()
    try:
        future = _DNS_POOL.submit(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    except BaseException:
        _DNS_SLOTS.release()
        raise
    future.add_done_callback(lambda _: _DNS_SLOTS.release())
    return future.result(timeout=timeout)


class ProviderRequestFailed(RuntimeError):
    def __init__(
        self, code: str = "MODEL_PROVIDER_REJECTED", *, http_status: int | None = None
    ) -> None:
        self.code = code
        self.http_status = http_status
        super().__init__(code)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._ip = ip
        self._deadline = time.monotonic() + timeout

    def connect(self) -> None:
        address = ipaddress.ip_address(self._ip)
        self.sock = socket.socket(
            socket.AF_INET6 if address.version == 6 else socket.AF_INET, socket.SOCK_STREAM
        )
        try:
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            self.sock.settimeout(remaining)
            # A numeric socket.connect never re-enters hostname resolution.
            self.sock.connect((str(address), self.port))
        except BaseException:
            self.close()
            raise


class _PinnedHTTPSConnection(_PinnedHTTPConnection):
    default_port = 443

    def connect(self) -> None:
        super().connect()
        try:
            context = ssl.create_default_context()
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            self.sock.settimeout(remaining)
            self.sock = context.wrap_socket(self.sock, server_hostname=self.host)
        except BaseException:
            self.close()
            raise


class GovernedHttpClient:
    """No ambient proxy or automatic retries; each call requires fresh authority."""

    def __init__(self, *, request_id: str | None = None) -> None:
        self.request_id = request_id

    def _log_failure(
        self,
        error: ProviderRequestFailed,
        *,
        stage: str,
        started: float,
        response_bytes: int,
    ) -> None:
        # Never log URL, headers, payload, response content or raw exception text.
        logger.warning(
            "governed HTTP failed stage=%s elapsed_ms=%d response_bytes=%d code=%s http_status=%s",
            stage,
            max(0, int((time.monotonic() - started) * 1000)),
            response_bytes,
            error.code,
            error.http_status,
            extra={"request_id": self.request_id},
        )

    def request_bytes(self, policy: DestinationPolicy, url: str, **kwargs) -> bytes:
        """Exact bounded response bytes through the same pinned transport."""
        return b"".join(self._request_chunks(policy, url, **kwargs))

    def request_json(
        self,
        policy: DestinationPolicy,
        url: str,
        **kwargs,
    ) -> dict:
        started = time.monotonic()
        body = b""
        try:
            body = b"".join(self._request_chunks(policy, url, **kwargs))
            value = json.loads(body)
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, UnicodeError) as exc:
            if isinstance(exc, DestinationDenied):
                raise
            failure = ProviderRequestFailed()
            self._log_failure(failure, stage="decode", started=started, response_bytes=len(body))
            raise failure from None

    def stream_json(
        self,
        policy: DestinationPolicy,
        url: str,
        *,
        protocol: Literal["sse", "ndjson"],
        **kwargs,
    ) -> Iterator[dict]:
        """Parse bounded streaming frames over the very same pinned transport."""
        if protocol not in {"sse", "ndjson"}:
            raise ValueError("unsupported stream protocol")
        started = time.monotonic()
        deadline = started + kwargs.get("timeout", 10)
        chunks = self._request_chunks(policy, url, **kwargs)
        pending, event_data = b"", []
        response_bytes = 0
        try:
            for chunk in chunks:
                response_bytes += len(chunk)
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    line = line.rstrip(b"\r")
                    if protocol == "sse":
                        if line.startswith(b"data:"):
                            event_data.append(line[5:].lstrip(b" "))
                        if line or not event_data:
                            continue
                        line = b"\n".join(event_data)
                        event_data.clear()
                        if line == b"[DONE]":
                            return
                    elif not line.strip():
                        continue
                    if time.monotonic() >= deadline:
                        failure = ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
                        self._log_failure(
                            failure, stage="decode", started=started, response_bytes=response_bytes
                        )
                        raise failure
                    value = json.loads(line)
                    if not isinstance(value, dict):
                        raise ValueError()
                    yield value
            if protocol == "sse":
                # A dropped stream is not a completed answer, even if earlier
                # text was valid. The caller must not silently retry that text.
                failure = ProviderRequestFailed("MODEL_STREAM_INCOMPLETE")
                self._log_failure(
                    failure, stage="decode", started=started, response_bytes=response_bytes
                )
                raise failure
            if pending.strip():
                value = json.loads(pending)
                if not isinstance(value, dict):
                    raise ValueError()
                yield value
        except (ValueError, UnicodeError) as exc:
            if isinstance(exc, DestinationDenied):
                raise
            failure = ProviderRequestFailed()
            self._log_failure(
                failure, stage="decode", started=started, response_bytes=response_bytes
            )
            raise failure from None
        finally:
            chunks.close()

    def _request_chunks(
        self,
        policy: DestinationPolicy,
        url: str,
        *,
        authorize: Callable[[], None],
        method: str = "POST",
        headers: Mapping[str, str] | None = None,
        payload: dict | None = None,
        timeout: float = 10,
        max_bytes: int = 1_048_576,
    ) -> Iterator[bytes]:
        if not 0 < timeout <= 600 or not 0 < max_bytes <= 5_242_880:
            raise ValueError("invalid HTTP budget")
        if method not in {"GET", "POST"}:
            raise ValueError("unsupported HTTP method")
        started = time.monotonic()
        deadline = started + timeout
        host, port = policy.check_url(url)
        timed_out = Event()
        stage, size = "authorize", 0
        try:
            authorize()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            stage = "dns"
            addresses = _resolve(host, port, remaining)
            if not addresses:
                raise DestinationDenied()
            for address in addresses:
                policy.check_ip(address[4][0])
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            parts = urlsplit(url)
            connection_type = (
                _PinnedHTTPSConnection if parts.scheme == "https" else _PinnedHTTPConnection
            )
            connection = connection_type(host, port, addresses[0][4][0], remaining)
            timer = None
            response = None
            try:
                stage = "authorize"
                authorize()
                if time.monotonic() >= deadline:
                    raise TimeoutError()
                stage = "prepare"
                request_headers = {"Accept": "application/json", **(headers or {})}
                if any(
                    name.lower() in {"host", "connection", "transfer-encoding", "content-length"}
                    or name.lower().startswith("proxy-")
                    for name in request_headers
                ):
                    raise ProviderRequestFailed()
                if payload is not None:
                    request_headers["Content-Type"] = "application/json"
                body = (
                    json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    if payload is not None
                    else None
                )
                if body is not None and len(body) > max_bytes:
                    raise ProviderRequestFailed("MODEL_REQUEST_TOO_LARGE")
                connection.timeout = deadline - time.monotonic()
                if connection.timeout <= 0:
                    raise TimeoutError()
                # connect includes TCP and TLS; neither is a model response wait.
                stage = "connect"
                connection.connect()
                transport_socket = connection.sock

                def expire() -> None:
                    timed_out.set()
                    try:
                        transport_socket.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

                # Socket timeouts alone reset on every received byte. Closing
                # this exact socket also bounds slow headers and close-delimited
                # responses after HTTPConnection has relinquished its reference.
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                timer = Timer(remaining, expire)
                timer.daemon = True
                timer.start()
                path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
                stage = "send"
                connection.request(method, path, body=body, headers=request_headers)
                stage = "headers"
                response = connection.getresponse()
                if response.status != 200:
                    # In particular, never follow Location with a provider key.
                    raise ProviderRequestFailed(http_status=response.status)
                if response.getheader("Content-Encoding", "identity") != "identity":
                    raise ProviderRequestFailed()
                length_header = response.getheader("Content-Length")
                content_length = int(length_header) if length_header is not None else None
                if content_length is not None:
                    if content_length < 0:
                        raise ProviderRequestFailed()
                    if content_length > max_bytes:
                        raise ProviderRequestFailed("MODEL_RESPONSE_TOO_LARGE")
                stage = "body"
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError()
                    if connection.sock is not None:
                        connection.sock.settimeout(remaining)
                    chunk = response.read1(min(65_536, max_bytes + 1 - size))
                    size += len(chunk)
                    if size > max_bytes:
                        raise ProviderRequestFailed("MODEL_RESPONSE_TOO_LARGE")
                    if not chunk:
                        break
                    yield chunk
                if timed_out.is_set() or time.monotonic() >= deadline:
                    raise TimeoutError()
                if content_length is not None and size != content_length:
                    raise ProviderRequestFailed()
            finally:
                if timer is not None:
                    timer.cancel()
                if response is not None:
                    response.close()
                connection.close()
        except EgressPolicyDenied:
            raise
        except ProviderRequestFailed as exc:
            self._log_failure(exc, stage=stage, started=started, response_bytes=size)
            raise
        except (TimeoutError, socket.timeout):
            failure = ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
            self._log_failure(failure, stage=stage, started=started, response_bytes=size)
            raise failure from None
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if stage == "authorize" or isinstance(exc, DestinationDenied):
                raise
            if timed_out.is_set():
                failure = ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
            else:
                failure = ProviderRequestFailed()
            self._log_failure(failure, stage=stage, started=started, response_bytes=size)
            raise failure from None
