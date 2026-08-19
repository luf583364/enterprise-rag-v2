"""Security boundaries for the authenticated knowledge-base Release CLI."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import ProxyHandler

import pytest

from app.cli import knowledge_base_release as release_cli


@pytest.mark.parametrize(
    "base_url",
    (
        "http://operations.example.test:5100",
        "https://operations.example.test:5100",
        "ftp://127.0.0.1:5100",
        "http://operator:secret@127.0.0.1:5100",
        "http://127.0.0.1:5100/admin",
        "http://127.0.0.1:5100?next=https://attacker.test",
        "http://127.0.0.1:5100#fragment",
    ),
)
def test_base_url_rejects_untrusted_or_ambiguous_origins(base_url: str) -> None:
    with pytest.raises(ValueError):
        release_cli._validated_base_origin(base_url=base_url)


def test_base_url_accepts_only_loopback_origins() -> None:
    assert (
        release_cli._validated_base_origin(
            base_url="http://127.0.0.1:5100",
        )
        == "http://127.0.0.1:5100"
    )
    assert (
        release_cli._validated_base_origin(
            base_url="http://[::1]:5100",
        )
        == "http://[::1]:5100"
    )
    with pytest.raises(ValueError):
        release_cli._validated_base_origin(
            base_url="https://operations.example.test:5443",
        )


@pytest.mark.parametrize(
    "base_url",
    (
        "http://attacker.test",
        "http://attacker.test@127.0.0.1:5100",
        "https://attacker.test",
    ),
)
def test_invalid_initial_origin_is_rejected_before_api_key_can_be_sent(
    monkeypatch: pytest.MonkeyPatch,
    base_url: str,
) -> None:
    opened: list[object] = []

    def forbidden_opener(*_handlers: object) -> object:
        opened.append(object())
        raise AssertionError("network opener must not be built")

    monkeypatch.setattr(release_cli, "build_opener", forbidden_opener)

    with pytest.raises(ValueError):
        release_cli._request(
            base_url=base_url,
            api_key="must-never-leak",
            command=release_cli._Command("GET", "/status"),
        )

    assert opened == []


def test_removed_allowed_origin_option_cannot_authorize_remote_api_key_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[object] = []

    def forbidden_request(**_values: object) -> object:
        opened.append(object())
        raise AssertionError("network request must not be attempted")

    monkeypatch.setattr(release_cli, "_request", forbidden_request)

    with pytest.raises(SystemExit) as raised:
        release_cli.main(
            [
                "--base-url",
                "https://attacker.test",
                "--allowed-origin",
                "https://attacker.test",
                "history",
                "--kb-id",
                "kb-a",
            ]
        )

    assert raised.value.code == 2
    assert opened == []


def test_request_disables_environment_proxies_and_sends_key_only_to_validated_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_handlers: list[object] = []
    captured_requests: list[object] = []

    class _Response:
        def __enter__(self) -> _Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self, _limit: int) -> bytes:
            return json.dumps({"status": "ok"}).encode()

    class _Opener:
        def open(self, request: object, *, timeout: int) -> _Response:
            assert timeout == 15
            captured_requests.append(request)
            return _Response()

    def fake_build_opener(*handlers: object) -> _Opener:
        captured_handlers.extend(handlers)
        return _Opener()

    monkeypatch.setenv("HTTP_PROXY", "http://attacker.test:8080")
    monkeypatch.setenv("HTTPS_PROXY", "http://attacker.test:8080")
    monkeypatch.setattr(release_cli, "build_opener", fake_build_opener)

    result = release_cli._request(
        base_url="http://127.0.0.1:5443",
        api_key="deployment-secret",
        command=release_cli._Command("GET", "/status"),
    )

    assert result == {"status": "ok"}
    proxy_handlers = [handler for handler in captured_handlers if isinstance(handler, ProxyHandler)]
    assert len(proxy_handlers) == 1
    assert proxy_handlers[0].proxies == {}
    assert len(captured_requests) == 1
    request = captured_requests[0]
    assert request.full_url == "http://127.0.0.1:5443/status"
    assert request.get_header("X-api-key") == "deployment-secret"


def test_redirect_is_rejected_without_sending_api_key_to_redirect_target() -> None:
    stolen_keys: list[str | None] = []

    class _TargetHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
            stolen_keys.append(self.headers.get("X-API-Key"))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_args: object) -> None:
            return None

    target = ThreadingHTTPServer(("127.0.0.1", 0), _TargetHandler)
    target_thread = threading.Thread(target=target.serve_forever, daemon=True)
    target_thread.start()

    class _RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target.server_port}/steal")
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            return None

    source = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    source_thread = threading.Thread(target=source.serve_forever, daemon=True)
    source_thread.start()
    try:
        with pytest.raises(HTTPError) as raised:
            release_cli._request(
                base_url=f"http://127.0.0.1:{source.server_port}",
                api_key="must-not-reach-target",
                command=release_cli._Command("GET", "/redirect"),
            )
        assert raised.value.code == 302
        assert stolen_keys == []
    finally:
        source.shutdown()
        source.server_close()
        target.shutdown()
        target.server_close()
        source_thread.join(timeout=2)
        target_thread.join(timeout=2)


def test_cli_passes_only_loopback_base_url_to_request(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        release_cli,
        "get_settings",
        lambda: SimpleNamespace(api_key="configured-deployment-key"),
    )
    monkeypatch.setattr(
        release_cli,
        "_request",
        lambda **values: calls.append(values) or {"status": "ok"},
    )

    assert (
        release_cli.main(
            [
                "--base-url",
                "http://localhost:5443",
                "history",
                "--kb-id",
                "kb-a",
            ]
        )
        == 0
    )
    assert calls[0]["base_url"] == "http://localhost:5443"
    assert "allowed_origins" not in calls[0]
    assert "ok" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("argv", "path", "payload"),
    (
        (
            [
                "profile-draft",
                "--kb-id",
                "kb-a",
                "--name",
                "Operations",
                "--description",
                "Approved routing profile",
                "--routing-term",
                "shipping",
                "--business-domain",
                "logistics",
                "--entity-type",
                "waybill",
                "--expected-row-version",
                "0",
                "--expect-no-active-release",
            ],
            f"{release_cli._PREFIX}/kb/kb-a/profile-drafts",
            {
                "name": "Operations",
                "description": "Approved routing profile",
                "routing_terms": ["shipping"],
                "business_domains": ["logistics"],
                "entity_types": ["waybill"],
                "expected_active_release_id": None,
                "expected_row_version": 0,
            },
        ),
        (
            [
                "publish-profile",
                "--kb-id",
                "kb-a",
                "--profile-draft-id",
                "draft-1",
                "--expected-profile-draft-hash",
                "a" * 64,
                "--human-confirmed",
                "--expected-row-version",
                "0",
                "--expect-no-active-release",
            ],
            f"{release_cli._PREFIX}/kb/kb-a/profile-versions/publish",
            {
                "profile_draft_id": "draft-1",
                "expected_profile_draft_hash": "a" * 64,
                "human_confirmed": True,
                "expected_active_release_id": None,
                "expected_row_version": 0,
            },
        ),
        (
            [
                "build-candidate-indexes",
                "--kb-id",
                "kb-a",
                "--content-version-id",
                "content-1",
                "--expected-content-manifest-hash",
                "b" * 64,
                "--expected-row-version",
                "0",
                "--expect-no-active-release",
            ],
            f"{release_cli._PREFIX}/kb/kb-a/candidate-indexes/build",
            {
                "content_version_id": "content-1",
                "expected_content_manifest_hash": "b" * 64,
                "expected_active_release_id": None,
                "expected_row_version": 0,
            },
        ),
        (
            [
                "build-profile-index",
                "--member",
                "kb-b",
                "profile-2",
                "--member",
                "kb-a",
                "profile-1",
            ],
            f"{release_cli._PREFIX}/profile-indexes/build",
            {
                "members": [
                    {"kb_id": "kb-a", "profile_version_id": "profile-1"},
                    {"kb_id": "kb-b", "profile_version_id": "profile-2"},
                ]
            },
        ),
        (
            [
                "build-release",
                "--kb-id",
                "kb-a",
                "--content-version-id",
                "content-1",
                "--document-index-version-id",
                "document-index-1",
                "--table-fact-index-version-id",
                "table-index-1",
                "--profile-version-id",
                "profile-1",
                "--profile-index-version-id",
                "profile-index-1",
                "--expected-active-release-id",
                "release-0",
                "--expected-row-version",
                "7",
            ],
            f"{release_cli._PREFIX}/kb/kb-a/releases/build",
            {
                "content_version_id": "content-1",
                "document_index_version_id": "document-index-1",
                "table_fact_index_version_id": "table-index-1",
                "profile_version_id": "profile-1",
                "profile_index_version_id": "profile-index-1",
                "expected_active_release_id": "release-0",
                "expected_row_version": 7,
            },
        ),
    ),
)
def test_cli_maps_governed_workflow_commands_to_logical_only_requests(
    argv: list[str],
    path: str,
    payload: dict[str, object],
) -> None:
    command = release_cli._command(release_cli._build_parser().parse_args(argv))

    assert command.method == "POST"
    assert command.path == path
    assert command.payload == payload
    assert command.requires_session is True
    serialized = json.dumps(command.payload, sort_keys=True)
    for forbidden in ("actor", "backend_ref", "collection", "database_url", "sql"):
        assert forbidden not in serialized


@pytest.mark.parametrize(
    "forbidden",
    ("--all", "--actor-id", "--backend-ref", "--collection"),
)
def test_cli_rejects_caller_controlled_scope_actor_and_physical_backend_fields(
    forbidden: str,
) -> None:
    with pytest.raises(SystemExit):
        release_cli._build_parser().parse_args(
            [
                "build-candidate-indexes",
                "--kb-id",
                "kb-a",
                "--content-version-id",
                "content-1",
                "--expected-content-manifest-hash",
                "a" * 64,
                "--expected-row-version",
                "0",
                "--expect-no-active-release",
                forbidden,
                "attacker-value",
            ]
        )


@pytest.mark.parametrize("command_name", ("activate", "rollback", "profile-draft"))
def test_sensitive_cli_command_requires_session_env_before_network(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command_name: str,
) -> None:
    calls: list[object] = []
    monkeypatch.setattr(
        release_cli,
        "get_settings",
        lambda: SimpleNamespace(
            api_key="configured-deployment-key",
            auth_cookie_name="v2_session",
        ),
    )
    monkeypatch.setattr(
        release_cli,
        "_request",
        lambda **values: calls.append(values) or {"status": "unexpected"},
    )
    argv = [command_name, "--kb-id", "kb-a"]
    if command_name in {"activate", "rollback"}:
        argv.extend(
            [
                "--release-id",
                "release-1",
                "--expected-row-version",
                "0",
                "--reason",
                "approved",
            ]
        )
    else:
        argv.extend(
            [
                "--name",
                "Profile",
                "--description",
                "Description",
                "--expected-row-version",
                "0",
                "--expect-no-active-release",
            ]
        )

    assert release_cli.main(argv) == 2
    assert calls == []
    assert "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE" in capsys.readouterr().err


def test_sensitive_cli_reads_exact_session_from_named_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[dict[str, object]] = []
    token = "server-session-token"
    monkeypatch.setenv("KB_RELEASE_SESSION", token)
    monkeypatch.setattr(
        release_cli,
        "get_settings",
        lambda: SimpleNamespace(api_key="change_me", auth_cookie_name="v2_session"),
    )
    monkeypatch.setattr(
        release_cli,
        "_request",
        lambda **values: calls.append(values) or {"status": "ok"},
    )

    assert (
        release_cli.main(
            [
                "--session-token-env",
                "KB_RELEASE_SESSION",
                "build-candidate-indexes",
                "--kb-id",
                "kb-a",
                "--content-version-id",
                "content-1",
                "--expected-content-manifest-hash",
                "a" * 64,
                "--expected-row-version",
                "0",
                "--expect-no-active-release",
            ]
        )
        == 0
    )
    assert calls[0]["api_key"] is None
    assert calls[0]["session_cookie"] == ("v2_session", token)
    output = capsys.readouterr()
    assert token not in output.out
    assert token not in output.err


def test_cli_does_not_abbreviate_session_environment_option_into_a_token_option() -> None:
    with pytest.raises(SystemExit):
        release_cli._build_parser().parse_args(
            [
                "--session-token",
                "raw-session-token",
                "build-candidate-indexes",
                "--kb-id",
                "kb-a",
                "--content-version-id",
                "content-1",
                "--expected-content-manifest-hash",
                "a" * 64,
                "--expected-row-version",
                "0",
                "--expect-no-active-release",
            ]
        )


def test_missing_named_session_fails_before_request(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[object] = []
    monkeypatch.delenv("MISSING_KB_RELEASE_SESSION", raising=False)
    monkeypatch.setattr(
        release_cli,
        "get_settings",
        lambda: SimpleNamespace(api_key="change_me", auth_cookie_name="v2_session"),
    )
    monkeypatch.setattr(
        release_cli,
        "_request",
        lambda **values: calls.append(values) or {"status": "unexpected"},
    )

    assert (
        release_cli.main(
            [
                "--session-token-env",
                "MISSING_KB_RELEASE_SESSION",
                "profile-draft",
                "--kb-id",
                "kb-a",
                "--name",
                "Profile",
                "--description",
                "Description",
                "--expected-row-version",
                "0",
                "--expect-no-active-release",
            ]
        )
        == 2
    )
    assert calls == []
    assert "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE" in capsys.readouterr().err


def test_sensitive_request_rejects_legacy_api_key_before_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[object] = []
    monkeypatch.setattr(
        release_cli,
        "build_opener",
        lambda *_handlers: opened.append(object()),
    )
    command = release_cli._Command(
        "POST",
        f"{release_cli._PREFIX}/kb/kb-a/releases/build",
        {},
        requires_session=True,
    )

    with pytest.raises(ValueError):
        release_cli._request(
            base_url="http://127.0.0.1:5100",
            api_key="must-not-authorize-build",
            command=command,
        )

    assert opened == []


def test_session_request_uses_cookie_without_api_key_and_keeps_transport_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_handlers: list[object] = []
    captured_requests: list[object] = []

    class _Response:
        def __enter__(self) -> _Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self, _limit: int) -> bytes:
            return b'{"status":"ok"}'

    class _Opener:
        def open(self, request: object, *, timeout: int) -> _Response:
            assert timeout == 15
            captured_requests.append(request)
            return _Response()

    def fake_build_opener(*handlers: object) -> _Opener:
        captured_handlers.extend(handlers)
        return _Opener()

    monkeypatch.setattr(release_cli, "build_opener", fake_build_opener)
    result = release_cli._request(
        base_url="http://localhost:5100",
        api_key=None,
        session_cookie=("v2_session", "server-session-token"),
        command=release_cli._Command(
            "POST",
            f"{release_cli._PREFIX}/kb/kb-a/profile-drafts",
            {},
            requires_session=True,
        ),
    )

    assert result == {"status": "ok"}
    assert any(isinstance(handler, ProxyHandler) for handler in captured_handlers)
    request = captured_requests[0]
    assert request.get_header("Cookie") == "v2_session=server-session-token"
    assert request.get_header("X-api-key") is None
