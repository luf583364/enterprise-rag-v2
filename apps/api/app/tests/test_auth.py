from fastapi import HTTPException, status
from fastapi.testclient import TestClient

from app.api.auth import require_api_key, resolve_role
from app.application.container import Container, get_container
from app.application.db_service import DbService
from app.core.app_config import AppConfig, GovernedQueryConfig, QueryCatalogItemConfig
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.observability.badcase import BadCaseStore
from app.main import app

client = TestClient(app)

_ORDER = "RD0792504250068"
_SECRET = "test-secret"
_INTERNAL_VALUES = [
    r"E:\private\source.pdf",
    "kb-secret",
    "row-999",
    "SHOULD_NOT_LEAK",
]


def test_require_api_key_rejects_missing_bad_and_placeholder_keys():
    configured = Settings(api_key=_SECRET, _env_file=None)
    placeholder = Settings(api_key="change_me", _env_file=None)

    for supplied, settings in [("", configured), ("wrong", configured), (_SECRET, placeholder)]:
        try:
            require_api_key(supplied, settings)
        except HTTPException as exc:
            assert exc.status_code == status.HTTP_401_UNAUTHORIZED
        else:  # pragma: no cover - explicit failure reads better.
            raise AssertionError("invalid API key must be rejected")


def test_require_api_key_accepts_valid_key_and_resolve_role_uses_single_seam():
    settings = Settings(api_key=_SECRET, admin_role="admin", _env_file=None)

    assert require_api_key(_SECRET, settings) is None
    assert resolve_role(_SECRET, settings) == "admin"
    assert resolve_role("", settings) == "system"


def test_observability_promote_requires_api_key_and_accepts_valid_key(monkeypatch):
    container = Container()
    container.badcase_store = BadCaseStore()
    badcase = container.badcase_store.capture_pending("new owner case", label="review")
    _enable_observability(container, api_key=_SECRET)
    monkeypatch.setattr("app.api.observability._load_frozen_eval_inputs", lambda: [])
    try:
        missing = client.post(f"/api/observability/badcases/{badcase.case_id}/promote")
        wrong = client.post(
            f"/api/observability/badcases/{badcase.case_id}/promote",
            headers={"X-API-Key": "wrong"},
        )
        ok = client.post(
            f"/api/observability/badcases/{badcase.case_id}/promote",
            headers={"X-API-Key": _SECRET},
        )

        assert missing.status_code == 401
        assert wrong.status_code == 401
        assert ok.status_code == 200
        assert ok.json()["status"] == "promoted"
    finally:
        app.dependency_overrides.clear()


def test_chat_stays_open_but_role_threads_into_access_policy():
    container = _container_with_admin_only_db(extra_internal_values=[])
    _enable_chat(container, api_key=_SECRET)
    try:
        public = client.post(
            "/api/chat",
            json={"message": f"\u8ba2\u5355 {_ORDER} \u8be6\u60c5", "stream": False},
        )
        admin = client.post(
            "/api/chat",
            json={"message": f"\u8ba2\u5355 {_ORDER} \u8be6\u60c5", "stream": False},
            headers={"X-API-Key": _SECRET},
        )

        assert public.status_code == 200
        assert public.json()["route"] == "db"
        assert public.json()["table"] is None
        assert public.json()["citations"] == []
        assert admin.status_code == 200
        assert admin.json()["table"]["rows"] == [[_ORDER]]
    finally:
        app.dependency_overrides.clear()


def test_db_result_and_citation_boundary_do_not_leak_internal_columns():
    container = _container_with_admin_only_db(extra_internal_values=_INTERNAL_VALUES)
    _enable_chat(container, api_key=_SECRET)
    try:
        response = client.post(
            "/api/chat",
            json={"message": f"\u8ba2\u5355 {_ORDER} \u8be6\u60c5", "stream": False},
            headers={"X-API-Key": _SECRET},
        )

        assert response.status_code == 200
        body = response.json()
        serialized = str(body)
        assert body["table"]["columns"] == ["ORDERNUM"]
        assert body["table"]["rows"] == [[_ORDER]]
        assert body["citations"][0]["source_type"] == "db_row"
        assert body["citations"][0]["preview_text"] == f"ORDERNUM={_ORDER}"
        for internal in _INTERNAL_VALUES:
            assert internal not in serialized
    finally:
        app.dependency_overrides.clear()


def _container_with_admin_only_db(*, extra_internal_values: list[str]) -> Container:
    container = Container()
    container.db_service = DbService(
        InMemorySqlExecutor({("sales_order", _ORDER): [[_ORDER, *extra_internal_values]]}),
        catalog=build_query_catalog(
            AppConfig(
                governed_query=GovernedQueryConfig(
                    catalog=[
                        QueryCatalogItemConfig(
                            id="sales_order_detail",
                            query_type="sales_order",
                            db_slot="sales_db",
                            required_slots=["order_no"],
                            roles=["admin"],
                            max_rows=1,
                            sql=(
                                "SELECT ORDERNUM FROM DISSUSER.OR_ORDER "
                                "WHERE ORDERNUM = :order_no AND ROWNUM <= 1"
                            ),
                            result_fields=["ORDERNUM"],
                        )
                    ]
                )
            )
        ),
    )
    return container


def _enable_chat(container: Container, *, api_key: str) -> None:
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=api_key, admin_role="admin", _env_file=None
    )


def _enable_observability(container: Container, *, api_key: str) -> None:
    app.dependency_overrides[require_flag("observability")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=api_key, admin_role="admin", _env_file=None
    )
