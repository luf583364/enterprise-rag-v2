import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError

from app.application.analysis.period_analytics import analyze_period
from app.application.execution.period_snapshot_query import (
    PeriodSnapshotQuery,
    PeriodVerificationFailed,
)
from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
)
from app.cli.period_provider import BusinessPeriodService, DailyPublication, selected_dataset
from app.domain.analytics.period_dataset import (
    PERIOD_RULES,
    PeriodBucket,
    PeriodDataset,
    PeriodDelegation,
    PeriodObservation,
    publication_scope,
)
from app.domain.analytics.sales_provider import SalesProviderError
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import PeriodDataQueryV1
from app.infrastructure.db.sales_provider import sign_delegation
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.period_snapshot_store import (
    PeriodSnapshotStore,
    SnapshotChanged,
)
from app.infrastructure.persistence.tables import PeriodSnapshotRow
from app.tests.test_controlled_data_query_service import _kwargs, _service

DAY = date(2025, 3, 3)


def selection(rule="period_sales_volume", grain="day", days=1):
    return PeriodDataQueryV1(
        rule_id=rule,
        definition_hash="a" * 64,
        period_start=DAY,
        period_end_exclusive=DAY + timedelta(days=days),
        granularity=grain,
    )


@pytest.mark.parametrize(
    ("rule", "start", "end", "grain"),
    [
        ("period_sales_volume", "2025-05-26", "2025-06-02", "week"),
        ("period_logistics_overview", "2024-07-01", "2025-01-01", "month"),
    ],
)
def test_exact_period_grant_does_not_expand_an_existing_window(tmp_path, rule, start, end, grain):
    now = datetime.now(UTC)
    query = selection(rule).model_dump(mode="json")
    query.update(period_start=start, period_end_exclusive=end, granularity=grain)
    selected = dict(query=query, actor_id="owner", source_id=PERIOD_RULES[rule][1])
    scope = publication_scope(selected)
    common = dict(
        actor_id="owner",
        source_id=selected["source_id"],
        scope_hash=scope,
        whole_source_oracle=True,
        valid_until=(now + timedelta(minutes=5)).isoformat(),
    )
    exact = dict(
        **common,
        coverage_start=start,
        coverage_end_exclusive=end,
        exact_selection_hash=canonical_sha256(selected),
    )
    previous = dict(**common, coverage_start="2025-03-03", coverage_end_exclusive="2025-03-04")
    grants = tmp_path / "grants.json"
    grants.write_text(json.dumps([previous, exact]))
    service = BusinessPeriodService(grants, Ed25519PrivateKey.generate().public_key())
    assert (
        service.authorize(selected, scope, now).exact_selection_hash
        == exact["exact_selection_hash"]
    )
    assert (
        service.authorize(
            dict(selected, query=selection(rule).model_dump(mode="json")), scope, now
        ).exact_selection_hash
        is None
    )
    with pytest.raises(SalesProviderError, match="PERIOD_OUTSIDE_COVERAGE"):
        service.authorize(
            dict(
                selected,
                query=dict(
                    query,
                    granularity="day",
                    period_end_exclusive=(
                        date.fromisoformat(start) + timedelta(days=1)
                    ).isoformat(),
                ),
            ),
            scope,
            now,
        )
    with pytest.raises(SalesProviderError, match="ACCESS_DENIED"):
        service.authorize(selected, scope, now + timedelta(minutes=6))


def test_real_route_signed_business_receipt_snapshot_and_delivery(tmp_path, monkeypatch):
    request = selection()
    now = datetime.now(UTC)
    engine = make_engine("sqlite:///:memory:")
    PeriodSnapshotRow.__table__.create(engine)
    store = PeriodSnapshotStore(make_session_factory(engine))
    issuer = Ed25519PrivateKey.generate()
    peer = b"synthetic-tls-peer"
    grants = tmp_path / "grants.json"
    source = tmp_path / "publication.json"
    upstream = BusinessPeriodService(grants, issuer.public_key())
    requests = []
    source_id = PERIOD_RULES[request.rule_id][1]

    class Transport:
        binding = "fixture.v1"

        async def fetch(self, payload):
            requests.append(payload)
            scope = publication_scope(payload["selection"])
            if not grants.exists():
                grants.write_text(
                    json.dumps(
                        [
                            dict(
                                scope_hash=scope,
                                actor_id="owner-1",
                                source_id=source_id,
                                valid_until=(now + timedelta(days=2)).isoformat(),
                                publication=str(source),
                            )
                        ]
                    )
                )
                publish(scope, "6", "4")
            claim = PeriodDelegation(
                body_hash=canonical_sha256(payload),
                certificate_sha256=sha256(peer).hexdigest(),
                issued_at=datetime.now(UTC),
                expires_at=payload["expires_at"],
            )
            return upstream.query(
                {
                    "X-Request-ID": payload["request_id"],
                    "Authorization": "Bearer " + sign_delegation(claim, issuer),
                },
                json.dumps(payload).encode(),
                peer,
            )

    def publish(scope, a, b):
        source.write_text(
            json.dumps(
                dict(
                    schema_version="period-publication.v1",
                    scope_hash=scope,
                    data_as_of=now.isoformat(),
                    unit="t",
                    days=[
                        dict(
                            start=DAY.isoformat(),
                            rows=[dict(grade="B", value=b), dict(grade="A", value=a)],
                        )
                    ],
                )
            )
        )

    def clock():
        return datetime.now(UTC)

    primary = GovernedAnalyticsChatPrimary(
        runtime=None, artifacts=None, closure_provider=None, clock=clock
    )
    primary.attach_period_query(
        PeriodSnapshotQuery(
            Transport(),
            store,
            "org-1",
            clock,
            lambda envelope, rule_id: SimpleNamespace(
                revision=1, definition_hash="a" * 64, source_id=source_id
            ),
        )
    )
    primary.attach_query_access_guard(lambda *args: None)
    service = _service(primary)
    service._clock = clock

    class Enforce:
        def decorate(self, *, grant, envelope, issued_at):
            return SimpleNamespace(
                grant=grant.model_copy(
                    update={
                        "authorization_mode": "enforce",
                        "authorization_revision": envelope.actor_context.authorization_revision,
                    }
                )
            )

    service._resource_authorization = Enforce()

    def run(n):
        return asyncio.run(service.query(request, **_kwargs(f"r-{n}")))

    first = run(1)
    again = run(2)
    assert first.snapshot_state == "created" and again.snapshot_state == "reused"
    assert again.expires_at == first.expires_at and again.receipt_id != first.receipt_id
    assert requests[0]["known_hash"] is None and requests[1]["known_hash"] == first.content_hash
    assert again.rows[0].label == "A" and again.rows[0].cells == ("6", "60.0%", "0")
    publish(publication_scope(requests[1]["selection"]), "4", "6")
    changed = run(3)
    assert changed.snapshot_state == "updated" and changed.content_hash != first.content_hash
    assert changed.summary[0] == first.summary[0] and changed.rows[0].label == "B"
    assert "B 销量最高" in changed.summary[1]
    assert run(4).content_hash == changed.content_hash
    key = requests[-1]["selection_hash"]
    revision, stored = store.read(key, clock())
    with pytest.raises(SnapshotChanged):
        store.publish(key, "obsolete", stored)
    assert store.read(key, clock())[0] == revision
    source.write_text("{}")
    with pytest.raises(PeriodVerificationFailed) as failed:
        run(5)
    assert failed.value.verified_at == stored.verified_at
    grants.write_text("[]")
    with pytest.raises(PeriodVerificationFailed) as denied:
        run(6)
    assert isinstance(denied.value.__cause__, SalesProviderError)
    assert store.read(key, stored.created_at + timedelta(days=1)) == (None, None)
    grants.unlink()
    rebuilt = run(7)
    assert requests[-1]["known_hash"] is None and rebuilt.snapshot_state == "created"
    primary._period_query.organization_id = "other-org"
    with pytest.raises(PeriodVerificationFailed):
        run(8)
    assert requests[-1]["known_hash"] is None and requests[-1]["selection_hash"] != key

    for failure, code in (
        (ConnectionError(), "period_source_unavailable"),
        (TimeoutError(), "period_source_timeout"),
        (ValueError(), "period_verification_failed"),
    ):

        async def unavailable(self, payload):
            raise failure

        monkeypatch.setattr(Transport, "fetch", unavailable)
        with pytest.raises(PeriodVerificationFailed) as caught:
            run(9)
        assert caught.value.code == code and caught.value.verified_at is None


def test_logistics_week_includes_empty_days_and_weighted_average():
    query = selection("period_logistics_overview", "week", 7)
    rows = [
        PeriodBucket(
            start=DAY + timedelta(days=n),
            rows=tuple(
                [PeriodObservation(value="12", shipments=3)]
                if n == 0
                else [PeriodObservation(value="8", shipments=1)]
                if n == 1
                else []
            ),
        )
        for n in range(7)
    ]
    data = PeriodDataset(unit="t", buckets=tuple(rows)).normalized(query)
    result = analyze_period(query, data)
    assert len(result.rows) == 7 and result.rows[-1][1] == "无记录"
    assert "平均每票 5.00 吨" in result.summary[1]
    assert "2025-03-03 的配送量最高" in result.summary[2]
    assert "2025-03-04 的配送量最低" in result.summary[3]
    with pytest.raises(ValueError):
        PeriodDataset(unit="t", buckets=tuple(rows[:-1])).normalized(query)


def test_month_rollup_uses_daily_observations_including_explicit_empty():
    query = selection().model_copy(
        update={
            "granularity": "month",
            "period_start": date(2025, 2, 1),
            "period_end_exclusive": date(2025, 3, 1),
        }
    )
    days = [
        PeriodBucket(
            start=query.period_start + timedelta(days=n),
            rows=((PeriodObservation(grade="A", value="1.25"),) if n < 2 else ()),
        )
        for n in range(28)
    ]
    publication = DailyPublication(
        schema_version="period-publication.v1",
        scope_hash="a" * 64,
        unit="t",
        data_as_of=datetime.now(UTC),
        days=days,
    )
    result = analyze_period(query, selected_dataset(publication, query))
    assert result.rows == (("2025-02", "2.5", "A"),)
    with pytest.raises(SalesProviderError):
        selected_dataset(publication.model_copy(update={"days": tuple(days[:-1])}), query)


def test_date_and_unit_contracts_fail_closed():
    with pytest.raises(ValidationError):
        selection(days=2)
    with pytest.raises(ValidationError):
        selection(grain="week", days=6)
    bucket = PeriodBucket(start=DAY, rows=(PeriodObservation(grade="A", value="0"),))
    with pytest.raises(ValueError):
        PeriodDataset(unit="CNY", buckets=(bucket,)).normalized(selection())
    assert (
        analyze_period(
            selection(), PeriodDataset(unit="t", buckets=(bucket,)).normalized(selection())
        ).rows[0][2]
        == "—"
    )


def test_period_listener_with_mtls_conditional_and_revoked_business_grant(tmp_path):
    from threading import Thread
    from app.cli.sales_provider import ServiceConfig, build_server
    from app.domain.analytics.period_dataset import PERIOD_PATH
    from app.infrastructure.db.period_metrics_provider import PeriodMetricsProvider
    from app.tests.test_sales_provider import write_test_identity

    write_test_identity(tmp_path)
    now = datetime.now(UTC)
    query = selection()
    scope = dict(
        query=query.model_dump(mode="json"),
        source_id=PERIOD_RULES[query.rule_id][1],
        actor_id="fixture",
        organization_id="org",
        binding="example",
        workspace="business",
        authorization_revision=1,
        rule_revision=0,
        timezone="Asia/Shanghai",
        entities=[],
        row_policies=["row"],
        field_policies=["field"],
        profile_version="p",
        source_binding_version="b",
        runtime=_kwargs()["runtime_snapshot"].model_dump(mode="json"),
    )
    digest = publication_scope(scope)
    grants = tmp_path / "access.json"
    pub = tmp_path / "daily.json"
    grants.write_text(
        json.dumps(
            [
                dict(
                    scope_hash=digest,
                    actor_id="fixture",
                    source_id=scope["source_id"],
                    valid_until=(now + timedelta(minutes=5)).isoformat(),
                    publication=str(pub),
                )
            ]
        )
    )
    pub.write_text(
        json.dumps(
            dict(
                schema_version="period-publication.v1",
                scope_hash=digest,
                unit="t",
                data_as_of=now.isoformat(),
                days=[dict(start=DAY.isoformat(), rows=[dict(grade="A", value="1.25")])],
            )
        )
    )
    cfg = ServiceConfig(
        address="127.0.0.1",
        port=8443,
        server_cert=tmp_path / "server.crt",
        server_key=tmp_path / "server.key",
        client_ca=tmp_path / "ca.crt",
        issuer_public_key=tmp_path / "issuer.pub",
        grants_file=grants,
        publication=pub,
        period_grants_file=grants,
    )
    with build_server(cfg.model_copy(update={"port": 0})) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            client = PeriodMetricsProvider(
                SimpleNamespace(
                    period_provider_url=f"https://127.0.0.1:{server.server_port}{PERIOD_PATH}",
                    period_provider_ca=tmp_path / "ca.crt",
                    period_provider_cert=tmp_path / "client.crt",
                    period_provider_key=tmp_path / "client.key",
                    period_provider_signing_key=tmp_path / "issuer.key",
                    period_provider_binding="example",
                )
            )

            def fetch(content=None, version=None):
                return asyncio.run(
                    client.fetch(
                        dict(
                            schema_version="period-query.v1",
                            request_id="r",
                            trace_id="r",
                            node_id="node",
                            selection=scope,
                            selection_hash=canonical_sha256(scope),
                            expires_at=(datetime.now(UTC) + timedelta(seconds=8)).isoformat(),
                            known_hash=content,
                            known_version=version,
                        )
                    )
                )

            first = fetch()
            assert (
                first.evidence(query, canonical_sha256(scope), "r", None).buckets[0].rows[0].value
                == "1.25"
            )
            assert fetch(first.content_hash, first.data_version).outcome == "unchanged"
            grants.write_text("[]")
            with pytest.raises(PermissionError):
                fetch(first.content_hash, first.data_version)
        finally:
            server.shutdown()
            worker.join()


def test_grade_query_uses_one_authorized_period_and_detects_unknown_units():
    import sqlite3
    from app.domain.db.period_aggregate import period_aggregate_sql

    db = sqlite3.connect(":memory:")
    db.execute("ATTACH DATABASE ':memory:' AS DISSUSER")
    db.execute(
        "CREATE TABLE DISSUSER.LF_CESHI (ORDER_NUM, ORDER_DATE, STATE_NAME, PRODUCT_NAME, CATEGORY_NAME, SALE_COUNT)"
    )
    db.create_function(
        "TRUNC", 2, lambda value, grain: value[:7] + "-01" if grain == "MM" else value[:10]
    )
    db.executemany(
        "INSERT INTO DISSUSER.LF_CESHI VALUES (?,?,?,?,?,?)",
        [
            ("1", "2025-03-03", "已完结", "A", "PP", 3),
            ("1", "2025-03-03", "已完结", "A", "PP", 3),
            ("2", "2025-03-03", "已完结", "B", "聚丙烯", 2),
            ("3", "2025-03-04", "已完结", "A", "PP", 20),
            ("4", "2025-03-03", "已取消", "A", "PP", 20),
        ],
    )
    sql = period_aggregate_sql("period_sales_volume", False)

    def rows():
        return sorted(
            db.execute(sql, {"period_start": "2025-03-03", "period_end": "2025-03-04"}).fetchall()
        )

    assert rows() == [("2025-03-03", "A", 3, None, 0), ("2025-03-03", "B", 2, None, 0)]
    db.execute("UPDATE DISSUSER.LF_CESHI SET CATEGORY_NAME='unknown' WHERE ORDER_NUM='2'")
    assert rows()[1][-1] == 1
    db.close()


def test_period_http_gate_defaults_off_and_requires_session():
    from app.tests.test_data_platform_api import client

    api, *_ = client()
    assert (
        api.post("/api/data/period/query", json=selection().model_dump(mode="json")).status_code
        == 503
    )
    from app.core.flags import require_flag

    api, *_ = client(authenticate=False)
    api.app.dependency_overrides[require_flag("period_data_snapshots_v1")] = lambda: None
    assert (
        api.post("/api/data/period/query", json=selection().model_dump(mode="json")).status_code
        == 401
    )
