"""P9 gate — DB 治理加固 (docs/decisions/p7_p11_execution_plan.md §P9).

Same rules as test_gate_p0 (pins stay green; skip-marked specs are the phase
contract, placeholder bodies replaced per the 2026-07-02 ruling).
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

API_KEY_HEADERS = {"X-API-Key": "test-key-123456"}


def _admin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_UI", "true")
    monkeypatch.setenv("API_KEY", "test-key-123456")
    from app.core import config

    config.get_settings.cache_clear()


# --- contract pins (keep green throughout) -----------------------------------


def test_env_secret_provider_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """The working default: env-backed, empty-string counts as absent."""
    from app.infrastructure.secrets import EnvSecretProvider, SecretProvider

    provider = EnvSecretProvider()
    assert isinstance(provider, SecretProvider)
    monkeypatch.setenv("P9_GATE_SECRET", "s3cret-value")
    assert provider.get("P9_GATE_SECRET") == "s3cret-value"
    monkeypatch.setenv("P9_GATE_SECRET", "   ")
    assert provider.get("P9_GATE_SECRET") is None
    assert provider.get("P9_GATE_SECRET_MISSING") is None


def test_datasources_no_secret_leak_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """P4 behavior that P9 must preserve: masked hosts, zero secret material."""
    _admin_env(monkeypatch)
    response = client.get("/api/admin/datasources", headers=API_KEY_HEADERS)
    assert response.status_code == 200
    assert "password" not in json.dumps(response.json()).lower()


# --- acceptance spec (Codex: implement, then remove skip) ---------------------


@pytest.mark.skip(reason="P9-1 Codex: db passwords resolved via SecretProvider")
def test_p9_1_db_password_resolved_via_secret_provider() -> None:
    """infrastructure/db/factory.py resolves connection passwords through the
    container's secret_provider (container gains the attribute, default
    EnvSecretProvider): with a fake provider returning a known value for the
    slot's secret name, the built engine/executor receives THAT value (assert
    via the connection URL/config the factory produces — no live DB connect);
    with the provider returning None, behavior falls back to the config-inline
    value exactly as today (${ENV} expansion keeps working — zero breakage
    for existing .env setups). No vault client anywhere."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P9-2 Codex: per-role row filters, catalog-validated")
def test_p9_2_row_filter_injected_per_role_and_validated() -> None:
    """QueryCatalogItemConfig gains optional row_filters: dict[role, WHERE
    fragment]. Build a catalog item with row_filters={'sales': 'REGION = :
    region'} (placeholder must be declared in required/optional slots — the
    fragment goes through the SAME _validate_catalog_sql discipline: semicolon
    → ValueError, forbidden verb → ValueError, undeclared placeholder →
    ValueError). DbService.query with role='sales' produces SQL containing the
    fragment ANDed in with the param bound; role without a filter produces
    today's SQL byte-identical (default-empty = zero behavior change —
    existing db tests pass unmodified)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P9-3 Codex: role→field matrix prunes result columns")
def test_p9_3_role_field_matrix_prunes_columns() -> None:
    """QueryCatalogItemConfig gains optional role_fields: dict[role,
    list[str]]. With role_fields={'logistics': ['ORDERNUM']} on a two-column
    catalog item and an InMemorySqlExecutor returning one row:
    query(role='logistics') → result rows/fields contain ORDERNUM only;
    query(role='system') → both columns (unconfigured role = current
    behavior); a role_fields entry naming a column outside result_fields →
    ValueError at catalog build (loud config error, not silent typo)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P9-4 Codex: denied audit durable before return")
def test_p9_4_denied_audit_visible_before_return(tmp_path) -> None:
    """The P7 outbox closes the loop for the deny path specifically: DbService
    with outbox + a BROKEN sink, query() hitting a policy deny (role not in
    catalog roles) returns the denied DTO normally AND the outbox already
    holds the pending audit row with outcome='denied' at the moment query()
    returns — the caller can crash immediately after and the deny is still
    on durable record (audit-before-return, the P9 hardening promise)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")
