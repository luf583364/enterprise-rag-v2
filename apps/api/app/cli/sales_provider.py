"""Business-side sales publication and mTLS service. Run python -m app.cli.sales_provider --help."""

from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
from threading import Lock
import ssl
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import AwareDatetime, Field, TypeAdapter, ValidationError

from app.domain.analytics.sales_provider import (
    PATH,
    QUERY_ID,
    Contract,
    Digest,
    Identifier,
    SalesMonth,
    SalesProviderError,
    REFRESH_PATH,
    SalesPublication,
    SalesPublicationVersion,
    SalesReceipt,
    SalesRefreshDelegation,
    SalesSelection,
)
from app.infrastructure.db.sales_provider import verify_delegation

logger = logging.getLogger(__name__)


class BusinessGrant(Contract):
    actor: Identifier
    workspace: str
    scope_ref: Digest
    authorization_revision: int = Field(ge=0)
    source_id: Identifier
    valid_until: AwareDatetime


class ServiceConfig(Contract):
    address: str
    port: int = Field(ge=1, le=65535)
    server_cert: Path
    server_key: Path
    client_ca: Path
    issuer_public_key: Path
    grants_file: Path
    publication: Path
    period_grants_file: Path | None = None
    publication_admins: tuple[Identifier, ...] = ()


class MonthlySalesService:
    def __init__(self, config: ServiceConfig):
        self.config = config
        self.versions = config.publication.with_name(config.publication.name + ".versions")
        self.refresh_lock = Lock()
        self.key = serialization.load_pem_public_key(config.issuer_public_key.read_bytes())
        if not isinstance(self.key, Ed25519PublicKey):
            raise ValueError("expected an Ed25519 issuer public key")

    def _authorize(self, claim, now):
        grants = TypeAdapter(list[BusinessGrant]).validate_json(
            self.config.grants_file.read_bytes()
        )
        if not any(
            g.actor == claim.sub
            and g.workspace == claim.workspace
            and g.valid_until > now
            and g.scope_ref == claim.scope_ref
            and g.source_id == claim.selection.source_id
            and g.authorization_revision == claim.authorization_revision
            for g in grants
        ):
            raise SalesProviderError("ACCESS_DENIED", status=403)

    def prepare(self, headers, raw, peer_der):
        prefix, _, token = headers.get("Authorization", "").partition(" ")
        if prefix != "Bearer" or not token:
            raise SalesProviderError("INVALID_CREDENTIAL", status=401)
        claim = verify_delegation(
            token, self.key, peer_der, datetime.now(UTC), claim_type=SalesRefreshDelegation
        )
        if claim.sub not in self.config.publication_admins or claim.request_id != headers.get(
            "X-Request-ID"
        ):
            raise SalesProviderError("ACCESS_DENIED", status=403)
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError):
            raise SalesProviderError("INVALID_REQUEST", status=400) from None
        if body != {}:
            raise SalesProviderError("INVALID_REQUEST", status=400)
        if not self.refresh_lock.acquire(blocking=False):
            raise SalesProviderError("REFRESH_IN_PROGRESS", status=409)
        try:
            path = publish_oracle(self.versions)
            data = path.read_bytes()
            version = hashlib.sha256(data).hexdigest()
            if path.stem != version:
                raise ValueError("publication digest mismatch")
            publication = SalesPublication.model_validate_json(data)
            now = datetime.now(UTC)
            if now >= claim.expires_at:
                raise SalesProviderError("PROVIDER_QUERY_TIMEOUT", status=504)
            return SalesPublicationVersion(
                data_version=version,
                refreshed_at=now,
                request_id=claim.request_id,
                **publication.model_dump(
                    include={
                        "source_id",
                        "binding_version",
                        "definition_hash",
                        "schema_fingerprint",
                        "data_as_of",
                    }
                ),
            )
        except SalesProviderError:
            raise
        except Exception:
            logger.warning("sales publication preparation failed request=%s", claim.request_id)
            raise SalesProviderError("SERVICE_UNAVAILABLE", status=503) from None
        finally:
            self.refresh_lock.release()

    def query(self, headers, raw, peer_der):
        now = datetime.now(UTC)
        prefix, _, token = headers.get("Authorization", "").partition(" ")
        if prefix != "Bearer" or not token:
            raise SalesProviderError("INVALID_CREDENTIAL", status=401)
        claim = verify_delegation(token, self.key, peer_der, now)
        try:
            selection = SalesSelection.model_validate_json(raw)
            deadline = TypeAdapter(AwareDatetime).validate_python(headers.get("X-Deadline-At"))
        except ValidationError:
            raise SalesProviderError("INVALID_REQUEST", status=400) from None
        if (
            headers.get("X-Request-ID") != claim.request_id
            or headers.get("X-Trace-ID") != claim.trace_id
            or selection != claim.selection
            or deadline > claim.expires_at
        ):
            raise SalesProviderError("ACCESS_DENIED", status=403)
        if deadline <= now:
            raise SalesProviderError("PROVIDER_QUERY_TIMEOUT", status=504)
        self._authorize(claim, now)
        try:
            version_file = self.versions / (selection.data_version + ".json")
            data = (
                version_file if version_file.is_file() else self.config.publication
            ).read_bytes()
        except FileNotFoundError:
            raise SalesProviderError("SNAPSHOT_NOT_READY", status=409) from None
        if hashlib.sha256(data).hexdigest() != selection.data_version:
            raise SalesProviderError("DATA_VERSION_UNAVAILABLE", status=409)
        publication = SalesPublication.model_validate_json(data)
        if (
            publication.source_id != selection.source_id
            or publication.definition_hash != selection.definition_hash
            or publication.binding_version != selection.binding_version
        ):
            raise SalesProviderError("DEFINITION_CHANGED", status=409)
        months = selection.months()
        available = {m.month: m for m in publication.months}
        if months[0] < min(available) or months[-1] > max(available):
            raise SalesProviderError(
                "PERIOD_OUTSIDE_COVERAGE",
                status=422,
                details={
                    "first_available_month": min(available),
                    "last_available_month": max(available),
                },
            )
        missing = [m for m in months if m not in available]
        if missing:
            raise SalesProviderError(
                "MONTHS_UNAVAILABLE", status=409, details={"missing_months": missing}
            )
        finished = datetime.now(UTC)
        if finished >= deadline:
            raise SalesProviderError("PROVIDER_QUERY_TIMEOUT", status=504)
        self._authorize(claim, finished)
        receipt = SalesReceipt(
            request_id=claim.request_id,
            receipt_id=uuid4().hex,
            scope_ref=claim.scope_ref,
            selection=selection,
            data_as_of=publication.data_as_of,
            unit="CNY",
            months=tuple(available[m] for m in months),
        )
        logger.info(
            "sales request=%s node=%s receipt=%s data_version=%s scope=%s",
            claim.request_id,
            claim.node_id,
            receipt.receipt_id,
            selection.data_version,
            claim.scope_ref,
        )
        return receipt


class SalesRequestHandler(BaseHTTPRequestHandler):
    timeout = 10

    def do_POST(self):
        from app.domain.analytics.period_dataset import PERIOD_PATH

        is_period = self.path == PERIOD_PATH and self.server.period_service is not None
        is_refresh = self.path == REFRESH_PATH and bool(
            self.server.service.config.publication_admins
        )
        if self.path != PATH and not is_period and not is_refresh:
            self.send_error(404)
            return
        request_id = self.headers.get("X-Request-ID", "")[:256] or uuid4().hex
        try:
            length = self.headers.get("Content-Length", "")
            limit = 64 * 1024 if is_period else 8192
            if (
                not length.isascii()
                or not length.isdigit()
                or not 0 < int(length) <= limit
                or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != "application/json"
            ):
                raise SalesProviderError("INVALID_REQUEST", status=400)
            service = self.server.period_service if is_period else self.server.service
            operation = service.prepare if is_refresh else service.query
            receipt = operation(
                self.headers,
                self.rfile.read(int(length)),
                self.connection.getpeercert(binary_form=True),
            )
            status, body = 200, receipt.model_dump(mode="json", exclude_none=True)
        except SalesProviderError as exc:
            status, body = exc.status, {"request_id": request_id, "code": exc.code, **exc.details}
        except (KeyError, TypeError):
            status, body = 400, {"request_id": request_id, "code": "INVALID_REQUEST"}
        except (OSError, ValueError):
            status, body = 503, {"request_id": request_id, "code": "SERVICE_UNAVAILABLE"}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def build_server(config: ServiceConfig):
    service = MonthlySalesService(config)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(config.server_cert, config.server_key)
    tls.load_verify_locations(cafile=str(config.client_ca))
    tls.verify_mode = ssl.CERT_REQUIRED
    period_service = None
    if config.period_grants_file:
        from app.cli.period_provider import BusinessPeriodService

        period_service = BusinessPeriodService(config.period_grants_file, service.key)
    server = ThreadingHTTPServer((config.address, config.port), SalesRequestHandler)
    server.service = service
    server.period_service = period_service
    server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    return server


def serve(config: ServiceConfig):
    with build_server(config) as server:
        server.serve_forever()


def publish_oracle(directory: Path):
    """Execute the registered sales query once in a read-only transaction. Publish immutable bytes."""
    import oracledb
    from app.application.data_services.analytics_data_profile_registry import (
        FileSystemAnalyticsDataProfileRegistry,
    )
    from app.application.data_services.data_platform_runtime import published_sales_query_rules
    from app.application.data_services.lf_runtime_closure import (
        LF_ACCEPTANCE_PROFILE_FAMILY,
        LF_SALES_PROFILE_REF,
        LfOracleSchemaFingerprintPreflight,
        lf_runtime_versions_for_query,
    )
    from app.core.app_config import get_app_config
    from app.domain.db.catalog import LF_SALES_SOURCE_ID, lf_acceptance_execution_shape
    from app.infrastructure.db.factory import build_sales_publication_executor

    config = get_app_config()
    slot = config.databases["sales_db"]
    if not (
        slot.enabled and slot.readonly and slot.is_complete and slot.driver == "oracle+oracledb"
    ):
        raise ValueError("Sales Oracle source must be enabled and read-only")
    db = build_sales_publication_executor(config)
    root = (
        Path(__file__).resolve().parents[2] / "data/analytics-runtime/lf-acceptance/data-profiles"
    )
    profile = FileSystemAnalyticsDataProfileRegistry(root).load(
        LF_SALES_PROFILE_REF,
        expected_profile_family=LF_ACCEPTANCE_PROFILE_FAMILY,
        expected_source_system=LF_SALES_SOURCE_ID,
        expected_source_binding_version=lf_runtime_versions_for_query(QUERY_ID)[1],
    )
    coverage = next(
        r
        for r in profile.date_ranges
        if r.time_role_id == "sales_order_period" and r.non_null_row_count
    )
    start = coverage.range_start.date().replace(day=1)
    end = (coverage.range_end.date().replace(day=28) + timedelta(days=4)).replace(day=1)
    rule = next(
        r
        for r in published_sales_query_rules(profile, provider=True)
        if r.rule_id == "sales_amount_total"
    )
    sql, _ = lf_acceptance_execution_shape(QUERY_ID)
    amounts = {}
    with db.readonly_metadata_connection() as conn:
        # Both reads see the same Oracle read-only transaction.
        fingerprint = LfOracleSchemaFingerprintPreflight(
            readonly_connection_for_source=lambda _: nullcontext(conn)
        ).verify(request_id=uuid4().hex, source_id=LF_SALES_SOURCE_ID)
        conn.call_timeout = slot.query_timeout * 1000
        with conn.cursor() as cursor:

            def exact_numbers(cur, metadata):
                if metadata.type_code == oracledb.DB_TYPE_NUMBER:
                    return cur.var(str, arraysize=cur.arraysize, outconverter=Decimal)

            cursor.outputtypehandler = exact_numbers
            cursor.execute(sql, period_start=start, period_end_exclusive=end)
            for month, amount in cursor:
                if month in amounts or not isinstance(amount, Decimal):
                    raise ValueError("Oracle returned an invalid sales amount")
                amounts[month] = format(amount, "f")
    selection = SalesSelection(
        rule_id=rule.rule_id,
        rule_version=rule.rule_version,
        definition_hash=rule.definition_hash,
        source_id=LF_SALES_SOURCE_ID,
        binding_version=profile.source_binding_version,
        data_version="0" * 64,
        period_start=start,
        period_end_exclusive=end,
        granularity="month",
    )
    months = selection.months()
    if set(amounts) - set(months):
        raise ValueError("Oracle returned a month outside the published profile")
    publication = SalesPublication(
        source_id=selection.source_id,
        binding_version=selection.binding_version,
        definition_hash=rule.definition_hash,
        schema_fingerprint=fingerprint,
        data_as_of=profile.data_as_of,
        months=tuple(
            SalesMonth(month=m, state="value", value=amounts[m])
            if m in amounts
            else SalesMonth(month=m, state="empty")
            for m in months
        ),
    )
    data = publication.model_dump_json(exclude_none=True).encode()
    version = hashlib.sha256(data).hexdigest()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (version + ".json")
    if not path.exists():
        temp = directory / (uuid4().hex + ".tmp")
        try:
            temp.write_bytes(data)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    if path.read_bytes() != data:
        raise ValueError("published sales file differs from its version")
    return path


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve").add_argument("config", type=Path)
    sub.add_parser("publish-oracle").add_argument("directory", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.command == "serve":
        serve(ServiceConfig.model_validate_json(args.config.read_bytes()))
    else:
        print(publish_oracle(args.directory))


if __name__ == "__main__":
    main()
