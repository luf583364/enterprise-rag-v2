from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.api.auth import require_admin
from app.application.bootstrap.container import get_container
from app.application.data_services.entity_registry_approval_catalog import (
    ApprovedEntityRegistryField,
)
from app.application.data_services.entity_registry_service import EntityRegistryService
from app.core.config import FeatureFlags, Settings, get_settings
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.domain.entity_registry.ports import EnabledEntityRegistrySource
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_entity_registry_store import SqliteEntityRegistryStore
from app.main import app

_SECRET = "entity-registry-admin-secret"


class _ApprovedSources:
    def is_source_enabled(self, source_id: str) -> bool:
        return source_id == "source-test"

    def enabled_sources(self) -> tuple[EnabledEntityRegistrySource, ...]:
        return (
            EnabledEntityRegistrySource(
                source_id="source-test",
                display_name="测试销售数据源",
                source_type="analytics",
            ),
            EnabledEntityRegistrySource(
                source_id="knowledge-test",
                display_name="测试知识库",
                source_type="knowledge",
            ),
        )


class _ApprovedFields:
    def __init__(self, *, allow: bool = True) -> None:
        self._allow = allow

    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        return self._allow and (source_id, logical_field_ref) == (
            "source-test",
            "product.logical_code",
        )

    def approved_fields(self) -> tuple[ApprovedEntityRegistryField, ...]:
        return (
            (
                ApprovedEntityRegistryField(
                    source_id="source-test",
                    logical_field_ref="product.logical_code",
                    display_name="测试产品编码",
                ),
            )
            if self._allow
            else ()
        )


@pytest.fixture(autouse=True)
def _clear_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def test_entity_registry_route_is_feature_gated_before_service_access(tmp_path):
    service = _service(tmp_path)
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        entity_registry_service=service
    )

    response = TestClient(app).get("/api/admin/entity-registry")

    assert response.status_code == 503
    assert "FF_V2_ENTITY_REGISTRY_V1" in str(response.json()["detail"])


def test_entity_registry_enabled_without_service_is_503():
    app.dependency_overrides[require_flag("entity_registry_v1")] = lambda: None
    app.dependency_overrides[require_admin] = lambda: _admin_principal()
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(entity_registry_service=None)

    response = TestClient(app).get("/api/admin/entity-registry")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "ENTITY_REGISTRY_UNAVAILABLE"


def test_entity_registry_persistence_failure_is_safe_503():
    class _UnavailableService:
        def list_drafts(self):
            raise OperationalError(
                "select drafts",
                {},
                RuntimeError("secret sqlite location must not leak"),
            )

    client = _enabled_client(_UnavailableService())

    response = client.get("/api/admin/entity-registry/entities")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "ENTITY_REGISTRY_UNAVAILABLE"
    assert "secret sqlite" not in response.text


def test_entity_registry_route_requires_administrator(tmp_path):
    service = _service(tmp_path)
    app.dependency_overrides[require_flag("entity_registry_v1")] = lambda: None
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        entity_registry_service=service
    )
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=_SECRET,
        persistence_backend="memory",
        flags=FeatureFlags(entity_registry_v1=True),
        _env_file=None,
    )
    client = TestClient(app)

    assert client.get("/api/admin/entity-registry").status_code == 401
    assert (
        client.get("/api/admin/entity-registry", headers={"X-API-Key": "incorrect"}).status_code
        == 401
    )
    assert (
        client.get("/api/admin/entity-registry", headers={"X-API-Key": _SECRET}).status_code == 200
    )

    def _forbid():
        raise HTTPException(status_code=403, detail="administrator role required")

    app.dependency_overrides[require_admin] = _forbid
    assert client.get("/api/admin/entity-registry").status_code == 403


def test_entity_registry_admin_api_create_publish_update_and_rollback(tmp_path):
    service = _service(tmp_path)
    client = _enabled_client(service)

    empty = client.get("/api/admin/entity-registry")
    assert empty.status_code == 200
    assert empty.json()["runtime_state"] is None
    assert empty.json()["preview"]["validation"]["valid"] is False

    binding_options = client.get("/api/admin/entity-registry/binding-options")
    assert binding_options.status_code == 200
    assert binding_options.json() == [
        {
            "source_id": "source-test",
            "logical_field_ref": "product.logical_code",
            "display_name": "测试产品编码",
        }
    ]

    binding_sources = client.get("/api/admin/entity-registry/binding-sources")
    assert binding_sources.status_code == 200
    assert binding_sources.json() == [
        {
            "source_id": "source-test",
            "display_name": "测试销售数据源",
            "source_type": "analytics",
            "binding_enabled": True,
        },
        {
            "source_id": "knowledge-test",
            "display_name": "测试知识库",
            "source_type": "knowledge",
            "binding_enabled": False,
        },
    ]

    created = client.post("/api/admin/entity-registry/entities", json=_create_body())
    assert created.status_code == 201
    assert created.json()["revision"] == 1
    assert created.json()["canonical_name"] == "Product A"

    listed = client.get("/api/admin/entity-registry/entities")
    assert listed.status_code == 200
    assert [item["entity_id"] for item in listed.json()] == ["entity-product-a"]

    validation = client.post("/api/admin/entity-registry/validate")
    assert validation.status_code == 200
    assert validation.json() == {"valid": True, "blocking_issues": [], "warnings": []}

    first = client.post(
        "/api/admin/entity-registry/publish",
        json={
            "idempotency_key": "publish-1",
            "expected_draft_revisions": {"entity-product-a": 1},
            "expected_active_release_id": None,
        },
    )
    assert first.status_code == 201
    first_payload = first.json()
    first_release_id = first_payload["release"]["release_id"]
    assert first_payload["runtime_state"]["active_release_id"] == first_release_id
    assert first_payload["idempotent_replay"] is False

    replay = client.post(
        "/api/admin/entity-registry/publish",
        json={
            "idempotency_key": "publish-1",
            "expected_draft_revisions": {"entity-product-a": 1},
            "expected_active_release_id": None,
        },
    )
    assert replay.status_code == 201
    assert replay.json()["idempotent_replay"] is True

    updated_body = _create_body()
    updated_body.pop("entity_id")
    updated_body["revision"] = 1
    updated_body["canonical_name"] = "Product A Revised"
    updated = client.patch(
        "/api/admin/entity-registry/entities/entity-product-a",
        json=updated_body,
    )
    assert updated.status_code == 200
    assert updated.json()["revision"] == 2

    stale = client.patch(
        "/api/admin/entity-registry/entities/entity-product-a",
        json=updated_body,
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "ENTITY_REGISTRY_CONFLICT"

    second = client.post(
        "/api/admin/entity-registry/publish",
        json={
            "idempotency_key": "publish-2",
            "expected_draft_revisions": {"entity-product-a": 2},
            "expected_active_release_id": first_release_id,
        },
    )
    assert second.status_code == 201
    second_release_id = second.json()["release"]["release_id"]

    releases = client.get("/api/admin/entity-registry/releases")
    assert releases.status_code == 200
    assert [item["release_version"] for item in releases.json()] == [1, 2]
    serialized = str(releases.json())
    assert "snapshot_json" not in serialized
    assert "idempotency_key" not in serialized
    assert "updated_by" not in serialized

    rollback = client.post(
        f"/api/admin/entity-registry/releases/{first_release_id}/activate",
        json={
            "expected_active_release_id": second_release_id,
            "reason": "restore reviewed release",
        },
    )
    assert rollback.status_code == 200
    assert rollback.json()["active_release_id"] == first_release_id


def test_publish_blocker_is_422_and_never_moves_runtime_pointer(tmp_path):
    service = _service(tmp_path, allow_fields=False)
    client = _enabled_client(service)
    assert (
        client.post("/api/admin/entity-registry/entities", json=_create_body()).status_code == 201
    )

    blocked = client.post(
        "/api/admin/entity-registry/publish",
        json={
            "idempotency_key": "blocked-publish",
            "expected_draft_revisions": {"entity-product-a": 1},
            "expected_active_release_id": None,
        },
    )

    assert blocked.status_code == 422
    assert blocked.json()["detail"]["code"] == "ENTITY_REGISTRY_PUBLISH_BLOCKED"
    assert {item["code"] for item in blocked.json()["detail"]["validation"]["blocking_issues"]} == {
        "LOGICAL_FIELD_NOT_APPROVED"
    }
    assert service.runtime_state() is None
    assert service.list_releases() == ()


def test_entity_registry_requests_reject_extra_fields_and_missing_cas_token(tmp_path):
    client = _enabled_client(_service(tmp_path))
    body = _create_body()
    body["sql"] = "select hidden"

    assert client.post("/api/admin/entity-registry/entities", json=body).status_code == 422
    assert (
        client.post(
            "/api/admin/entity-registry/publish",
            json={
                "idempotency_key": "missing-cas",
                "expected_draft_revisions": {"entity-product-a": 1},
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/admin/entity-registry/publish",
            json={
                "idempotency_key": "empty-cas",
                "expected_draft_revisions": {"entity-product-a": 1},
                "expected_active_release_id": "",
            },
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/admin/entity-registry/entities/{'x' * 81}",
            json={
                "revision": 1,
                **{key: value for key, value in _create_body().items() if key != "entity_id"},
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/admin/entity-registry/publish",
            json={
                "idempotency_key": "negative-revision",
                "expected_draft_revisions": {"entity-product-a": 0},
                "expected_active_release_id": None,
            },
        ).status_code
        == 422
    )


def test_entity_registry_not_found_and_openapi_registration(tmp_path):
    client = _enabled_client(_service(tmp_path))
    update = _create_body()
    update.pop("entity_id")
    update["revision"] = 1

    missing_entity = client.patch(
        "/api/admin/entity-registry/entities/missing-entity",
        json=update,
    )
    missing_release = client.post(
        "/api/admin/entity-registry/releases/missing-release/activate",
        json={"expected_active_release_id": None, "reason": "reviewed rollback"},
    )
    openapi = client.get("/openapi.json")

    assert missing_entity.status_code == 404
    assert missing_release.status_code == 404
    assert missing_entity.json()["detail"]["code"] == "ENTITY_REGISTRY_NOT_FOUND"
    assert "/api/admin/entity-registry/publish" in openapi.json()["paths"]


def _service(tmp_path, *, allow_fields: bool = True) -> EntityRegistryService:
    engine = make_engine(f"sqlite:///{tmp_path / 'entity-registry-api.db'}")
    init_db(engine)
    store = SqliteEntityRegistryStore(make_session_factory(engine))
    return EntityRegistryService(
        store=store,
        sources=_ApprovedSources(),
        fields=_ApprovedFields(allow=allow_fields),
        clock=lambda: datetime(2026, 8, 14, 9, 0, tzinfo=UTC),
    )


def _enabled_client(service: object) -> TestClient:
    app.dependency_overrides[require_flag("entity_registry_v1")] = lambda: None
    app.dependency_overrides[require_admin] = lambda: _admin_principal()
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        entity_registry_service=service
    )
    return TestClient(app)


def _admin_principal() -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id="admin-entity-registry",
        username="admin",
        display_name="Registry Administrator",
        email=None,
        department=None,
        role=UserRole.ADMIN,
        must_change_password=False,
        session_id="entity-registry-test",
        expires_at=datetime(2026, 8, 15, tzinfo=UTC),
    )


def _create_body() -> dict:
    return {
        "entity_id": "entity-product-a",
        "canonical_name": "Product A",
        "entity_type": "product",
        "aliases": [{"value": "Product-A"}],
        "source_bindings": [
            {
                "source_id": "source-test",
                "logical_field_ref": "product.logical_code",
                "match_value": "PRODUCT_A",
            }
        ],
        "enabled": True,
    }
