"""Exercise the installed Windows Uvicorn stop path on an isolated synthetic server.

No shared PID, application database, business route, or public maintenance API is used.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time


def append(state: Path, event: str, **fields) -> None:
    with (state / "events.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps({"event": event, "monotonic": time.monotonic(), **fields}) + "\n")


def events(state: Path) -> list[dict]:
    path = state / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def wait_for(predicate, timeout: float = 15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(.05)
    raise TimeoutError("isolated stop probe condition not reached")


def signal_owned(state: Path) -> dict:
    marker = json.loads((state / "owned-server.json").read_text(encoding="utf-8"))
    if marker.get("synthetic_only") is not True or not 5401 <= marker["port"] <= 5499:
        raise ValueError("refuse to signal anything except this synthetic probe")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.FreeConsole()
    if not kernel.AttachConsole(marker["pid"]):
        raise ctypes.WinError(ctypes.get_last_error())
    handler_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)
    handler = handler_type(lambda _code: True)
    kernel.SetConsoleCtrlHandler(handler, True)
    identifiers = (ctypes.c_uint * 16)()
    count = kernel.GetConsoleProcessList(identifiers, 16)
    # The child was given its own hidden console; never signal an inherited/shared one.
    actual = set(identifiers[:count])
    allowed = {marker["pid"], marker.get("stub_pid"), os.getpid()}
    launcher = state / "launcher.json"
    if launcher.exists():
        allowed.add(json.loads(launcher.read_text())["pid"])
    if not actual or count > 16 or not actual <= allowed:
        kernel.FreeConsole()
        raise RuntimeError(f"unexpected console processes: {sorted(actual)}")
    result = kernel.GenerateConsoleCtrlEvent(1, 0)  # CTRL_BREAK only in the owned console.
    error = ctypes.get_last_error()
    time.sleep(.1)
    kernel.FreeConsole()
    if not result:
        raise ctypes.WinError(error)
    return {"signal": "CTRL_BREAK_EVENT", "console_processes": sorted(actual), "shared_signal": False}


def serve(state: Path, port: int):
    import uvicorn

    (state / "owned-server.json").write_text(json.dumps({"synthetic_only": True,
        "pid": os.getpid(), "stub_pid": os.getppid(), "port": port}), encoding="utf-8")
    background: set[asyncio.Task] = set()

    async def delayed_work():
        append(state, "detached_work_start")
        await asyncio.sleep(2.6)
        append(state, "detached_work_finish")

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            await receive()
            append(state, "startup")
            await send({"type": "lifespan.startup.complete"})
            await receive()
            append(state, "lifespan_shutdown_begin", detached_work=len(background))
            if background:
                await asyncio.gather(*background)
            append(state, "lifespan_shutdown_complete")
            await send({"type": "lifespan.shutdown.complete"})
            return
        path = scope["path"]
        append(state, "request_start", path=path)
        try:
            await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"text/event-stream" if path in {"/finite", "/watch"} else b"text/plain")]})
            append(state, "response_headers", path=path)
            if path == "/accepted":
                task = asyncio.create_task(delayed_work())
                background.add(task)
                task.add_done_callback(background.discard)
            if path in {"/finite", "/watch"}:
                await send({"type": "http.response.body", "body": b"data: start\n\n", "more_body": True})
                if path == "/finite":
                    await asyncio.sleep(1.8)
                    await send({"type": "http.response.body", "body": b"data: done\n\n", "more_body": True})
                else:
                    while (await receive())["type"] != "http.disconnect":
                        pass
            elif path == "/slow":
                await asyncio.sleep(.8)
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            append(state, "last_body", path=path)
        finally:
            append(state, "request_finalizer", path=path)

    append(state, "server_version", uvicorn=uvicorn.__version__, python=sys.version.split()[0])
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info", lifespan="on")


def probe(state: Path, port: int, *, shell_wrapper: bool = False) -> dict:
    if sys.platform != "win32" or not 5401 <= port <= 5499:
        raise ValueError("Windows isolated ports 5401..5499 only")
    if state.exists():
        raise ValueError("use a fresh evidence directory")
    state.mkdir(parents=True)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    log = (state / "server.log").open("wb")
    command = [sys.executable, "-B", __file__, "serve", "--state", str(state), "--port", str(port)]
    if shell_wrapper:
        quote = lambda value: "'" + str(value).replace("'", "''") + "'"
        invocation = "& " + " ".join(quote(value) for value in command)
        invocation += "; $probeCode=$LASTEXITCODE; [IO.File]::WriteAllText(" + quote(state / "api-exit.txt") + ", [string]$probeCode); exit $probeCode"
        command = ["powershell.exe", "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", invocation]
    child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup)
    (state / "launcher.json").write_text(json.dumps({"pid": child.pid, "shell_wrapper": shell_wrapper}), encoding="utf-8")
    clients = []
    try:
        wait_for(lambda: any(x["event"] == "startup" for x in events(state)))
        for path in ("/accepted", "/slow", "/finite", "/watch"):
            client = socket.create_connection(("127.0.0.1", port), timeout=3)
            client.sendall(f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
            clients.append((path, client))
        wait_for(lambda: sum(x["event"] == "response_headers" for x in events(state)) == 4)
        time.sleep(.1)
        control = subprocess.run([sys.executable, "-B", __file__, "signal-owned", "--state", str(state)],
            capture_output=True, check=True, text=True)
        signal_result = json.loads(control.stdout)
        wait_for(lambda: "Shutting down" in (state / "server.log").read_text(errors="replace"))
        listener_closed = False
        try:
            check = socket.create_connection(("127.0.0.1", port), timeout=.5)
            check.close()
        except OSError:
            listener_closed = True
        assert listener_closed
        assert child.poll() is None
        assert not any(x["event"] == "lifespan_shutdown_begin" for x in events(state))
        bodies = {}
        for path, client in clients:
            if path == "/watch":
                continue
            data = bytearray()
            while chunk := client.recv(65536):
                data.extend(chunk)
            bodies[path] = data.decode()
            client.close()
        assert "data: done" in bodies["/finite"]
        assert child.poll() is None  # The long subscription still blocks stop.
        watch = next(client for path, client in clients if path == "/watch")
        watch.close()  # Client unsubscribe; no server cancellation or second signal.
        code = child.wait(timeout=10)
        observed = events(state)
        shutdown = next(x for x in observed if x["event"] == "lifespan_shutdown_begin")
        for path in ("/slow", "/finite", "/watch"):
            assert any(x["event"] == "request_finalizer" and x["path"] == path
                and x["monotonic"] < shutdown["monotonic"] for x in observed)
        detached = next(x for x in observed if x["event"] == "detached_work_finish")
        # This deliberately exposes the app-owned detached-task gap in server counters.
        assert detached["monotonic"] > shutdown["monotonic"]
        assert any(x["event"] == "lifespan_shutdown_complete" for x in observed)
        return {"status": "passed", "synthetic_only": True, "shared_operations": 0,
            "signal": signal_result, "new_connections_refused": True,
            "finite_sse_done_preserved": True, "long_subscription_requires_client_close": True,
            "headers_are_not_completion": True, "detached_work_outlives_http": True,
            "detached_wait_is_probe_only_not_production_office_shutdown": True,
            "normal_shutdown_logged": "Application shutdown complete" in (state / "server.log").read_text(errors="replace"),
            "exit_code": code, "api_exit_code": int((state / "api-exit.txt").read_text()) if shell_wrapper else code,
            "powershell_noexit_wrapper": shell_wrapper,
            "models": 0, "business_tasks": 0, "http_requests": 4}
    finally:
        for _, client in clients:
            client.close()
        log.close()
        # Never terminate an unobserved process or convert failure into a fake success.
        if child.poll() is None:
            print(json.dumps({"owned_probe_pending": child.pid, "state": str(state)}), file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("serve", "probe", "signal-owned"))
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=5441)
    parser.add_argument("--shell-wrapper", action="store_true")
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    state = arguments.state.resolve()
    if not state.is_relative_to(root / "docs/reports/skills-v1-synthetic/r3-20261025/release"):
        raise ValueError("probe output must stay in its independent evidence directory")
    if arguments.command == "serve":
        serve(state, arguments.port)
    elif arguments.command == "signal-owned":
        result = signal_owned(state)
        print(json.dumps(result))
    else:
        result = probe(state, arguments.port, shell_wrapper=arguments.shell_wrapper)
        (state / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result))
