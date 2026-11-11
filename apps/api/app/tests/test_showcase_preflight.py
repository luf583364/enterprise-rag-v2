from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest


REPO_ROOT = Path(__file__).resolve().parents[4]


def _load_script(name: str) -> ModuleType:
    script = REPO_ROOT / "scripts" / "showcase" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


preflight = _load_script("preflight_showcase")
account = _load_script("prepare_showcase_account")
cleanup = _load_script("cleanup_showcase_account")


def _healthy_snapshot() -> dict:
    return {
        "api": {"status": 200},
        "web": {"status": 200},
        "identity": {
            "username": "showcase_admin",
            "role": "admin",
            "must_change_password": False,
        },
        "flags": {
            "ui": True,
            "chat_api": True,
            "observability": True,
            "authorized_resource_routing": True,
            "document_rag_primary_v1": True,
        },
        "active_indexes": [{"kb_id": "xlsx", "index_id": "xlsx-v2", "chunk_count": 91}],
        "counts": {
            "bad_cases": 18,
            "report_snapshots": 13,
        },
        "release": {"active_commit": "abc123", "head_commit": "abc123", "dirty": False},
        "tools": {"playwright": True, "browser": True, "ffmpeg": True, "ffprobe": True},
    }


@pytest.mark.parametrize(
    "environment",
    ({}, {"SHOWCASE_USERNAME": "showcase_admin"}, {"SHOWCASE_PASSWORD": "secret"}),
)
def test_credentials_fail_closed_when_environment_is_incomplete(environment: dict[str, str]):
    with pytest.raises(RuntimeError, match="SHOWCASE_USERNAME and SHOWCASE_PASSWORD"):
        preflight.credentials_from_environment(environment)


def test_credentials_load_without_being_serialized() -> None:
    username, password = preflight.credentials_from_environment(
        {"SHOWCASE_USERNAME": " showcase_admin ", "SHOWCASE_PASSWORD": "private-demo-pass"}
    )
    report = preflight.evaluate_snapshot(_healthy_snapshot(), stage="final")

    serialized = json.dumps(report.to_dict(), ensure_ascii=False)
    assert username == "showcase_admin"
    assert password == "private-demo-pass"
    assert "private-demo-pass" not in serialized
    assert report.ok is True


@pytest.mark.parametrize(
    ("mutation", "expected_code"),
    (
        ({"api": {"status": 503}}, "API_UNAVAILABLE"),
        ({"identity": {"username": "viewer", "role": "viewer"}}, "ADMIN_REQUIRED"),
        ({"active_indexes": []}, "ACTIVE_INDEX_REQUIRED"),
        ({"counts": {"bad_cases": 0}}, "SHOWCASE_DATA_INCOMPLETE"),
        ({"flags": {"observability": False}}, "REQUIRED_FLAG_DISABLED"),
        (
            {"release": {"active_commit": "old", "head_commit": "new", "dirty": False}},
            "RELEASE_PROVENANCE_MISMATCH",
        ),
        ({"tools": {"playwright": False}}, "PLAYWRIGHT_UNAVAILABLE"),
        ({"tools": {"ffmpeg": False}}, "FFMPEG_UNAVAILABLE"),
    ),
)
def test_final_preflight_fails_closed_for_blockers(mutation: dict, expected_code: str) -> None:
    snapshot = _healthy_snapshot()
    for key, value in mutation.items():
        if isinstance(value, dict) and isinstance(snapshot.get(key), dict):
            snapshot[key].update(value)
        else:
            snapshot[key] = value

    report = preflight.evaluate_snapshot(snapshot, stage="final")

    assert report.ok is False
    assert expected_code in {check.code for check in report.checks if check.status == "fail"}


def test_record_stage_marks_postproduction_tools_as_warning() -> None:
    snapshot = _healthy_snapshot()
    snapshot["tools"].update({"ffmpeg": False, "ffprobe": False})

    report = preflight.evaluate_snapshot(snapshot, stage="record")

    assert report.ok is True
    warnings = {check.code for check in report.checks if check.status == "warn"}
    assert {"FFMPEG_UNAVAILABLE", "FFPROBE_UNAVAILABLE"} <= warnings


def test_collect_snapshot_revokes_the_probe_session(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str | None]] = []

    def fake_http_json(_opener, url: str, *, payload=None, method=None, **_kwargs):
        calls.append((url, method))
        if url.endswith("/api/auth/login"):
            return 200, {
                "user": {
                    "username": "showcase_admin",
                    "role": "admin",
                    "must_change_password": False,
                }
            }
        if url.endswith("/readyz"):
            return 200, {"flags": _healthy_snapshot()["flags"]}
        return 200, {}

    monkeypatch.setattr(
        preflight,
        "credentials_from_environment",
        lambda: ("showcase_admin", "private-demo-pass"),
    )
    monkeypatch.setattr(preflight, "_http_json", fake_http_json)
    monkeypatch.setattr(preflight, "_http_status", lambda _url: 200)
    monkeypatch.setattr(
        preflight,
        "_database_snapshot",
        lambda: (_healthy_snapshot()["active_indexes"], _healthy_snapshot()["counts"]),
    )
    monkeypatch.setattr(preflight, "_active_release_commit", lambda: "abc123")
    monkeypatch.setattr(
        preflight,
        "_git_value",
        lambda *args: "abc123" if args == ("rev-parse", "HEAD") else "",
    )
    monkeypatch.setattr(preflight, "_tool_snapshot", lambda: _healthy_snapshot()["tools"])

    snapshot = preflight.collect_snapshot(api_url="http://api.test", web_url="http://web.test")

    assert snapshot["identity"]["role"] == "admin"
    assert ("http://api.test/api/auth/logout", "POST") in calls


def test_showcase_account_mutations_require_a_separate_operator() -> None:
    with pytest.raises(RuntimeError, match="SHOWCASE_OPERATOR_USERNAME"):
        account.operator_credentials_from_environment({})
    assert account.operator_credentials_from_environment(
        {
            "SHOWCASE_OPERATOR_USERNAME": " admin ",
            "SHOWCASE_OPERATOR_PASSWORD": "private-operator-pass",
        }
    ) == ("admin", "private-operator-pass")


def test_showcase_cleanup_rejects_ordinary_accounts() -> None:
    with pytest.raises(RuntimeError, match="must start with 'showcase_'"):
        cleanup.showcase_username_from_environment({"SHOWCASE_USERNAME": "admin"})

    assert (
        cleanup.showcase_username_from_environment({"SHOWCASE_USERNAME": " Showcase_Record_01 "})
        == "showcase_record_01"
    )


def test_showcase_account_is_stable_reusable_and_managed_through_identity_service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.application.access.identity_service import IdentityService, InvalidCredentials
    from app.core import config as app_config
    from app.domain.identity.models import UserStatus
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.infrastructure.persistence.identity_store import IdentityStore

    database_url = f"sqlite:///{(tmp_path / 'showcase-identity.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    app_config.get_settings.cache_clear()
    engine = make_engine(database_url)
    init_db(engine)
    store = IdentityStore(make_session_factory(engine))
    service = IdentityService(store, session_ttl_seconds=3600)
    service.bootstrap_admin(
        username="operator",
        display_name="Operator",
        password="Operator-password-2026",
    )
    engine.dispose()
    monkeypatch.setenv("SHOWCASE_USERNAME", "showcase_record")
    monkeypatch.setenv("SHOWCASE_PASSWORD", "Target-password-2026-a")
    monkeypatch.setenv("SHOWCASE_OPERATOR_USERNAME", "operator")
    monkeypatch.setenv("SHOWCASE_OPERATOR_PASSWORD", "Operator-password-2026")

    first = account.prepare_account()
    stopped = cleanup.deactivate_account()
    monkeypatch.setenv("SHOWCASE_PASSWORD", "Target-password-2026-b")
    second = account.prepare_account()

    verify_engine = make_engine(database_url)
    verify_store = IdentityStore(make_session_factory(verify_engine))
    verify_service = IdentityService(verify_store, session_ttl_seconds=3600)
    target = verify_store.get_user_by_username("showcase_record")
    assert first["action"] == "create"
    assert stopped["action"] == "deactivate"
    assert second["action"] == "reuse"
    assert target is not None and target.status is UserStatus.ACTIVE
    with pytest.raises(InvalidCredentials):
        verify_service.login("showcase_record", "Target-password-2026-a")
    assert (
        verify_service.login("showcase_record", "Target-password-2026-b").principal.user_id
        == target.user_id
    )
    verify_engine.dispose()
