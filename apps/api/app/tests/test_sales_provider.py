from __future__ import annotations

import asyncio
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import hashlib
import ipaddress
import json
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import MagicMock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import pytest

from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.cli.sales_provider import BusinessGrant, ServiceConfig, build_server
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.analytics.sales_provider import (
    PATH,
    SalesMonth,
    SalesPublication,
    SalesProviderError,
    sales_scope_ref,
)
from app.infrastructure.db.sales_provider import ProviderBinding, SalesProviderClient


def write_test_identity(root: Path):
    """Short-lived, isolated test CA; no trust-store installation."""
    now = datetime.now(UTC)

    def certificate(name, key, issuer, signer, *, usage=None):
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer or subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=usage is None, path_length=None), critical=True)
        )
        if usage:
            builder = builder.add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
        if usage == ExtendedKeyUsageOID.SERVER_AUTH:
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                critical=False,
            )
        cert = builder.sign(signer, hashes.SHA256())
        (root / (name + ".crt")).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return cert

    def private(name, key):
        (root / (name + ".key")).write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )

    ca = ec.generate_private_key(ec.SECP256R1())
    issuer = certificate("ca", ca, None, ca)
    for name, usage in (
        ("client", ExtendedKeyUsageOID.CLIENT_AUTH),
        ("server", ExtendedKeyUsageOID.SERVER_AUTH),
    ):
        key = ec.generate_private_key(ec.SECP256R1())
        private(name, key)
        certificate(name, key, issuer.subject, ca, usage=usage)
    signing = ed25519.Ed25519PrivateKey.generate()
    private("issuer", signing)
    (root / "issuer.pub").write_bytes(
        signing.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )


@pytest.fixture
def provider(tmp_path):
    write_test_identity(tmp_path)
    now = datetime.now(UTC)
    scope = sales_scope_ref("sales_lf_2024_2025", ["row"], ["field"])
    grant = BusinessGrant(
        actor="test-actor",
        workspace="business",
        scope_ref=scope,
        authorization_revision=3,
        source_id="sales_lf_2024_2025",
        valid_until=now + timedelta(minutes=3),
    )
    acl = tmp_path / "grants.json"
    acl.write_text(json.dumps([grant.model_dump(mode="json")]), encoding="utf-8")
    pub = SalesPublication(
        source_id=grant.source_id,
        binding_version="approved",
        definition_hash="a" * 64,
        schema_fingerprint="f" * 64,
        data_as_of=now,
        months=(
            SalesMonth(month="2024-01", state="value", value="123.4500"),
            SalesMonth(month="2024-02", state="value", value="0.00"),
            SalesMonth(month="2024-03", state="empty"),
        ),
    )
    data = pub.model_dump_json(exclude_none=True).encode()
    publication = tmp_path / "data.json"
    publication.write_bytes(data)
    config = ServiceConfig(
        address="127.0.0.1",
        port=8443,
        server_cert=tmp_path / "server.crt",
        server_key=tmp_path / "server.key",
        client_ca=tmp_path / "ca.crt",
        issuer_public_key=tmp_path / "issuer.pub",
        grants_file=acl,
        publication=publication,
        publication_admins=(grant.actor,),
    )
    with build_server(config.model_copy(update={"port": 0})) as http:
        binding = ProviderBinding(
            endpoint=f"https://127.0.0.1:{http.server_port}{PATH}",
            client_cert=tmp_path / "client.crt",
            client_key=tmp_path / "client.key",
            ca_file=tmp_path / "ca.crt",
            signing_key=tmp_path / "issuer.key",
            data_version=hashlib.sha256(data).hexdigest(),
            schema_fingerprint=pub.schema_fingerprint,
            data_as_of=now,
        )
        worker = Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            yield SalesProviderClient(binding), config, pub, grant
        finally:
            http.shutdown()
            worker.join()


@pytest.fixture
def sales_query(provider):
    client, cfg, pub, acl = provider
    scope = SimpleNamespace(
        actor_id=acl.actor,
        workspace=acl.workspace,
        authorized_entity_ids=(),
        source_binding_version=pub.binding_version,
        expires_at=acl.valid_until,
        authorization_revalidate_at=acl.valid_until,
        authorization_revision=3,
        request_id="req",
        trace_id="trace",
        row_policy_refs=["row"],
        field_policy_refs=["field"],
    )
    resolved = SimpleNamespace(
        scope_grant=scope,
        resolved_policies=SimpleNamespace(entity_ids=()),
        report_window=None,
        provider_data_version=client.binding.data_version,
        data_profile=SimpleNamespace(data_as_of=pub.data_as_of),
        query_spec=SimpleNamespace(
            source_id=pub.source_id, budget=SimpleNamespace(timeout_ms=8000)
        ),
    )

    def query(start=date(2024, 1, 1), end=date(2024, 4, 1), cancellation=None):
        return client.query(
            resolved=resolved,
            node_id="node",
            start=start,
            end=end,
            definition_hash=pub.definition_hash,
            cancellation=cancellation or ExecutionCancellation(),
        )

    return resolved, query


def test_real_mtls_amount_scope_period_and_publication(provider, sales_query):
    client, cfg, pub, acl = provider
    resolved, query = sales_query
    receipt = query()
    assert [(m.state, m.value) for m in receipt.months] == [
        ("value", "123.4500"),
        ("value", "0.00"),
        ("empty", None),
    ]
    assert receipt.scope_ref == acl.scope_ref and receipt.receipt_id
    resolved.provider_data_version = "0" * 64
    with pytest.raises(SalesProviderError, match="DATA_VERSION_UNAVAILABLE"):
        query()
    resolved.provider_data_version = client.binding.data_version
    with pytest.raises(SalesProviderError, match="PERIOD_OUTSIDE_COVERAGE"):
        query(date(2019, 1, 1), date(2020, 1, 1))
    original = cfg.publication.read_bytes()
    cfg.publication.write_bytes(original + b" ")
    with pytest.raises(SalesProviderError, match="DATA_VERSION_UNAVAILABLE"):
        query()
    cfg.publication.write_bytes(original)
    cfg.grants_file.write_text("[]", encoding="utf-8")
    with pytest.raises(SalesProviderError, match="ACCESS_DENIED"):
        query(date(2019, 1, 1), date(2020, 1, 1))


def test_refresh_switches_only_verified_versions_and_keeps_last_success(
    provider, sales_query, tmp_path, monkeypatch
):
    client, cfg, original, grant = provider
    client.publication_state = tmp_path / "client.publication.json"
    replacement = original.model_copy(
        update={
            "months": (
                SalesMonth(month="2024-01", state="value", value="42.00"),
                *original.months[1:],
            )
        }
    )
    data = replacement.model_dump_json(exclude_none=True).encode()

    def generate(directory):
        directory.mkdir(exist_ok=True)
        file = directory / (hashlib.sha256(data).hexdigest() + ".json")
        file.write_bytes(data)
        return file

    monkeypatch.setattr("app.cli.sales_provider.publish_oracle", generate)
    args = dict(
        actor_id=grant.actor,
        request_id="refresh-1",
        source_id=original.source_id,
        binding_version=original.binding_version,
        definition_hash=original.definition_hash,
        authorize=lambda: None,
    )
    # Only the business operator can prepare, and a bad receipt cannot activate.
    for override, code in [
        ({"actor_id": "another-actor"}, "ACCESS_DENIED"),
        ({"definition_hash": "0" * 64}, "INVALID_RECEIPT"),
    ]:
        with pytest.raises(SalesProviderError, match=code):
            client.refresh(**(args | override))
        assert client.current_data_version() == client.binding.data_version
    version = client.refresh(**args)
    assert (
        version == client.active_publication()
        and version.data_version == hashlib.sha256(data).hexdigest()
    )
    assert (
        SalesProviderClient(
            client.binding, publication_state=client.publication_state
        ).current_data_version()
        == version.data_version
    )
    resolved, query = sales_query
    with pytest.raises(SalesProviderError, match="DATA_VERSION_UNAVAILABLE"):
        query()
    resolved.provider_data_version = version.data_version
    assert query().months[0].value == "42.00"
    calls = []

    def revoke():
        calls.append(1)
        if len(calls) == 2:
            raise PermissionError

    with pytest.raises(PermissionError):
        client.refresh(**(args | {"request_id": "revoked", "authorize": revoke}))
    from app.infrastructure.storage.file_lock import exclusive_file_lock

    with exclusive_file_lock(client.publication_state.with_suffix(".lock")):
        with pytest.raises(SalesProviderError, match="REFRESH_IN_PROGRESS"):
            client.refresh(**args)

    def source_unavailable(_directory):
        raise OSError("synthetic source unavailable")

    monkeypatch.setattr("app.cli.sales_provider.publish_oracle", source_unavailable)
    with pytest.raises(SalesProviderError, match="SERVICE_UNAVAILABLE"):
        client.refresh(**args)
    assert client.active_publication() == version
    assert query().months[0].value == "42.00"
    assert cfg.publication.read_bytes() == original.model_dump_json(exclude_none=True).encode()
    assert SalesProviderClient(client.binding).current_data_version() == client.binding.data_version


def test_refresh_flag_has_explicit_mirrors_and_requires_governed_provider(monkeypatch):
    import yaml
    from app.core.config import FeatureFlags
    from pydantic import ValidationError

    root = Path(__file__).resolve().parents[4]
    key = "sales_publication_refresh_v1"
    monkeypatch.delenv("FF_V2_SALES_PUBLICATION_REFRESH_V1", raising=False)
    assert getattr(FeatureFlags(_env_file=None), key) is False
    with pytest.raises(ValidationError, match="requires the sales provider"):
        FeatureFlags(_env_file=None, sales_publication_refresh_v1=True, sales_provider_v1=False)
    assert FeatureFlags(
        _env_file=None,
        sales_publication_refresh_v1=True,
        controlled_data_api_v1=True,
        sales_provider_v1=True,
        sales_logistics_analytics_v1=True,
        data_query_rule_access_v1=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        analysis_directive_v1=True,
        delivery_view_model_v1=True,
        enterprise_resource_authorization_v1=True,
        authorized_scope_grant=True,
        resource_authorization_v2=True,
        resource_authorization_runtime_mode="enforce",
    ).sales_publication_refresh_v1
    assert "FF_V2_SALES_PUBLICATION_REFRESH_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    for profile in ("example", "local"):
        flags = yaml.safe_load(
            configuration_surface_path(
                root, f"apps/api/config/application.{profile}.yaml"
            ).read_text(encoding="utf-8")
        )["feature_flags"]
        assert key in flags
        if profile == "example":
            assert flags[key] is False


def test_timeout_stages_and_cancelled_wait(monkeypatch, sales_query):
    from app.infrastructure.db import sales_provider

    _, query = sales_query
    connection = MagicMock()
    monkeypatch.setattr(sales_provider.http.client, "HTTPSConnection", lambda *a, **kw: connection)
    connection.connect.side_effect = TimeoutError()
    with pytest.raises(SalesProviderError, match="SALES_PROVIDER_CONNECT_TIMEOUT"):
        query()
    connection.connect.side_effect = None
    connection.getresponse.side_effect = TimeoutError()
    with pytest.raises(SalesProviderError, match="SALES_PROVIDER_RESPONSE_TIMEOUT"):
        query()
    cancellation = ExecutionCancellation()

    def cancel_wait():
        cancellation.cancel()
        raise ConnectionError()

    connection.getresponse.side_effect = cancel_wait
    with pytest.raises(SalesProviderError, match="GOVERNED_ANALYTICS_CANCELLED"):
        query(cancellation=cancellation)
    connection.sock.shutdown.assert_called_once()


@pytest.mark.parametrize("managed", [False, True])
def test_goal_runs_registered_sales_provider_without_oracle(
    tmp_path, monkeypatch, provider, managed
):
    from app.application.data_services.data_platform_runtime import published_sales_query_rules
    from app.application.execution.goal_descriptive_analytics_tool import (
        GoalDescriptiveAnalyticsTool,
        _lf_node_execution_grant,
    )
    from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
    from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
    from app.application.execution.plan_executor import PlanExecutor
    from app.application.orchestration.governed_analytics_chat_primary import (
        request_catalog_for_execution_input,
    )
    from app.tests.test_goal_descriptive_analytics_tool import _analytics_handoff
    from app.tests.test_lf_runtime_closure import _install_test_policy, _provider

    handoff, compilation, node = _analytics_handoff("2024年销售额", now=datetime.now(UTC))
    now = handoff.grant.issued_at
    context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
    _, profiles, bindings, gates, rows = _install_test_policy(
        monkeypatch, tmp_path, source_id="sales_lf_2024_2025"
    )
    probes = []
    closure = _provider(profiles=profiles, bindings=bindings, gates=gates, rows=rows, calls=probes)
    client, cfg, _, _ = provider
    profile = closure.published_profile("sales_amount_total_by_month")
    rule = next(
        r
        for r in published_sales_query_rules(profile, provider=True)
        if r.rule_id == "sales_amount_total"
    )
    grant = _lf_node_execution_grant(context, node, rule.source_id, now)
    acl = BusinessGrant(
        actor=grant.actor_id,
        workspace=grant.workspace,
        source_id=rule.source_id,
        scope_ref=sales_scope_ref(rule.source_id, grant.row_policy_refs, grant.field_policy_refs),
        authorization_revision=grant.authorization_revision,
        valid_until=grant.expires_at,
    )
    cfg.grants_file.write_text(json.dumps([acl.model_dump(mode="json")]), encoding="utf-8")
    pub = SalesPublication(
        source_id=rule.source_id,
        binding_version=profile.source_binding_version,
        definition_hash=rule.definition_hash,
        schema_fingerprint=profile.schema_fingerprint,
        data_as_of=profile.data_as_of,
        months=tuple(
            SalesMonth(month=f"2024-{i:02}", state="value", value="17.50") for i in range(1, 13)
        ),
    )
    data = pub.model_dump_json(exclude_none=True).encode()
    cfg.publication.write_bytes(data)
    closure._sales_fingerprint = profile.schema_fingerprint
    closure._sales_data_version = hashlib.sha256(data).hexdigest()
    client = SalesProviderClient(
        client.binding.model_copy(
            update={
                "data_version": closure._sales_data_version,
                "data_as_of": profile.data_as_of,
                "schema_fingerprint": profile.schema_fingerprint,
            }
        )
    )
    expected_version = closure._sales_data_version
    if managed:
        client = SalesProviderClient(
            client.binding.model_copy(update={"data_version": None}),
            publication_state=tmp_path / "client.publication.json",
        )
        closure._sales_data_version = None
        closure._current_sales_version = client.current_data_version
        assert client.current_data_version() is None

        def stage(directory):
            directory.mkdir()
            path = directory / (expected_version + ".json")
            path.write_bytes(data)
            return path

        monkeypatch.setattr("app.cli.sales_provider.publish_oracle", stage)
        client.refresh(
            actor_id="test-actor",
            request_id="first-publication",
            source_id=rule.source_id,
            binding_version=pub.binding_version,
            definition_hash=rule.definition_hash,
            authorize=lambda: None,
        )
    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=request_catalog_for_execution_input,
        executor=object(),
        runtime_closure_provider=closure,
        clock=lambda: now,
        sales_provider=client,
    )
    adapter = GoalDescriptiveAnalyticsTool(tool, closure_provider=closure, clock=lambda: now)

    async def run():
        bound = await adapter.bind_request(context, handoff)
        return await PlanExecutor(
            (), goal_tools=(adapter,), goal_execution_enabled=True, clock=lambda: now
        ).execute_goals(context, bound_tools=(bound.tool,))

    (result,) = asyncio.run(run()).results
    assert result.status == "ok", result.error_code
    total = next(m for m in result.typed_payload.metrics if m.metric_id == "sales_amount_total")
    assert Decimal(str(total.value)) == Decimal("210.00")
    assert len(result.typed_payload.provider_receipt_ids) == 1
    assert result.source_versions["provider_data_version"] == expected_version
    assert not probes


def test_publish_registered_oracle_months_atomically(tmp_path, monkeypatch):
    from app.application.data_services import analytics_data_profile_registry, lf_runtime_closure
    from app.cli.sales_provider import publish_oracle
    from app.core import app_config
    from app.domain.analytics.sales_provider import QUERY_ID
    from app.domain.db.catalog import LF_SALES_SOURCE_ID, lf_acceptance_execution_shape
    from app.infrastructure.db import factory
    from app.tests.test_lf_runtime_closure import _install_test_policy

    policy, profiles, _, _, rows = _install_test_policy(
        monkeypatch, tmp_path, source_id=LF_SALES_SOURCE_ID
    )
    monkeypatch.setattr(lf_runtime_closure, "LF_SALES_PROFILE_REF", policy.profile_ref)
    monkeypatch.setattr(
        analytics_data_profile_registry,
        "FileSystemAnalyticsDataProfileRegistry",
        lambda root: profiles,
    )
    slot = SimpleNamespace(
        enabled=True, readonly=True, is_complete=True, driver="oracle+oracledb", query_timeout=5
    )
    monkeypatch.setattr(
        app_config, "get_app_config", lambda: SimpleNamespace(databases={"sales_db": slot})
    )
    metadata, amounts = MagicMock(), MagicMock()
    metadata.fetchall.return_value = rows
    amounts.__enter__.return_value = amounts
    amounts.__iter__.return_value = [
        ("2024-01", Decimal("123456789012345678901234567890.1234")),
        ("2024-02", Decimal("0.0000")),
    ]
    connection = MagicMock()
    connection.cursor.side_effect = [metadata, amounts] * 3
    executor = MagicMock()
    executor.readonly_metadata_connection.side_effect = lambda: nullcontext(connection)
    monkeypatch.setattr(factory, "build_sales_publication_executor", lambda _: executor)
    directory = tmp_path / "publications"
    path = publish_oracle(directory)
    amounts.execute.assert_called_once_with(
        lf_acceptance_execution_shape(QUERY_ID)[0],
        period_start=date(2024, 1, 1),
        period_end_exclusive=date(2026, 1, 1),
    )
    executor.readonly_metadata_connection.assert_called_once()
    assert connection.cursor.call_count == 2
    raw = path.read_bytes()
    assert path.stem == hashlib.sha256(raw).hexdigest()
    snapshot = SalesPublication.model_validate_json(raw)
    assert snapshot.schema_fingerprint == policy.schema_fingerprint
    assert [month.value for month in snapshot.months[:3]] == [
        "123456789012345678901234567890.1234",
        "0.0000",
        None,
    ]
    assert len(snapshot.months) == 24 and snapshot.months[2].state == "empty"
    assert publish_oracle(directory) == path
    amounts.execute.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        publish_oracle(directory)
    assert list(directory.iterdir()) == [path] and path.read_bytes() == raw


def test_large_monthly_amounts_remain_exact_in_browser_json():
    from app.application.execution.goal_descriptive_analytics_tool import (
        _sum_observations,
        _to_scalar,
    )

    value = Decimal("123456789012345678901234567890.1234")
    obs = SimpleNamespace(unit_code="CNY", value_decimal=value, dimension_coordinates=())
    total, unit, _ = _sum_observations(SimpleNamespace(observations=[obs] * 12))
    assert unit == "CNY"
    assert _to_scalar(total) == "1481481468148148146814814814681.4808"
    assert _to_scalar(Decimal(2**53 + 1)) == str(2**53 + 1)
    assert _to_scalar(Decimal("17.50")) == 17.5
