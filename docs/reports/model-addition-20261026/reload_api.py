"""Owner-approved, identity-pinned normal restart; never force-kill or alter configuration."""
import ctypes
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

import psutil

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).parent
OLD_LOG = ROOT / "logs/desktop-runtime/20261026T062746Z-26288/api.stderr.log"
manifest = json.loads((OUT / "patch-manifest.json").read_text())
assert not (OUT / "restart-attempt.json").exists(), "one normal-stop attempt only"
old = psutil.Process(manifest["api_pid"])
assert old.create_time() == manifest["api_started"]
assert old.cwd() == str(ROOT / "apps/api")
assert old.cmdline()[1:] == ["-m", "app.main", "--no-reload"]
stub = old.parent()
assert stub.pid == 21652 and stub.create_time() == 1792996071.0598898
shell = stub.parent()
assert shell.pid == 15028 and shell.create_time() == 1792996070.4688718
assert stub.exe() == str(ROOT / "apps/api/.venv/Scripts/python.exe")
assert {c.pid for c in psutil.net_connections("tcp") if c.status == "LISTEN" and c.laddr.port == 5100} == {old.pid}
for name, hashes in manifest["files"].items():
    assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == hashes["current_sha256"]
environment = old.environ()  # Secrets stay in memory; preserve the existing runtime environment.
with sqlite3.connect((ROOT / "data/app.db").as_uri() + "?mode=ro", uri=True) as db:
    assert db.execute("select count(*) from chat_sessions where active_correlation_id is not null and active_correlation_id<>''").fetchone()[0] == 0
    assert {r[0] for r in db.execute("select json_extract(payload,'$.status') from managed_skill_runs")} <= {"succeeded", "failed", "cancelled", "timed_out"}
    for table, terminal in {
        "ingestion_jobs": {"ready", "failed", "pending_activation", "needs_ocr"},
        "knowledge_base_change_jobs": {"succeeded", "failed", "cancelled"},
        "chat_attachment_jobs": {"ready", "failed", "cancelled", "expired"},
        "report_jobs": {"ready", "failed", "cancelled"},
    }.items():
        assert {r[0] for r in db.execute(f"select distinct status from {table}")} <= terminal, table
    assert db.execute("select count(*) from report_schedule_revisions where is_current=1").fetchone()[0] == 0
    publication = db.execute("select activation_revision,json_extract(state_payload,'$.active_release_id'),draft_revision from model_access_workspaces").fetchall()
    database_revision = db.execute("select version_num from alembic_version").fetchall()
assert not subprocess.check_output(["docker", "ps", "-q", "--filter", "label=enterprise-rag.office.run"], text=True).strip()
assert not [c for c in old.net_connections("tcp") if c.laddr.port == 5100 and c.status == "ESTABLISHED"]
record = {"at": datetime.now(UTC).isoformat(), "old_pid": old.pid, "publication": publication,
          "database_revision": database_revision, "active_tasks": 0, "source_hashes": manifest["files"],
          "environment_serialized": False, "web_untouched": True}
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.FreeConsole()
if not kernel.AttachConsole(old.pid):
    raise ctypes.WinError(ctypes.get_last_error())
callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)
callback = callback_type(lambda _: True)
assert kernel.SetConsoleCtrlHandler(callback, True)
try:
    ids = (ctypes.c_uint * 16)()
    count = kernel.GetConsoleProcessList(ids, 16)
    assert 0 < count <= 16 and set(ids[:count]) == {old.pid, stub.pid, shell.pid, os.getpid()}
    assert old.create_time() == manifest["api_started"]
    record["signal"] = "CTRL_BREAK_EVENT"
    (OUT / "restart-attempt.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    if not kernel.GenerateConsoleCtrlEvent(1, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    deadline = time.monotonic() + 50
    while (psutil.pid_exists(old.pid) or psutil.pid_exists(stub.pid)) and time.monotonic() < deadline:
        time.sleep(.2)
finally:
    kernel.FreeConsole()
assert not psutil.pid_exists(old.pid) and not psutil.pid_exists(stub.pid), "no forced stop or second signal"
tail = OLD_LOG.read_text(encoding="utf-8", errors="replace")
tail = tail[tail.rfind("Shutting down"):]
assert "Application shutdown complete" in tail and f"Finished server process [{old.pid}]" in tail
assert "office shutdown unavailable" not in tail and "office derivative cleanup unavailable" not in tail
record["normal_shutdown"] = tail[-1500:]
prefix = OUT / "fresh-pycache"
assert not prefix.exists()
command = [stub.exe() if stub.is_running() else str(ROOT / "apps/api/.venv/Scripts/python.exe"),
           "-B", "-X", "pycache_prefix=" + str(prefix), "-m", "app.main", "--no-reload"]
startup = subprocess.STARTUPINFO()
startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startup.wShowWindow = 0
with (OUT / "api.stdout.log").open("xb") as stdout, (OUT / "api.stderr.log").open("xb") as stderr:
    child = subprocess.Popen(command, cwd=ROOT / "apps/api", env=environment,
                             stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                             creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup)
record.update(launcher_pid=child.pid, launcher_created=psutil.Process(child.pid).create_time(),
              command=command, status="launched_readiness_pending")
(OUT / "restart.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
print(json.dumps({"status": record["status"], "launcher_pid": child.pid}))
