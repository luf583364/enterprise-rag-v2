"""Synthetic HTTP crash recovery; no shared API, real provider, or automatic resume."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import socket
import subprocess
import sys
import sysconfig
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

_SOURCE = Path(__file__).resolve()
_REPO = _SOURCE.parents[4]
_SESSION = "synthetic-http-crash-session"
_LEASE_SECONDS = 30


def _save(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value), encoding="utf-8")
    temporary.replace(path)


def _worker(directory: Path, phase: str) -> None:
    directory = directory.resolve(strict=True)
    database = directory / "synthetic.db"
    environment = directory / "empty.env"
    configuration = directory / "application.synthetic.yaml"
    assert directory != _REPO and not directory.is_relative_to(_REPO / "data")
    assert database.parent == environment.parent == configuration.parent == directory
    assert phase in {"blocked", "reopened"}
    assert database.exists() == (phase == "reopened")
    assert environment.read_text(encoding="utf-8") == ""
    assert configuration.read_text(encoding="utf-8") == "{}\n"
    ports: set[int] = set()
    network = {"allowed_loopback_connects": 0, "denied_connects": 0}
    original_bind, original_connect = socket.socket.bind, socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_getaddrinfo = socket.getaddrinfo

    def deny_network():
        network["denied_connects"] += 1
        _save(directory / "denied-network.json", {"pid": os.getpid(), **network})
        raise AssertionError("only this worker's loopback listeners may be connected")

    def local_address(address) -> bool:
        try:
            return (
                isinstance(address, tuple)
                and len(address) >= 2
                and ipaddress.ip_address(address[0]).is_loopback
            )
        except ValueError:
            return False

    def bind(current, address):
        if not local_address(address) or address[1] != 0:
            deny_network()
        result = original_bind(current, address)
        ports.add(current.getsockname()[1])
        return result

    def connect(current, address, *, extended=False):
        if not local_address(address) or address[1] not in ports:
            deny_network()
        network["allowed_loopback_connects"] += 1
        return (original_connect_ex if extended else original_connect)(current, address)

    socket.socket.bind = bind
    socket.socket.connect = connect
    socket.socket.connect_ex = lambda current, address: connect(current, address, extended=True)

    def getaddrinfo(host, *arguments, **keywords):
        if host not in {None, "127.0.0.1", "::1"}:
            deny_network()
        return original_getaddrinfo(host, *arguments, **keywords)

    socket.getaddrinfo = getaddrinfo

    def gethostbyname(host):
        if host != "127.0.0.1":
            deny_network()
        return host

    socket.gethostbyname = gethostbyname
    socket.gethostbyname_ex = lambda host: (gethostbyname(host), [], [host])

    def audit(event, arguments):
        if event == "socket.sendto":
            deny_network()
        if event == "sqlite3.connect":
            assert str(arguments[0]) == str(database), "SQLite must stay in the synthetic root"
        if event == "open" and isinstance(arguments[0], (str, bytes, os.PathLike)):
            path = Path(os.fsdecode(arguments[0])).resolve()
            assert path != _REPO / ".env", "real dotenv must not be read"
            assert not any(
                path.is_relative_to(root) for root in (_REPO / "data", _REPO / "apps/api/data")
            ), "real data roots must not be read"
            if arguments[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
                assert path.is_relative_to(directory), "worker writes must stay isolated"

    sys.addaudithook(audit)
    from app.core import app_config, config

    config.Settings.model_config["env_file"] = environment
    config.FeatureFlags.model_config["env_file"] = environment
    app_config._DOTENV = environment
    app_config._LOCAL_CONFIG = app_config._EXAMPLE_CONFIG = configuration
    os.environ["V2_CONFIG_FILE"] = str(configuration)
    for name in config.FeatureFlags.model_fields:
        os.environ[f"FF_V2_{name.upper()}"] = (
            "legacy" if name == "resource_authorization_runtime_mode" else "false"
        )
    for name in (
        "CHAT_API",
        "SERVER_SESSION_MEMORY",
        "SHARED_CONTEXT_TOOL",
        "CONVERSATION_MEMORY_ACTIONS",
    ):
        os.environ[f"FF_V2_{name}"] = "true"
    config.get_settings.cache_clear()
    app_config.get_app_config.cache_clear()

    import asyncio

    import uvicorn
    from fastapi import Header

    from app.api.auth import resolve_role
    from app.api.chat import resolve_chat_memory_principal
    from app.api.sessions import resolve_session_principal
    from app.application.bootstrap.container import get_container
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.infrastructure.persistence.sqlite_session_message_store import (
        SqliteSessionMessageStore,
    )
    from app.main import create_app
    from app.tests.test_server_memory_primary import _container, _principal

    engine = make_engine(f"sqlite:///{database.as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(
        make_session_factory(engine),
        turn_lease_seconds=_LEASE_SECONDS,
    )
    calls = 0

    class SyntheticGenerator:
        def generate(self, _prompt, _evidence):
            nonlocal calls
            calls += 1
            _save(
                directory / f"provider-{phase}.json",
                {
                    "pid": os.getpid(),
                    "calls": calls,
                    **network,
                    "active_started_at": store.turn_state(
                        session_id=_SESSION, actor_id="actor-a"
                    ).active_started_at,
                },
            )
            if phase == "blocked":
                assert Event().wait(90), "parent must crash the owned HTTP process"
            return "synthetic server answer"

    settings = config.Settings(
        _env_file=environment,
        app_env="test",
        database_url=f"sqlite:///{database.as_posix()}",
        server_session_memory_mode="primary",
        session_memory_turn_lease_seconds=_LEASE_SECONDS,
    )
    app = create_app(start_background_workers=False)
    app.dependency_overrides[get_container] = lambda: _container(store, SyntheticGenerator())
    app.dependency_overrides[config.get_settings] = lambda: settings

    def principal(x_synthetic_actor=Header(default="actor-a")):
        assert x_synthetic_actor in {"actor-a", "actor-b"}
        return _principal(x_synthetic_actor)

    app.dependency_overrides[resolve_chat_memory_principal] = principal
    app.dependency_overrides[resolve_session_principal] = principal
    app.dependency_overrides[resolve_role] = lambda: "analyst"
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, access_log=False, log_level="error")
    )

    async def serve():
        async def ready():
            while not server.started:
                await asyncio.sleep(0.01)
            port = server.servers[0].sockets[0].getsockname()[1]
            assert port in ports and port != 5100
            _save(
                directory / f"ready-{phase}.json",
                {
                    "pid": os.getpid(),
                    "port": port,
                    "lease_seconds": _LEASE_SECONDS,
                    "source_sha256": hashlib.sha256(_SOURCE.read_bytes()).hexdigest(),
                    **network,
                },
            )

        task = asyncio.create_task(ready())
        try:
            await server.serve()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            engine.dispose()

    asyncio.run(serve())


def _http(base, method, path, payload=None, *, actor="actor-a"):
    assert base.startswith("http://127.0.0.1:") and base != "http://127.0.0.1:5100"
    request = Request(
        base + path,
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json", "Origin": base, "X-Synthetic-Actor": actor},
    )
    try:
        response = build_opener(ProxyHandler({})).open(request, timeout=75)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def _wait_json(path, process, timeout=20):
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert process.poll() is None, "synthetic HTTP worker exited before synchronization"
        assert time.monotonic() < deadline, "synthetic HTTP synchronization timed out"
        Event().wait(0.05)
    return json.loads(path.read_text(encoding="utf-8"))


def test_real_http_process_crash_reads_expiry_without_resubmitting(tmp_path, record_property):
    directory = tmp_path.resolve(strict=True)
    assert not (directory / "synthetic.db").exists()
    (directory / "empty.env").write_text("", encoding="utf-8")
    (directory / "application.synthetic.yaml").write_text("{}\n", encoding="utf-8")
    environment = {
        name: os.environ[name]
        for name in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP")
        if name in os.environ
    }
    environment.update(
        APP_ENV="test",
        DATABASE_URL=f"sqlite:///{(directory / 'synthetic.db').as_posix()}",
        PERSISTENCE_BACKEND="sqlite",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        TEMP=str(directory),
        TMP=str(directory),
        MPLCONFIGDIR=str(directory / "matplotlib"),
    )
    bootstrap = (
        "import runpy,sys;sys.path[:0]=sys.argv[1:3];"
        "sys.argv=sys.argv[3:];runpy.run_path(sys.argv[0],run_name='__main__')"
    )
    processes = []
    streams = []

    def start(phase):
        stream = (directory / f"{phase}.log").open("w", encoding="utf-8")
        streams.append(stream)
        command = [
            sys._base_executable,
            "-S",
            "-c",
            bootstrap,
            sysconfig.get_path("purelib"),
            str(_REPO / "apps/api"),
            str(_SOURCE),
            "--worker",
            str(directory),
            phase,
        ]
        process = subprocess.Popen(
            command,
            cwd=directory,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        processes.append(process)
        ready = _wait_json(directory / f"ready-{phase}.json", process)
        assert ready["pid"] == process.pid, "Popen handle must own the actual HTTP worker"
        assert ready["source_sha256"] == hashlib.sha256(_SOURCE.read_bytes()).hexdigest()
        assert ready["denied_connects"] == 0 and ready["lease_seconds"] == _LEASE_SECONDS
        return process, f"http://127.0.0.1:{ready['port']}"

    original = {
        "session_id": _SESSION,
        "message": "first question",
        "stream": False,
        "history": [],
        "client_correlation_id": "synthetic-crashed",
        "expected_session_revision": 0,
    }
    try:
        first, base = start("blocked")
        assert _http(base, "GET", "/health")[0] == 200
        assert (
            _http(
                base,
                "POST",
                "/api/sessions",
                {"session_type": "qa", "session_id": _SESSION, "title": "synthetic"},
            )[0]
            == 201
        )
        with ThreadPoolExecutor(max_workers=1) as client:
            pending_request = client.submit(_http, base, "POST", "/api/chat", original)
            try:
                blocked = _wait_json(directory / "provider-blocked.json", first)
                assert blocked["calls"] == 1 and blocked["pid"] == first.pid
                assert blocked["denied_connects"] == 0
                assert (
                    _http(base, "GET", f"/api/sessions/{_SESSION}/messages")[1][0][
                        "delivery_status"
                    ]
                    == "pending"
                )
                first.kill()
                assert first.wait(timeout=10) != 0
                try:
                    pending_request.result(timeout=10)
                except (OSError, URLError):
                    pass
                else:
                    raise AssertionError("hard crash must interrupt the in-flight HTTP response")
            finally:
                if first.poll() is None:
                    first.kill()
                    first.wait(timeout=10)

        second, base = start("reopened")
        assert second.pid != first.pid
        messages_url = f"/api/sessions/{_SESSION}/messages"
        capability_url = f"/api/sessions/{_SESSION}/memory-capability"
        started = datetime.fromisoformat(blocked["active_started_at"])

        def age():
            return (datetime.now(UTC) - started).total_seconds()

        restart_age = age()
        assert 0 <= restart_age < _LEASE_SECONDS, "restart must finish before actual lease expiry"
        assert _http(base, "GET", messages_url)[1][0]["delivery_status"] == "pending"
        assert _http(base, "GET", capability_url)[1]["turn_state"] == "in_progress"
        replacement = {
            **original,
            "message": "second question",
            "client_correlation_id": "synthetic-replacement",
            "expected_session_revision": 1,
        }
        assert _http(base, "POST", "/api/chat", replacement) == (
            409,
            {"detail": {"code": "session_turn_in_progress"}},
        )
        assert _http(base, "GET", messages_url, actor="actor-b")[0] == 404
        assert _http(base, "POST", "/api/chat", replacement, actor="actor-b")[0] == 404
        remaining = max(0, _LEASE_SECONDS + 0.2 - age())
        before_wait = time.monotonic()
        Event().wait(remaining)
        waited = time.monotonic() - before_wait
        assert waited >= remaining - 0.02
        assert age() >= _LEASE_SECONDS
        expired_message = _http(base, "GET", messages_url)[1][0]
        assert expired_message["delivery_status"] == "failed"
        assert expired_message["error_code"] == "turn_lease_expired"
        assert _http(base, "GET", capability_url)[1]["turn_state"] == "ready"
        assert not (directory / "provider-reopened.json").exists()
        expired_age = age()
        assert _http(base, "POST", "/api/chat", replacement)[0] == 200
        status, messages = _http(base, "GET", messages_url)
        assert status == 200
        assert [
            (item["role"], item["delivery_status"], item["error_code"]) for item in messages
        ] == [
            ("user", "failed", "turn_lease_expired"),
            ("user", "complete", None),
            ("assistant", "complete", None),
        ]
        assert [item["ordinal"] for item in messages] == [1, 2, 3]
        capability = _http(base, "GET", capability_url)[1]
        assert capability["turn_state"] == "ready" and capability["session_revision"] == 3
        duplicate = {**replacement, "expected_session_revision": capability["session_revision"]}
        conflict = (409, {"detail": {"code": "session_turn_conflict"}})
        assert _http(base, "POST", "/api/chat", duplicate) == conflict
        assert _http(base, "POST", "/api/chat", {**duplicate, "message": "tampered"}) == conflict
        assert _http(base, "GET", messages_url)[1] == messages
        provider = _wait_json(directory / "provider-reopened.json", second)
        assert provider["calls"] == 1 and provider["denied_connects"] == 0
        assert not (directory / "denied-network.json").exists()
        record_property("scope", "synthetic HTTP crash; GET projects expiry without execution")
        record_property("configured_test_lease_seconds", _LEASE_SECONDS)
        record_property("restart_before_expiry_age_seconds", round(restart_age, 3))
        record_property("actual_wait_seconds", round(waited, 3))
        record_property("actual_expired_lease_age_seconds", round(expired_age, 3))
        record_property("get_after_expiry_still_pending", False)
        record_property("http_worker_pids", f"{first.pid},{second.pid}")
        record_property("real_cookie_authentication_verified", False)
        record_property("source_sha256", hashlib.sha256(_SOURCE.read_bytes()).hexdigest())
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
        for stream in streams:
            stream.close()


if __name__ == "__main__":
    assert len(sys.argv) == 4 and sys.argv[1] == "--worker"
    _worker(Path(sys.argv[2]), sys.argv[3])
