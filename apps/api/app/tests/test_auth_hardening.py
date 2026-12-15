"""Authentication upgrades preserve old credentials without racing password resets."""

import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select

from app.application.access.identity_service import IdentityService, InvalidCredentials
from app.domain.identity import passwords
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.tables import AuthSessionRow

PASSWORD = "Manufacturing-2026!"


def test_activity_ip_uses_server_resolved_peer_instead_of_raw_forwarded_header():
    from starlette.requests import Request
    from app.api.identity import _client_ip

    request = Request(
        {
            "type": "http",
            "client": ("192.0.2.10", 12345),
            "headers": [(b"x-forwarded-for", b"203.0.113.7")],
        }
    )
    assert _client_ip(request) == "192.0.2.10"


def legacy_hash():
    salt = b"legacy-test-salt!"
    digest = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "$".join(
        (
            "scrypt",
            "16384",
            "8",
            "1",
            *(base64.urlsafe_b64encode(value).decode().rstrip("=") for value in (salt, digest)),
        )
    )


def service(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'identity.db').as_posix()}")
    init_db(engine)
    store = IdentityStore(make_session_factory(engine))
    identity = IdentityService(store, session_ttl_seconds=3600)
    user = identity.bootstrap_admin(username="admin", display_name="Admin", password=PASSWORD)
    store.update_password(user.user_id, password_hash=legacy_hash(), must_change_password=False)
    return identity, user


def test_correct_legacy_password_upgrades_once_without_reset(tmp_path):
    identity, user = service(tmp_path)
    before = identity.store.get_user(user.user_id).password_hash
    assert passwords.password_needs_rehash(before)
    with pytest.raises(InvalidCredentials):
        identity.login("admin", "incorrect")
    assert identity.store.get_user(user.user_id).password_hash == before
    login = identity.login("admin", PASSWORD)
    after = identity.store.get_user(user.user_id).password_hash
    assert after.startswith("scrypt$16384$8$5$")
    assert not login.principal.must_change_password
    assert passwords.verify_password(PASSWORD, after)
    identity.login("admin", PASSWORD)
    assert identity.store.get_user(user.user_id).password_hash == after


def test_reset_after_verification_cannot_create_a_session_or_restore_old_hash(
    tmp_path, monkeypatch
):
    identity, user = service(tmp_path)
    create = identity.store.create_session
    replacement = passwords.hash_password("Reset-password-2026!")

    def reset_then_create(**kwargs):
        identity.store.update_password(
            user.user_id, password_hash=replacement, must_change_password=True
        )
        return create(**kwargs)

    monkeypatch.setattr(identity.store, "create_session", reset_then_create)
    with pytest.raises(InvalidCredentials):
        identity.login("admin", PASSWORD)
    assert identity.store.get_user(user.user_id).password_hash == replacement
    with identity.store._sessions() as db:
        assert db.scalar(select(func.count()).select_from(AuthSessionRow)) == 0


def test_two_legacy_logins_do_not_overwrite_each_other_or_fail_a_valid_password(
    tmp_path, monkeypatch
):
    identity, _ = service(tmp_path)
    create = identity.store.create_session
    barrier = Barrier(2)

    def synchronized_create(**kwargs):
        if kwargs.get("replacement_password_hash"):
            barrier.wait(timeout=10)
        return create(**kwargs)

    monkeypatch.setattr(identity.store, "create_session", synchronized_create)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: identity.login("admin", PASSWORD), range(2)))
    assert all(identity.authenticate(result.token) is not None for result in results)


def test_new_work_factors_do_not_downgrade_stronger_hashes():
    encoded = passwords.hash_password(PASSWORD)
    assert not passwords.password_needs_rehash(encoded.replace("$16384$8$5$", "$32768$8$5$"))
    assert not passwords.verify_password(None, encoded)
    assert not passwords.verify_password("x" * 10000, encoded)


@pytest.mark.parametrize(
    "origin",
    [
        "https://attacker.invalid",
        "null",
        "http://testserver/other",
        "http://testserver:81",
        "http://user@testserver",
    ],
)
def test_login_and_cookie_writes_reject_untrusted_origins_without_state_change(tmp_path, origin):
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from app.api import auth, identity as routes
    from app.core.config import Settings, get_settings

    identity, _ = service(tmp_path)
    settings = Settings(_env_file=None, cors_origins="http://testserver")
    local = FastAPI()
    local.include_router(routes.router)
    local.dependency_overrides.update(
        {auth.get_identity_service: lambda: identity, get_settings: lambda: settings}
    )

    @local.post("/write")
    def write(principal=Depends(auth.require_authenticated)):
        return {"actor_id": principal.user_id}

    with TestClient(local) as client:
        credentials = {"username": "admin", "password": PASSWORD}
        assert (
            client.post("/api/auth/login", json=credentials, headers={"Origin": origin}).status_code
            == 403
        )
        assert identity.store.get_user_by_username("admin").failed_login_count == 0
        assert (
            client.post(
                "/api/auth/login", json=credentials, headers={"Origin": "http://testserver"}
            ).status_code
            == 200
        )
        assert client.post("/write", json={}, headers={"Origin": origin}).status_code == 403
        assert client.post("/api/auth/logout", headers={"Origin": origin}).status_code == 403
        assert client.get("/api/auth/me").status_code == 200
        assert (
            client.post("/write", json={}, headers={"Origin": "http://testserver"}).status_code
            == 200
        )
        assert (
            client.post("/api/auth/logout", headers={"Origin": "http://testserver"}).status_code
            == 200
        )
        assert client.get("/api/auth/me").status_code == 401


def test_production_requires_secure_cookie_and_https_origins():
    from app.api.auth import validate_auth_configuration
    from app.core.config import Settings

    validate_auth_configuration(Settings(_env_file=None, app_env="dev"))
    for overrides in (
        {"auth_cookie_secure": False},
        {"cors_origins": "http://ui.example"},
        {"cors_origins": "*"},
    ):
        options = {
            "app_env": "production",
            "auth_cookie_secure": True,
            "cors_origins": "https://ui.example",
        } | overrides
        with pytest.raises(RuntimeError):
            validate_auth_configuration(Settings(_env_file=None, **options))
    validate_auth_configuration(
        Settings(
            _env_file=None,
            app_env="production",
            auth_cookie_secure=True,
            cors_origins="https://ui.example",
        )
    )


def test_origin_guard_distinguishes_browser_writes_from_explicit_json_clients():
    from fastapi import HTTPException, Request
    from app.api.auth import require_trusted_origin
    from app.core.config import Settings

    settings = Settings(_env_file=None)

    def request(headers):
        return Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/write",
                "scheme": "http",
                "server": ("testserver", 80),
                "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
            }
        )

    require_trusted_origin(request({"content-type": "Application/JSON; charset=utf-8"}), settings)
    require_trusted_origin(request({"origin": "http://TESTSERVER:80"}), settings)
    for headers in (
        {"sec-fetch-site": "same-origin", "content-type": "application/json"},
        {"content-type": "application/x-www-form-urlencoded"},
        {"origin": "http://testserver", "sec-fetch-site": "cross-site"},
        {"origin": "http://testserver:0"},
    ):
        with pytest.raises(HTTPException) as failure:
            require_trusted_origin(request(headers), settings)
        assert failure.value.status_code == 403


def test_staging_login_and_cookie_writes_require_https_from_trusted_proxy(tmp_path):
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    from app.api import auth, identity as routes
    from app.core.config import Settings, get_settings

    identity, _ = service(tmp_path)
    settings = Settings(
        _env_file=None,
        app_env="staging",
        auth_cookie_secure=True,
        cors_origins="https://testserver",
    )
    app = FastAPI()
    app.include_router(routes.router)
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="192.0.2.1")
    app.dependency_overrides.update(
        {auth.get_identity_service: lambda: identity, get_settings: lambda: settings}
    )

    @app.post("/write")
    def write(principal=Depends(auth.require_authenticated)):
        return {"actor_id": principal.user_id}

    credentials = {"username": "admin", "password": PASSWORD}
    with TestClient(app, client=("192.0.2.2", 1234)) as direct:
        for headers in (
            {"Origin": "http://testserver"},
            {},
            {"Origin": "https://testserver", "X-Forwarded-Proto": "https"},
        ):
            response = direct.post("/api/auth/login", json=credentials, headers=headers)
            assert (
                response.status_code == 403
                and response.json()["detail"]["code"] == "https_required"
            )
            assert "set-cookie" not in response.headers
        with identity.store._sessions() as db:
            assert db.scalar(select(func.count()).select_from(AuthSessionRow)) == 0

    with TestClient(app, client=("192.0.2.1", 1234)) as proxy:
        forwarded = {"Origin": "https://testserver", "X-Forwarded-Proto": "https"}
        login = proxy.post("/api/auth/login", json=credentials, headers=forwarded)
        assert login.status_code == 200 and login.cookies.get("v2_session")
        cookie = {"Cookie": f"v2_session={login.cookies['v2_session']}"}
        assert proxy.post("/write", json={}, headers=forwarded | cookie).status_code == 200
        assert (
            proxy.post("/write", json={}, headers=cookie).json()["detail"]["code"]
            == "https_required"
        )
        response = proxy.post("/api/auth/logout", headers=cookie)
        assert response.status_code == 403 and "set-cookie" not in response.headers
        assert proxy.post("/api/auth/logout", headers=forwarded | cookie).status_code == 200


def test_deployment_key_preserves_mcp_and_ops_without_interactive_administration(tmp_path):
    from app.api.auth import _legacy_admin_principal
    from app.core.config import Settings
    from app.domain.authorization.capabilities import DEPLOYMENT_API_KEY_CAPABILITIES

    identity, _ = service(tmp_path)
    key_actor = identity.authorization.resolve(_legacy_admin_principal(Settings(_env_file=None)))
    assert key_actor.capability_keys == DEPLOYMENT_API_KEY_CAPABILITIES
    assert {
        "knowledge.kb.read",
        "knowledge.kb.manage",
        "system.platform.manage",
    } <= key_actor.capability_keys
    assert "identity.user.reset_password" not in key_actor.capability_keys
    assert "authorization.grant.manage" not in key_actor.capability_keys
    interactive = identity.login("admin", PASSWORD).principal
    assert (
        "identity.user.reset_password"
        in identity.authorization.resolve(interactive).capability_keys
    )
