import hashlib
import io
import json
from pathlib import Path
import runpy
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api.auth import get_identity_service, require_authenticated, optional_principal
from app.api.foreign_trade import router, trade_admin
from app.application.data_services.foreign_trade_snapshot import read_foreign_trade_snapshot
from app.core.config import FeatureFlags, get_settings
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    EffectiveCapabilityService,
)
from app.domain.identity.models import UserStatus
from app.schemas.foreign_trade import ForeignTradeSnapshot
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)

ROOT = Path(__file__).resolve().parents[4]
preprocess = runpy.run_path(str(ROOT / "scripts/foreign_trade/preprocess.py"))


def row(record_id="1", day="2026-09-01", buyer=None):
    return dict(
        source="IMP_AMERICA_BL_SEA",
        id=record_id,
        source_index=int(record_id),
        date=day,
        buyer=buyer
        or dict(
            source_id="buyer-1", name_matching="SYNTHETIC BUYER", name_original="Synthetic buyer"
        ),
        supplier=dict(source_id="supplier-1", name_original="Synthetic supplier"),
        origin="CN",
        bucket="raw_material_candidate",
        product="原料候选",
        description="SYNTHETIC PP RESIN",
        hs_code="390210",
        bill="TEST",
        rule_hash="a" * 64,
        human_verified=False,
    )


def payload(rows=None):
    stream = "\n".join(json.dumps(item) for item in (rows or [row(), row("2", "2026-10-01")]))
    data = preprocess["summarize"](
        SimpleNamespace(open=lambda **_: io.StringIO(stream)), "b" * 64, "soho_pp_all_records.json"
    )
    return dict(data, snapshot_id="c" * 64)


def publish(tmp_path, data=None):
    data = data or payload()
    root = tmp_path / "data/foreign_trade"
    version = root / data["snapshot_id"]
    version.mkdir(parents=True)
    raw = json.dumps(data).encode()
    (version / "dashboard.json").write_bytes(raw)
    (root / "current").write_text(
        json.dumps(dict(snapshot_id=data["snapshot_id"], sha256=hashlib.sha256(raw).hexdigest()))
    )
    return version / "dashboard.json"


def test_preprocessing_reconciles_and_preserves_missing_identity():
    rows = [row(), row("2", "2026-10-01"), row("3", None, dict(source_id=None, name_matching=None))]
    data = ForeignTradeSnapshot.model_validate(payload(rows))
    cohort = data.cohorts[0]
    assert (
        cohort.records,
        cohort.buyer_count,
        cohort.repeat_buyers,
        cohort.missing_buyer,
        cohort.missing_date,
    ) == (3, 1, 1, 1, 1)
    assert cohort.buyers[0].records == 2
    assert cohort.buyers[0].evidence[0].record_id == "2"
    assert [item.month for item in cohort.months] == ["2026-09", "2026-10"]


def test_refresh_reuses_verified_version_without_classifying_again(tmp_path, monkeypatch, capsys):
    source = tmp_path / "soho_pp_all_records.json"
    source.write_text(
        json.dumps(
            [
                dict(
                    id="1",
                    data_source="IMP_AMERICA_BL_SEA",
                    date="2026-10-01 00:00:00",
                    prod_desc="PP RESIN",
                    hs_code="390210",
                )
            ]
        ),
        encoding="utf-8",
    )
    preprocess["run"](tmp_path)
    first = read_foreign_trade_snapshot(tmp_path)
    monkeypatch.setitem(
        preprocess["run"].__globals__,
        "array_items",
        lambda _: pytest.fail("unchanged input must not be classified again"),
    )
    preprocess["run"](tmp_path)
    assert read_foreign_trade_snapshot(tmp_path) == first
    assert '"reused": true' in capsys.readouterr().out
    records = tmp_path / "data/foreign_trade" / first.snapshot_id / "records.jsonl"
    records.write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="integrity"):
        preprocess["run"](tmp_path)
    assert read_foreign_trade_snapshot(tmp_path) == first


def test_duplicate_identity_fails_publication():
    with pytest.raises(ValueError, match="Duplicate"):
        payload([row(), row()])


@pytest.mark.parametrize("text", ["[{} ,]", "[{}", "[{}] garbage", "[1]"])
def test_streaming_source_rejects_malformed_arrays(tmp_path, text):
    path = tmp_path / "input.json"
    path.write_text(text)
    with pytest.raises(ValueError):
        list(preprocess["array_items"](path))


def test_artifact_is_readonly_and_detects_tampering(tmp_path):
    path = publish(tmp_path)
    before = path.read_bytes()
    assert read_foreign_trade_snapshot(tmp_path).records == 2
    assert path.read_bytes() == before
    path.write_bytes(before + b" ")
    with pytest.raises(ValueError, match="integrity"):
        read_foreign_trade_snapshot(tmp_path)


def test_artifact_rejects_path_escape_and_extra_fields(tmp_path):
    publish(tmp_path)
    pointer = tmp_path / "data/foreign_trade/current"
    pointer.write_text(json.dumps(dict(snapshot_id="../../private", sha256="a" * 64)))
    with pytest.raises(ValueError):
        read_foreign_trade_snapshot(tmp_path)
    with pytest.raises(ValueError):
        ForeignTradeSnapshot.model_validate(dict(payload(), credentials="must never be exposed"))


def client(tmp_path, *, enabled=True, authenticated=True, audit_failure=False, changed=False):
    publish(tmp_path)
    app = FastAPI()
    app.include_router(router)
    actor = SimpleNamespace(
        actor_id="test-admin", actor_username="tester", authorization_revision=1
    )
    events = []

    def record(**values):
        if audit_failure:
            raise RuntimeError("audit failed")
        events.append(values)

    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        flags=SimpleNamespace(foreign_trade_dashboard_v1=enabled), foreign_trade_data_root=tmp_path
    )
    if authenticated:
        app.dependency_overrides[trade_admin] = lambda: actor
        app.dependency_overrides[require_authenticated] = lambda: object()
        app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
            authorization=SimpleNamespace(
                resolve=lambda _: SimpleNamespace(authorization_revision=2) if changed else actor,
                require=lambda *_: None,
            ),
            store=SimpleNamespace(record_activity=record),
        )
    return TestClient(app), events


def test_enabled_endpoint_audits_and_disables_cache(tmp_path):
    api, events = client(tmp_path)
    result = api.get("/api/data/foreign-trade/snapshot")
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    assert events[0]["metadata"]["snapshot_id"] == "c" * 64
    assert result.json()["request_id"] == events[0]["metadata"]["request_id"]


@pytest.mark.parametrize(
    "options,status",
    [
        ({"enabled": False}, 503),
        ({"audit_failure": True}, 503),
        ({"changed": True}, 403),
    ],
)
def test_disabled_failed_audit_and_revocation_deliver_no_data(tmp_path, options, status):
    api, _ = client(tmp_path, **options)
    response = api.get("/api/data/foreign-trade/snapshot")
    assert response.status_code == status
    assert "Synthetic buyer" not in response.text


def test_flag_is_default_off_and_mirrors_exist(monkeypatch):
    monkeypatch.delenv("FF_V2_FOREIGN_TRADE_DASHBOARD_V1", raising=False)
    assert FeatureFlags.model_fields["foreign_trade_dashboard_v1"].default is False
    assert "FF_V2_FOREIGN_TRADE_DASHBOARD_V1=false" in (ROOT / ".env.example").read_text(
        encoding="utf-8"
    )
    assert "foreign_trade_dashboard_v1: false" in (
        ROOT / "apps/api/config/application.example.yaml"
    ).read_text(encoding="utf-8")
    assert local_application_config(ROOT)["feature_flags"]["foreign_trade_dashboard_v1"] is True
    assert "FF_V2_FOREIGN_TRADE_DASHBOARD_V1=true" in local_environment_text(ROOT)


@pytest.mark.parametrize(
    "credential,capabilities",
    [
        ("auth_session", frozenset({"business.analytics.execute"})),
        ("legacy_api_key", frozenset({"system.platform.manage"})),
    ],
)
def test_real_auth_dependency_rejects_analysts_and_deployment_keys(
    tmp_path, credential, capabilities
):
    api, events = client(tmp_path)
    del api.app.dependency_overrides[trade_admin]
    context = AuthorizationContext(
        actor_id="tester",
        actor_username="tester",
        user_status=UserStatus.ACTIVE,
        role_keys=(),
        capability_keys=capabilities,
        authorization_revision=1,
        credential_kind=credential,
    )
    authorization = EffectiveCapabilityService(None)
    authorization.resolve = lambda _: context
    api.app.dependency_overrides[require_authenticated] = lambda: SimpleNamespace(user_id="tester")
    api.app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=authorization
    )
    response = api.get("/api/data/foreign-trade/snapshot")
    assert response.status_code == 403
    assert not events


def test_anonymous_cannot_read_snapshot(tmp_path):
    api, events = client(tmp_path)
    del api.app.dependency_overrides[trade_admin]
    del api.app.dependency_overrides[require_authenticated]
    api.app.dependency_overrides[optional_principal] = lambda: None
    assert api.get("/api/data/foreign-trade/snapshot").status_code == 401
    assert not events
