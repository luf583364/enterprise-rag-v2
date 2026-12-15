"""Mutually authenticated, fixed-destination business sales client and node delegation."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import socket
import ssl
from threading import Timer
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import AwareDatetime, ValidationError

from app.domain.analytics.sales_provider import (
    ADAPTER_ID,
    PATH,
    Contract,
    Digest,
    SalesDelegation,
    SalesProviderError,
    SalesReceipt,
    REFRESH_PATH,
    SalesPublicationVersion,
    SalesRefreshDelegation,
    SalesSelection,
    sales_scope_ref,
)
from app.infrastructure.storage.file_lock import exclusive_file_lock

WIRE_ERRORS = {
    400: {"INVALID_REQUEST"},
    401: {"INVALID_CREDENTIAL"},
    403: {"ACCESS_DENIED", "SCOPE_UNSUPPORTED"},
    409: {
        "DEFINITION_CHANGED",
        "DATA_VERSION_UNAVAILABLE",
        "SNAPSHOT_NOT_READY",
        "MONTHS_UNAVAILABLE",
    },
    422: {"PERIOD_OUTSIDE_COVERAGE"},
    503: {"SERVICE_UNAVAILABLE"},
    504: {"PROVIDER_QUERY_TIMEOUT"},
}


class ProviderBinding(Contract):
    endpoint: str
    ca_file: Path
    client_cert: Path
    client_key: Path
    signing_key: Path
    data_version: Digest | None
    schema_fingerprint: Digest
    data_as_of: AwareDatetime


def _encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode(value):
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def sign_delegation(claim: SalesDelegation | SalesRefreshDelegation, key: Ed25519PrivateKey) -> str:
    raw = claim.model_dump_json().encode()
    return _encode(raw) + "." + _encode(key.sign(raw))


def verify_delegation(
    token: str, key: Ed25519PublicKey, peer_der: bytes, now: datetime, *, claim_type=SalesDelegation
):
    try:
        data, sig = token.split(".")
        raw = _decode(data)
        key.verify(_decode(sig), raw)
        claim = claim_type.model_validate_json(raw)
        if (
            claim.certificate_sha256 != hashlib.sha256(peer_der).hexdigest()
            or not claim.issued_at <= now < claim.expires_at
            or claim.expires_at - claim.issued_at > timedelta(seconds=60)
        ):
            raise ValueError
        return claim
    except (ValueError, InvalidSignature, ValidationError):
        raise SalesProviderError("INVALID_CREDENTIAL", status=401) from None


class SalesProviderClient:
    def __init__(self, binding: ProviderBinding, *, publication_state: Path | None = None):
        self.binding = binding
        self.publication_state = publication_state
        self.url = urlsplit(binding.endpoint)
        if (
            self.url.scheme != "https"
            or not self.url.hostname
            or self.url.username is not None
            or self.url.path != PATH
            or self.url.query
            or self.url.fragment
        ):
            raise ValueError("invalid fixed business endpoint")
        self.tls = ssl.create_default_context(cafile=str(binding.ca_file))
        self.tls.load_cert_chain(binding.client_cert, binding.client_key)
        cert = x509.load_pem_x509_certificate(binding.client_cert.read_bytes())
        self.fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        self.key = serialization.load_pem_private_key(
            binding.signing_key.read_bytes(), password=None
        )
        if not isinstance(self.key, Ed25519PrivateKey):
            raise ValueError("expected an Ed25519 delegation key")

    def active_publication(self) -> SalesPublicationVersion | None:
        if self.publication_state is None:
            return None
        try:
            version = SalesPublicationVersion.model_validate_json(
                self.publication_state.read_bytes()
            )
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            raise SalesProviderError("SALES_PROVIDER_INVALID_RECEIPT") from None
        if (
            version.schema_fingerprint != self.binding.schema_fingerprint
            or version.data_as_of != self.binding.data_as_of
        ):
            raise SalesProviderError("SALES_PROVIDER_DEFINITION_CHANGED")
        return version

    def current_data_version(self) -> str | None:
        active = self.active_publication()
        return active.data_version if active else self.binding.data_version

    def refresh(
        self, *, actor_id, request_id, source_id, binding_version, definition_hash, authorize
    ):
        state = self.publication_state
        if state is None:
            raise SalesProviderError("SALES_PROVIDER_REFRESH_DISABLED", status=503)
        lock = exclusive_file_lock(state.with_suffix(".lock"))
        try:
            with lock:
                authorize()
                version = self._prepare_publication(actor_id, request_id)
                if (
                    version.request_id != request_id
                    or version.source_id != source_id
                    or version.binding_version != binding_version
                    or version.definition_hash != definition_hash
                    or version.schema_fingerprint != self.binding.schema_fingerprint
                    or version.data_as_of != self.binding.data_as_of
                ):
                    raise SalesProviderError("SALES_PROVIDER_INVALID_RECEIPT")
                temp = state.with_name(state.name + "." + uuid4().hex + ".tmp")
                try:
                    temp.write_text(version.model_dump_json(), encoding="utf-8")
                    authorize()
                    temp.replace(state)
                finally:
                    temp.unlink(missing_ok=True)
                return version
        except BlockingIOError:
            raise SalesProviderError("SALES_PROVIDER_REFRESH_IN_PROGRESS", status=409) from None

    def _prepare_publication(self, actor_id, request_id):
        now = datetime.now(UTC)
        claim = SalesRefreshDelegation(
            iss="dhe",
            aud="business-sales-publication",
            sub=actor_id,
            request_id=request_id,
            certificate_sha256=self.fingerprint,
            issued_at=now,
            expires_at=now + timedelta(seconds=60),
        )
        conn = http.client.HTTPSConnection(
            self.url.hostname, self.url.port, timeout=60, context=self.tls
        )
        try:
            conn.request(
                "POST",
                REFRESH_PATH,
                b"{}",
                {
                    "Content-Type": "application/json",
                    "X-Request-ID": request_id,
                    "Authorization": "Bearer " + sign_delegation(claim, self.key),
                },
            )
            response = conn.getresponse()
            raw = response.read(8193)
            if len(raw) > 8192:
                raise SalesProviderError("SALES_PROVIDER_INVALID_RECEIPT")
            if response.status != 200:
                code = {
                    403: "ACCESS_DENIED",
                    404: "REFRESH_DISABLED",
                    409: "REFRESH_IN_PROGRESS",
                    504: "QUERY_TIMEOUT",
                }.get(response.status, "SERVICE_UNAVAILABLE")
                raise SalesProviderError(
                    "SALES_PROVIDER_" + code,
                    status=response.status if response.status in {403, 409, 504} else 503,
                )
            if datetime.now(UTC) >= claim.expires_at:
                raise SalesProviderError("SALES_PROVIDER_QUERY_TIMEOUT", status=504)
            return SalesPublicationVersion.model_validate_json(raw)
        except (OSError, http.client.HTTPException):
            raise SalesProviderError("SALES_PROVIDER_SERVICE_UNAVAILABLE") from None
        except ValueError:
            raise SalesProviderError("SALES_PROVIDER_INVALID_RECEIPT") from None
        finally:
            conn.close()

    def query(self, *, resolved, node_id, start, end, definition_hash, cancellation):
        grant = resolved.scope_grant
        version = self.current_data_version()
        if version is None:
            raise SalesProviderError("SALES_PROVIDER_SNAPSHOT_NOT_READY")
        if resolved.provider_data_version != version:
            raise SalesProviderError("SALES_PROVIDER_DATA_VERSION_UNAVAILABLE")
        if (
            grant.authorized_entity_ids
            or resolved.resolved_policies.entity_ids
            or resolved.report_window is not None
        ):
            raise SalesProviderError("SALES_PROVIDER_SCOPE_UNSUPPORTED")
        if resolved.data_profile.data_as_of != self.binding.data_as_of:
            raise SalesProviderError("SALES_PROVIDER_DATA_VERSION_UNAVAILABLE")
        selection = SalesSelection(
            source_id=resolved.query_spec.source_id,
            binding_version=grant.source_binding_version,
            data_version=resolved.provider_data_version,
            rule_id="sales_amount_total",
            rule_version="1",
            definition_hash=definition_hash,
            period_start=start,
            period_end_exclusive=end,
            granularity="month",
        )
        now = datetime.now(UTC)
        deadline = min(
            now + timedelta(milliseconds=resolved.query_spec.budget.timeout_ms),
            grant.expires_at,
            grant.authorization_revalidate_at or grant.expires_at,
            now + timedelta(seconds=60),
        )
        timeout = (deadline - now).total_seconds()
        if cancellation.is_cancelled:
            raise SalesProviderError("GOVERNED_ANALYTICS_CANCELLED")
        if timeout <= 0:
            raise SalesProviderError("SALES_PROVIDER_QUERY_TIMEOUT")
        claim = SalesDelegation(
            iss="dhe",
            aud=ADAPTER_ID,
            sub=grant.actor_id,
            workspace=grant.workspace,
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            node_id=node_id,
            scope_ref=sales_scope_ref(
                selection.source_id, grant.row_policy_refs, grant.field_policy_refs
            ),
            authorization_revision=grant.authorization_revision,
            selection=selection,
            certificate_sha256=self.fingerprint,
            issued_at=now,
            expires_at=deadline,
        )
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + sign_delegation(claim, self.key),
            "X-Request-ID": grant.request_id,
            "X-Trace-ID": grant.trace_id,
            "X-Deadline-At": deadline.isoformat(),
        }
        conn = http.client.HTTPSConnection(
            self.url.hostname, self.url.port, timeout=timeout, context=self.tls
        )
        phase = "CONNECT"
        unregister = None
        timer = None
        try:
            conn.connect()
            phase = "RESPONSE"
            sock = conn.sock

            def stop_read():
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            remaining = max(0.001, (deadline - datetime.now(UTC)).total_seconds())
            sock.settimeout(remaining)
            unregister = cancellation.register_cancel_callback(stop_read)
            timer = Timer(remaining, stop_read)
            timer.daemon = True
            timer.start()
            conn.request("POST", PATH, selection.model_dump_json().encode(), headers)
            response = conn.getresponse()
            raw = response.read(65537)
            if cancellation.is_cancelled:
                raise SalesProviderError("GOVERNED_ANALYTICS_CANCELLED")
            if datetime.now(UTC) >= deadline:
                raise SalesProviderError("SALES_PROVIDER_RESPONSE_TIMEOUT")
            if len(raw) > 65536:
                raise SalesProviderError("SALES_PROVIDER_INVALID_RECEIPT")
            if response.status != 200:
                body = json.loads(raw)
                code = body.get("code") if isinstance(body, dict) else None
                if (
                    not isinstance(code, str)
                    or code not in WIRE_ERRORS.get(response.status, ())
                    or body.get("request_id") != grant.request_id
                ):
                    raise SalesProviderError("SALES_PROVIDER_INVALID_RECEIPT")
                raise SalesProviderError("SALES_PROVIDER_" + code.removeprefix("PROVIDER_"))
            receipt = SalesReceipt.model_validate_json(raw)
            if (
                receipt.request_id != grant.request_id
                or receipt.selection != selection
                or receipt.scope_ref != claim.scope_ref
                or receipt.data_as_of != self.binding.data_as_of
            ):
                raise SalesProviderError("SALES_PROVIDER_INVALID_RECEIPT")
            return receipt
        except TimeoutError:
            raise SalesProviderError(f"SALES_PROVIDER_{phase}_TIMEOUT") from None
        except ssl.SSLCertVerificationError:
            raise SalesProviderError("SALES_PROVIDER_INVALID_CREDENTIAL") from None
        except ValueError:
            raise SalesProviderError("SALES_PROVIDER_INVALID_RECEIPT") from None
        except (OSError, http.client.HTTPException):
            if cancellation.is_cancelled:
                raise SalesProviderError("GOVERNED_ANALYTICS_CANCELLED") from None
            if datetime.now(UTC) >= deadline:
                raise SalesProviderError(f"SALES_PROVIDER_{phase}_TIMEOUT") from None
            raise SalesProviderError("SALES_PROVIDER_SERVICE_UNAVAILABLE") from None
        finally:
            if unregister is not None:
                unregister()
            if timer is not None:
                timer.cancel()
            conn.close()
