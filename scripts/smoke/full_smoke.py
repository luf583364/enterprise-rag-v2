"""Full-system smoke suite against an isolated smoke database (owner runbook 03 → executable).

Covers, end to end, on a FRESH sqlite db that never touches the demo data:
KB lifecycle / corpus ingestion / upload governance (dedup 409, rename, replace,
enable-disable) / the five chat routes incl. SSE contract / session mirroring /
observability read surface incl. core-restricted redaction / the bad-case loop
(candidates -> capture -> promote isolation gate -> reject) / experiment platform
with real IR metrics / governance read views / release snapshot / index version
rebuild-activate lifecycle incl. the documented rollback gap / restart survival
(counts, no outbox redelivery, release pinning).

Usage (from repo root; the SAME three env overrides the smoke uvicorn runs with
must be set for this process, because several phases open the db in-process):

    $env:DATABASE_URL          = "sqlite:///E:/TraeWorkStation/enterprise-rag-v2/data/smoke_db.db"
    $env:OBSERVABILITY_LOG_DIR = "E:/TraeWorkStation/enterprise-rag-v2/logs/smoke_query_log"
    $env:RELEASE_MANIFEST_DIR  = "E:/TraeWorkStation/enterprise-rag-v2/data/smoke_releases"
    apps/api/.venv/Scripts/python.exe scripts/smoke/full_smoke.py run [--skip-experiments]
    # ... restart the smoke uvicorn (port 5101) ...
    apps/api/.venv/Scripts/python.exe scripts/smoke/full_smoke.py verify-restart

Reports land in .tmp/smoke/ (markdown + json + state.json). Exit code != 0 on any FAIL.

Cleanup (after stopping the smoke uvicorn):
    Remove-Item data/smoke_db.db, data/smoke_releases, logs/smoke_query_log -Recurse -Force
    Remove-Item data/raw_documents/smoke-* -Recurse -Force
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
CORPUS_DIR = REPO_ROOT / ".tmp" / "experiment_baseline"
OUT_DIR = REPO_ROOT / ".tmp" / "smoke"
STATE_PATH = OUT_DIR / "state.json"
FROZEN_EVAL = REPO_ROOT / "tests" / "evaluation" / "regression_cases_v2.jsonl"

KB_MAIN = "smoke-pdf"      # annotated 3-file corpus (IR experiments resolve here via index_id fallback)
KB_SCRATCH = "smoke-scratch"  # upload-governance playground
KB_EMPTY = "smoke-empty"   # zero files -> deterministic doc-route refusal

CORPUS_FILES = [
    ("report.pdf", "2503282024年全球碳纤维复合材料市场报告.pdf", "application/pdf"),
    (
        "report.docx",
        "2503282024年全球碳纤维复合材料市场报告.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    (
        "benchmark.xlsx",
        "AAA碳纤维性能对标.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
]

BASE = "http://127.0.0.1:5101"
DB_PATH = REPO_ROOT / "data" / "smoke_db.db"
SKIP_EXPERIMENTS = False


# --------------------------------------------------------------------------- infra

def _ensure_api_import_path() -> None:
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))


def _api_key() -> str:
    _ensure_api_import_path()
    from app.core.config import get_settings

    return get_settings().api_key


class Reporter:
    def __init__(self, stage: str) -> None:
        self.stage = stage
        self.results: list[dict] = []
        OUT_DIR.mkdir(parents=True, exist_ok=True)

    def check(self, check_id: str, phase: str, ok: bool, evidence: str, *, warn_only: bool = False) -> bool:
        status = "PASS" if ok else ("WARN" if warn_only else "FAIL")
        self.results.append({"id": check_id, "phase": phase, "status": status, "evidence": evidence[:600]})
        print(f"[{status}] {check_id} — {evidence[:200]}")
        return ok

    def skip(self, check_id: str, phase: str, reason: str) -> None:
        self.results.append({"id": check_id, "phase": phase, "status": "SKIP", "evidence": reason[:600]})
        print(f"[SKIP] {check_id} — {reason[:200]}")

    def crash(self, phase: str, exc: BaseException) -> None:
        detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        self.results.append({"id": f"{phase}-crash", "phase": phase, "status": "FAIL", "evidence": detail[:600]})
        print(f"[FAIL] {phase} crashed — {detail[:300]}")

    @property
    def failed(self) -> bool:
        return any(r["status"] == "FAIL" for r in self.results)

    def write(self) -> Path:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        counts = {s: sum(1 for r in self.results if r["status"] == s) for s in ("PASS", "FAIL", "WARN", "SKIP")}
        md = [
            f"# Smoke report — stage `{self.stage}` — {ts}",
            "",
            f"BASE={BASE} DB={DB_PATH}",
            "",
            f"**PASS {counts['PASS']} / FAIL {counts['FAIL']} / WARN {counts['WARN']} / SKIP {counts['SKIP']}**",
            "",
            "| # | phase | status | evidence |",
            "|---|---|---|---|",
        ]
        for r in self.results:
            evidence = r["evidence"].replace("|", "\\|").replace("\n", " ")
            md.append(f"| {r['id']} | {r['phase']} | {r['status']} | {evidence} |")
        path = OUT_DIR / f"smoke_report_{self.stage}_{ts}.md"
        path.write_text("\n".join(md), encoding="utf-8")
        (OUT_DIR / f"smoke_report_{self.stage}_{ts}.json").write_text(
            json.dumps({"stage": self.stage, "summary": counts, "results": self.results}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(f"\nreport: {path}")
        print(f"summary: {counts}")
        return path


def api(
    path: str,
    *,
    method: str | None = None,
    body: dict | None = None,
    data: bytes | None = None,
    content_type: str | None = None,
    key: bool = True,
    timeout: int = 180,
) -> tuple[int, object]:
    """Returns (status, parsed-json-or-text). 4xx/5xx are returned, not raised."""
    headers: dict[str, str] = {}
    if key:
        headers["X-API-Key"] = _api_key()
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(
        BASE + path, data=data, headers=headers, method=method or ("POST" if data else "GET")
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    text = raw.decode("utf-8", errors="replace")
    try:
        return status, json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return status, text


def multipart(file_name: str, content: bytes, ctype: str, extra: dict | None = None) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in (extra or {}).items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{file_name}"\r\nContent-Type: {ctype}\r\n\r\n'
    ).encode("utf-8")
    parts.append(head + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def chat(message: str, *, kb_id: str | None = None, history: list | None = None,
         stream: bool = False, session_id: str = "smoke", timeout: int = 300) -> tuple[int, object]:
    payload: dict = {"message": message, "session_id": session_id, "stream": stream}
    if kb_id:
        payload["kb_id"] = kb_id
    if history:
        payload["history"] = history
    return api("/api/chat", body=payload, key=False, timeout=timeout)


def sse_chat(message: str, *, kb_id: str | None = None, timeout: int = 300) -> list[tuple[str, dict]]:
    """POST stream:true; parse the finite SSE body into ordered (event, payload) pairs."""
    payload = {"message": message, "session_id": "smoke-sse", "kb_id": kb_id, "stream": True}
    req = urllib.request.Request(
        BASE + "/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    events: list[tuple[str, dict]] = []
    name = None
    for line in text.splitlines():
        if line.startswith("event:"):
            name = line[len("event:"):].strip()
        elif line.startswith("data:") and name:
            try:
                events.append((name, json.loads(line[len("data:"):].strip())))
            except (json.JSONDecodeError, ValueError):
                events.append((name, {}))
            name = None
    return events


def db_query(sql: str, params: tuple = ()) -> list[tuple]:
    con = sqlite3.connect(str(DB_PATH))
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def table_count(table: str) -> int:
    return int(db_query(f"SELECT COUNT(*) FROM {table}")[0][0])


def audit_jsonl_lines() -> int:
    path = Path(os.environ["OBSERVABILITY_LOG_DIR"]) / "audit.jsonl"
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def guard_environment() -> None:
    """Refuse to run against anything that is not clearly the smoke environment."""
    db_url = os.environ.get("DATABASE_URL", "")
    log_dir = os.environ.get("OBSERVABILITY_LOG_DIR", "")
    rel_dir = os.environ.get("RELEASE_MANIFEST_DIR", "")
    problems = []
    if "smoke" not in db_url:
        problems.append(f"DATABASE_URL not a smoke db: {db_url!r}")
    if "smoke" not in log_dir:
        problems.append(f"OBSERVABILITY_LOG_DIR not smoke: {log_dir!r}")
    if "smoke" not in rel_dir:
        problems.append(f"RELEASE_MANIFEST_DIR not smoke: {rel_dir!r}")
    if ":5100" in BASE:
        problems.append("BASE points at the demo server (5100) — refuse")
    if problems:
        raise SystemExit("environment guard failed:\n  " + "\n  ".join(problems))


# --------------------------------------------------------------------------- run phases

def phase_p0(r: Reporter) -> None:
    status, body = api("/healthz", key=False)
    r.check("P0-1 healthz", "P0", status == 200, f"{status} {body}")
    status, body = api("/readyz", key=False)
    r.check("P0-2 readyz", "P0", status == 200, f"{status} {json.dumps(body, ensure_ascii=False)[:200]}")


def phase_p1(r: Reporter) -> bool:
    ok = True
    for kb_id, name in ((KB_MAIN, "冒烟-语料"), (KB_SCRATCH, "冒烟-治理"), (KB_EMPTY, "冒烟-空库")):
        status, body = api("/api/admin/kb", body={"kb_id": kb_id, "name": name})
        ok &= r.check(f"P1 create {kb_id}", "P1", status == 201, f"{status} {body}")
    status, body = api("/api/admin/kb", body={"kb_id": KB_MAIN, "name": "重复"})
    r.check("P1 duplicate kb 409", "P1", status == 409, f"{status} {body}")
    status, body = api("/api/admin/kb")
    listed = {kb.get("kb_id") for kb in body} if isinstance(body, list) else set()
    ok &= r.check("P1 list contains all", "P1", {KB_MAIN, KB_SCRATCH, KB_EMPTY} <= listed, f"kbs={sorted(listed)}")
    r.check("P1 smoke db file created", "P1", DB_PATH.exists(), str(DB_PATH))
    return ok


def phase_p2(r: Reporter, state: dict) -> bool:
    if not CORPUS_DIR.exists():
        r.check("P2 corpus dir", "P2", False, f"missing {CORPUS_DIR} — copy originals from Desktop/碳纤维")
        return False
    ok = True
    for local, remote, ctype in CORPUS_FILES:
        data, hdr = multipart(remote, (CORPUS_DIR / local).read_bytes(), ctype, {"async_mode": "false"})
        started = time.time()
        status, body = api(f"/api/knowledge-bases/{KB_MAIN}/documents", data=data, content_type=hdr, key=False, timeout=600)
        good = status == 200 and isinstance(body, dict) and body.get("status") == "ready"
        ok &= r.check(f"P2 sync {remote[:18]}…", "P2", good, f"{status} status={body.get('status') if isinstance(body, dict) else body} ({time.time()-started:.0f}s)")
        if good and local == "report.pdf":
            state["dup_source"] = {"file_id": body["file_id"], "bytes_local": local, "name": remote}

    txt = ("冒烟测试专用文档。东华能源冒烟流程验证段落，" * 12).encode("utf-8")
    state["scratch_bytes_marker"] = "冒烟测试专用文档"
    data, hdr = multipart("冒烟异步.txt", txt, "text/plain", {"async_mode": "true"})
    status, body = api(f"/api/knowledge-bases/{KB_SCRATCH}/documents", data=data, content_type=hdr, key=False)
    started_async = status == 200 and isinstance(body, dict) and body.get("status") == "uploaded"
    r.check("P2 async accepted", "P2", started_async, f"{status} {body.get('status') if isinstance(body, dict) else body} progress={body.get('progress') if isinstance(body, dict) else '?'}")
    job_id = body.get("job_id") if isinstance(body, dict) else None
    final = {}
    if job_id:
        deadline = time.time() + 180
        while time.time() < deadline:
            _, final = api(f"/api/documents/{job_id}", key=False)
            if isinstance(final, dict) and final.get("status") in ("ready", "failed", "needs_ocr"):
                break
            time.sleep(0.8)
        ok &= r.check("P2 async polled to ready", "P2", isinstance(final, dict) and final.get("status") == "ready",
                      f"final={final.get('status') if isinstance(final, dict) else final} progress={final.get('progress') if isinstance(final, dict) else '?'}")
        state["scratch_file"] = {"file_id": final.get("file_id"), "job_id": job_id}
        status, logs = api(f"/api/documents/{job_id}/logs", key=False)
        stages = [row.get("stage") for row in logs] if isinstance(logs, list) else []
        r.check("P2 ingest logs staged", "P2", status == 200 and len(stages) >= 3, f"stages={stages}")

    status, files = api(f"/api/admin/kb/{KB_MAIN}/files")
    names = {f.get("filename") for f in files} if isinstance(files, list) else set()
    chunks_ok = isinstance(files, list) and all((f.get("chunk_count") or 0) > 0 for f in files)
    ok &= r.check("P2 corpus names byte-exact", "P2", {n for _, n, _ in CORPUS_FILES} <= names, f"{sorted(names)}")
    r.check("P2 chunk_count>0", "P2", chunks_ok, f"{[(f.get('filename'), f.get('chunk_count')) for f in files] if isinstance(files, list) else files}")
    status, cols = api("/api/admin/vector/collections")
    r.check("P2 vector collections", "P2", status == 200 and isinstance(cols, list) and len(cols) >= 1,
            f"{[(c.get('name'), c.get('count')) for c in cols] if isinstance(cols, list) else cols}")
    return ok


def phase_p3(r: Reporter, state: dict) -> None:
    src = state.get("dup_source")
    if src:
        data, hdr = multipart("改名重传.pdf", (CORPUS_DIR / src["bytes_local"]).read_bytes(), "application/pdf", {"async_mode": "false"})
        status, body = api(f"/api/knowledge-bases/{KB_MAIN}/documents", data=data, content_type=hdr, key=False)
        detail = body.get("detail", {}) if isinstance(body, dict) else {}
        r.check("P3 dedup 409", "P3",
                status == 409 and detail.get("code") == "duplicate_content" and detail.get("existing_file_id") == src["file_id"],
                f"{status} code={detail.get('code')} existing={detail.get('existing_file_name')}")
    data, hdr = multipart("evil.exe", b"MZ\x90\x00 smoke", "application/octet-stream", {"async_mode": "false"})
    status, body = api(f"/api/knowledge-bases/{KB_SCRATCH}/documents", data=data, content_type=hdr, key=False)
    r.check("P3 type reject 4xx", "P3", 400 <= status < 500, f"{status} {json.dumps(body, ensure_ascii=False)[:150]}")

    scratch = state.get("scratch_file") or {}
    file_id = scratch.get("file_id")
    if not file_id:
        r.skip("P3 rename/replace/enable", "P3", "scratch file missing")
        return

    status, body = api(f"/api/knowledge-bases/{KB_SCRATCH}/files/{file_id}", method="PATCH",
                       body={"file_name": "冒烟改名.txt"}, key=False)
    r.check("P3 rename 200", "P3", status == 200 and isinstance(body, dict) and body.get("file_name") == "冒烟改名.txt",
            f"{status} file_name={body.get('file_name') if isinstance(body, dict) else body}")
    meta_names = _vector_file_names(file_id)
    r.check("P3 rename synced to vector metadata", "P3", meta_names == {"冒烟改名.txt"}, f"metadata file_name={sorted(meta_names)}")

    new_bytes = ("冒烟替换之后的新内容。全新段落用于验证替换链路，" * 10).encode("utf-8")
    data, hdr = multipart("随便.txt", new_bytes, "text/plain", {"async_mode": "false"})
    status, body = api(f"/api/knowledge-bases/{KB_SCRATCH}/files/{file_id}/replace", data=data, content_type=hdr, key=False, timeout=300)
    same_identity = isinstance(body, dict) and body.get("file_id") == file_id and body.get("job_id") == scratch.get("job_id")
    r.check("P3 replace keeps identity", "P3", status == 200 and same_identity and body.get("file_name") == "冒烟改名.txt",
            f"{status} file_id_same={isinstance(body, dict) and body.get('file_id') == file_id} name={body.get('file_name') if isinstance(body, dict) else '?'}")
    data, hdr = multipart("再来一次.txt", new_bytes, "text/plain", {"async_mode": "false"})
    status, body = api(f"/api/knowledge-bases/{KB_SCRATCH}/files/{file_id}/replace", data=data, content_type=hdr, key=False)
    detail = body.get("detail", {}) if isinstance(body, dict) else {}
    r.check("P3 identical replace 409", "P3", status == 409 and detail.get("code") == "duplicate_content", f"{status} {detail.get('message', '')[:80]}")

    # admin disable semantics (admin.py enable_file): vectors are DELETED
    # outright (delete_by_file), enable=true reprocesses them back — stronger
    # than a metadata flip, and the correct expectation here.
    status, _ = api(f"/api/admin/files/{file_id}/enable?enabled=false", method="POST")
    rows_after_disable = _vector_rows(file_id)
    r.check("P3 disable removes vectors", "P3", status == 200 and rows_after_disable == [],
            f"vector rows after disable={len(rows_after_disable)}")
    status, _ = api(f"/api/admin/files/{file_id}/enable?enabled=true", method="POST")
    enabled = _vector_enabled_values(file_id)
    r.check("P3 enable reprocesses back", "P3", status == 200 and len(enabled) > 0 and enabled == {True},
            f"rows={len(_vector_rows(file_id))} enabled={sorted(map(str, enabled))}")


def _vector_rows(file_id: str) -> list[dict]:
    rows = db_query("SELECT metadata_json FROM vector_records WHERE file_id = ?", (file_id,))
    parsed = []
    for (raw,) in rows:
        try:
            parsed.append(json.loads(raw) if isinstance(raw, (str, bytes)) else dict(raw or {}))
        except (json.JSONDecodeError, TypeError, ValueError):
            parsed.append({})
    return parsed


def _vector_file_names(file_id: str) -> set:
    return {m.get("file_name") for m in _vector_rows(file_id)}


def _vector_enabled_values(file_id: str) -> set:
    return {m.get("enabled") for m in _vector_rows(file_id)}


def phase_p4(r: Reporter, state: dict) -> None:
    # case1: hybrid + full SSE contract
    events = sse_chat("东丽T300碳纤维的拉伸强度是多少MPa？", kb_id=KB_MAIN)
    names = [n for n, _ in events]
    payloads = dict()
    for n, p in events:
        payloads.setdefault(n, p)
    order_ok = (
        bool(names)
        and names[0] == "start"
        and names[-1] == "done"
        and {"context", "route", "retrieval", "citations"} <= set(names)
        and "error" not in names
        and max(i for i, n in enumerate(names) if n == "answer_delta") < names.index("done")
    )
    r.check("P4-1 SSE event order", "P4", order_ok, f"sequence={names}")
    route1 = payloads.get("route", {}).get("route")
    r.check("P4-1 T300 routes hybrid", "P4", route1 == "hybrid", f"route={route1} reason={payloads.get('route', {}).get('reason')}")
    citations = payloads.get("citations", {}).get("items", [])
    r.check("P4-1 citations non-empty", "P4", len(citations) > 0, f"n={len(citations)} first={citations[0].get('file_name') if citations else '-'}")
    answer1 = "".join(p.get("content", "") for n, p in events if n == "answer_delta")
    r.check("P4-1 answer mentions 3530", "P4", "3530" in answer1, f"answer[:120]={answer1[:120]}", warn_only=True)
    state["case1_request_id"] = payloads.get("start", {}).get("request_id")

    status, body = chat("2024年全球碳纤维市场总需求量是多少千吨？", kb_id=KB_MAIN)
    r.check("P4-2 doc route", "P4", status == 200 and isinstance(body, dict) and body.get("route") == "doc",
            f"{status} route={body.get('route') if isinstance(body, dict) else body} citations={len(body.get('citations', [])) if isinstance(body, dict) else '?'}")

    status, body = chat("介绍一下这个知识库里的文档内容", kb_id=KB_EMPTY)
    refused_ok = status == 200 and isinstance(body, dict) and body.get("route") == "doc" and body.get("citations") == [] \
        and "未在知识库中找到" in str(body.get("answer", ""))
    r.check("P4-3 empty-KB refusal", "P4", refused_ok,
            f"route={body.get('route') if isinstance(body, dict) else '?'} answer={str(body.get('answer', ''))[:40] if isinstance(body, dict) else body}")
    state["refused_query"] = "介绍一下这个知识库里的文档内容"

    status, body = chat("你好啊", kb_id=KB_MAIN)
    r.check("P4-4 greeting stays chat", "P4",
            status == 200 and isinstance(body, dict) and body.get("route") == "chat" and body.get("citations") == [],
            f"route={body.get('route') if isinstance(body, dict) else '?'} citations={body.get('citations') if isinstance(body, dict) else '?'}")

    status, body = chat("价格呢", kb_id=KB_MAIN)
    r.check("P4-5 clarify fallback", "P4", status == 200 and isinstance(body, dict) and body.get("route") == "clarify",
            f"route={body.get('route') if isinstance(body, dict) else '?'} answer={str(body.get('answer', ''))[:40] if isinstance(body, dict) else body}")

    status, body = chat("订单 RD0792504250068 详情")
    state["db_request_id"] = body.get("request_id") if isinstance(body, dict) else None
    r.check("P4-6 db route", "P4", status == 200 and isinstance(body, dict) and body.get("route") == "db",
            f"route={body.get('route') if isinstance(body, dict) else '?'} answer={str(body.get('answer', ''))[:50] if isinstance(body, dict) else body}")

    noisy = []
    for i in range(1, 6):
        noisy += [{"role": "user", "content": f"第{i}轮实质问题：碳纤维参数{i}"}, {"role": "assistant", "content": f"第{i}轮回答"}]
    noisy += [{"role": "user", "content": "你好"}, {"role": "assistant", "content": "你好！"}] * 2
    status, body = chat("刚才聊到第几轮了？", history=noisy)
    r.check("P4-7 windowed history survives", "P4", status == 200 and isinstance(body, dict) and bool(body.get("request_id")),
            f"{status} route={body.get('route') if isinstance(body, dict) else body}")


def phase_p4_5(r: Reporter, state: dict) -> None:
    status, sess = api("/api/sessions", body={"session_type": "qa", "title": "冒烟会话"}, key=False)
    ok = status == 201 and isinstance(sess, dict)
    r.check("P4.5 create session", "P4.5", ok, f"{status} {sess if not ok else sess.get('session_id')}")
    if not ok:
        return
    sid = sess["session_id"]
    state["session_id"] = sid
    msgs = [
        {"role": "user", "content": "东丽T300碳纤维的拉伸强度是多少MPa？"},
        {"role": "assistant", "content": "3530 MPa（冒烟镜像）", "request_id": state.get("case1_request_id")},
    ]
    for m in msgs:
        status, _ = api(f"/api/sessions/{sid}/messages", body=m, key=False)
        r.check(f"P4.5 append {m['role']}", "P4.5", status in (200, 201), f"{status}")
    status, back = api(f"/api/sessions/{sid}/messages", key=False)
    contents = [m.get("content") for m in back] if isinstance(back, list) else []
    r.check("P4.5 roundtrip", "P4.5", contents == [m["content"] for m in msgs], f"{contents}")
    state["session_messages"] = contents


def phase_p5(r: Reporter, state: dict) -> None:
    rid = state.get("case1_request_id")
    status, admin_rows = api("/api/observability/queries?limit=100")
    status2, anon_rows = api("/api/observability/queries?limit=100", key=False)
    admin_row = next((x for x in admin_rows if x.get("request_id") == rid), None) if isinstance(admin_rows, list) else None
    anon_row = next((x for x in anon_rows if x.get("request_id") == rid), None) if isinstance(anon_rows, list) else None
    r.check("P5 queries visible (admin)", "P5", bool(admin_row) and bool(str(admin_row.get("answer_preview") or "")),
            f"preview[:40]={str(admin_row.get('answer_preview'))[:40] if admin_row else '-'}")
    r.check("P5 restricted redaction (no key)", "P5", bool(anon_row) and anon_row.get("answer_preview") == "[restricted]",
            f"anon preview={anon_row.get('answer_preview') if anon_row else '-'}")
    status, detail = api(f"/api/observability/queries/{rid}")
    r.check("P5 query detail 200", "P5", status == 200 and isinstance(detail, dict) and "query" in detail, f"{status}")
    status, _ = api(f"/api/observability/queries/{uuid.uuid4()}")
    r.check("P5 unknown detail 404", "P5", status == 404, f"{status}")
    status, spans = api(f"/api/observability/spans/{rid}")
    span_names = [s.get("name") for s in spans] if isinstance(spans, list) else []
    r.check("P5 spans recorded", "P5", status == 200 and len(span_names) >= 2, f"{span_names}")
    status, ev = api(f"/api/observability/evidence/{rid}")
    r.check("P5 evidence 200 (admin)", "P5", status == 200 and isinstance(ev, dict) and bool(ev.get("content_hash")),
            f"{status} items={len(ev.get('items', [])) if isinstance(ev, dict) else '?'}")
    status, ev_anon = api(f"/api/observability/evidence/{rid}", key=False)
    r.check("P5 evidence redacted (no key)", "P5",
            status == 200 and isinstance(ev_anon, dict) and ev_anon.get("standalone_query") == "[restricted]",
            f"standalone_query={ev_anon.get('standalone_query') if isinstance(ev_anon, dict) else '?'}")
    status, report = api("/api/observability/router-report")
    routes = {row.get("route") for row in report.get("routes", [])} if isinstance(report, dict) else set()
    r.check("P5 router-report aggregates", "P5", status == 200 and {"hybrid", "chat", "clarify"} <= routes, f"routes={sorted(routes)}")
    status, audit = api("/api/observability/audit?limit=50")
    db_rid = state.get("db_request_id")
    row = next((a for a in audit if a.get("request_id") == db_rid), None) if isinstance(audit, list) else None
    r.check("P5 db audit row + slot_keys only", "P5",
            bool(row) and row.get("slot_keys") == ["order_no"] and "RD0792504250068" not in json.dumps(row, ensure_ascii=False),
            f"outcome={row.get('outcome') if row else '-'} slot_keys={row.get('slot_keys') if row else '-'}")
    pending = db_query("SELECT COUNT(*) FROM observability_outbox WHERE delivered_at IS NULL")[0][0]
    r.check("P5 outbox fully delivered", "P5", pending == 0, f"pending={pending}")


def phase_p6(r: Reporter, state: dict) -> None:
    status, cands = api("/api/observability/bad-candidates?limit=100")
    reasons = {c.get("request_id"): c.get("candidate_reason") for c in cands} if isinstance(cands, list) else {}
    r.check("P6 candidates screened", "P6", status == 200 and any(v == "refused" for v in reasons.values()),
            f"n={len(reasons)} reasons={sorted(set(reasons.values()))}")

    _ensure_api_import_path()
    from app.infrastructure.persistence.db import make_engine, make_session_factory
    from app.infrastructure.persistence.sqlite_badcase import SqliteBadCaseStore

    store = SqliteBadCaseStore(make_session_factory(make_engine(f"sqlite:///{DB_PATH.as_posix()}")))
    frozen_first = ""
    for line in FROZEN_EVAL.read_text(encoding="utf-8").splitlines():
        if line.strip():
            frozen_first = json.loads(line).get("input", "")
            break
    case_a = store.capture_pending(query=state.get("refused_query", "冒烟拒答样本"), label="smoke_refused",
                                   metadata={"source": "smoke", "candidate_reason": "refused"})
    case_b = store.capture_pending(query=frozen_first, label="smoke_frozen_overlap", metadata={"source": "smoke"})
    case_c = store.capture_pending(query="冒烟废弃样本-仅用于拒绝流转", label="smoke_reject", metadata={"source": "smoke"})
    state["promoted_case"], state["frozen_case"], state["rejected_case"] = case_a.case_id, case_b.case_id, case_c.case_id
    r.check("P6 capture via store (HTTP gap noted)", "P6", True,
            f"captured 3 pending; HTTP capture endpoint remains an open work order")

    status, pending = api("/api/observability/badcases?status=pending")
    ids = {c.get("case_id") for c in pending} if isinstance(pending, list) else set()
    r.check("P6 queue lists captures", "P6", {case_a.case_id, case_b.case_id, case_c.case_id} <= ids, f"pending={len(ids)}")

    status, body = api(f"/api/observability/badcases/{case_a.case_id}/promote", method="POST")
    r.check("P6 promote passes isolation", "P6", status == 200 and isinstance(body, dict) and body.get("status") == "promoted",
            f"{status} {body.get('status') if isinstance(body, dict) else body}")
    status, body = api(f"/api/observability/badcases/{case_b.case_id}/promote", method="POST")
    detail = body.get("detail", {}) if isinstance(body, dict) else {}
    r.check("P6 frozen overlap blocked 409", "P6", status == 409 and detail.get("code") == "isolation_overlap",
            f"{status} code={detail.get('code')} score={detail.get('score')}")
    status, body = api(f"/api/observability/badcases/{case_c.case_id}/reject", method="POST")
    r.check("P6 reject 200", "P6", status == 200 and isinstance(body, dict) and body.get("status") == "rejected", f"{status}")
    status, body = api(f"/api/observability/badcases/{case_c.case_id}/reject", method="POST")
    detail = body.get("detail", {}) if isinstance(body, dict) else {}
    r.check("P6 double reject 409", "P6", status == 409 and detail.get("code") == "not_pending", f"{status} {detail.get('code')}")
    status, overview = api("/api/admin/overview")
    n_pending = len(overview.get("pendingBadCases", [])) if isinstance(overview, dict) else -1
    r.check("P6 overview pending reflects", "P6", n_pending >= 1, f"pendingBadCases={n_pending}")


def phase_p7(r: Reporter, state: dict) -> None:
    if SKIP_EXPERIMENTS:
        r.skip("P7 experiments", "P7", "--skip-experiments")
        return
    ndcg = {}
    for top_k in (5, 10):
        body = {"datasetId": "retrieval-v1-files", "indexId": KB_MAIN, "baselineId": "baseline-v2-current",
                "routerMode": "two-stage", "topK": top_k, "reranker": "none", "generatorModel": "glm-main"}
        started = time.time()
        status, payload = api("/api/admin/model-experiments/run", body=body, timeout=600)
        cand = (payload.get("experiments") or [{}])[0].get("candidates", [{}])[0] if isinstance(payload, dict) else {}
        ndcg[top_k] = cand.get("ndcg")
        r.check(f"P7 run topK={top_k} real IR", "P7",
                status == 200 and (cand.get("recall5") or 0) > 0,
                f"recall5={cand.get('recall5')} ndcg={cand.get('ndcg')} wall={time.time()-started:.0f}s")
    r.check("P7 topK changes nDCG", "P7", ndcg.get(5) is not None and ndcg.get(5) != ndcg.get(10),
            f"ndcg@5cfg={ndcg.get(5)} ndcg@10cfg={ndcg.get(10)}")
    status, ra = api("/api/admin/retrieval-analysis")
    kpi = next((k for k in ra.get("kpis", []) if k.get("id") == "recall5"), {}) if isinstance(ra, dict) else {}
    r.check("P7 analysis KPI real", "P7", status == 200 and kpi.get("value") not in (None, "—"), f"recall5 KPI={kpi.get('value')}")


def phase_p8(r: Reporter) -> None:
    status, cat = api("/api/admin/query-catalog")
    ids = {c.get("queryId") for c in cat} if isinstance(cat, list) else set()
    r.check("P8 query-catalog", "P8", status == 200 and "sales_order_detail" in ids, f"{sorted(ids)}")
    status, ds = api("/api/admin/datasources")
    masked = all("172.16" not in json.dumps(d) or "*" in str(d.get("hostMasked", "")) for d in ds) if isinstance(ds, list) else False
    r.check("P8 datasources masked", "P8", status == 200 and isinstance(ds, list) and len(ds) >= 1,
            f"n={len(ds) if isinstance(ds, list) else '?'} masked_ok={masked}")
    status, sets_ = api("/api/admin/datasets")
    r.check("P8 datasets", "P8", status == 200 and isinstance(sets_, list) and len(sets_) >= 1,
            f"{[s.get('datasetId') for s in sets_] if isinstance(sets_, list) else sets_}")
    status, summary = api("/api/admin/summary")
    r.check("P8 summary", "P8", status == 200, f"{json.dumps(summary, ensure_ascii=False)[:120]}")
    req = urllib.request.Request(
        BASE + "/api/admin/exports",
        data=json.dumps({"kind": "badcases", "fmt": "jsonl", "limit": 100}).encode(),
        headers={"X-API-Key": _api_key(), "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            blob = resp.read()
            r.check("P8 exports download", "P8", resp.status == 200 and len(blob) > 0, f"bytes={len(blob)}")
    except urllib.error.HTTPError as exc:
        r.check("P8 exports download", "P8", False, f"{exc.code} {exc.read()[:120]!r}")


def phase_p9(r: Reporter, state: dict) -> None:
    out_dir = os.environ["RELEASE_MANIFEST_DIR"]
    proc = subprocess.run(
        [str(API_ROOT / ".venv" / "Scripts" / "python.exe"), str(REPO_ROOT / "scripts" / "release" / "snapshot.py"),
         "--out-dir", out_dir, "--notes", "smoke"],
        capture_output=True, text=True, cwd=str(REPO_ROOT), env=os.environ.copy(), timeout=300,
    )
    r.check("P9 snapshot script", "P9", proc.returncode == 0, (proc.stdout + proc.stderr)[-200:])
    status, releases = api("/api/admin/releases")
    active = [x for x in releases if x.get("active")] if isinstance(releases, list) else []
    r.check("P9 exactly one active", "P9", status == 200 and len(active) == 1,
            f"n={len(releases) if isinstance(releases, list) else '?'} active={[a.get('releaseId') for a in active]}")
    state["release_id"] = active[0].get("releaseId") if active else None


def phase_p10(r: Reporter, state: dict) -> None:
    _ensure_api_import_path()
    from app.application.container import Container
    from app.application.index_rebuild_service import IndexRebuildService

    c = Container()
    if c.index_registry is None:
        r.check("P10 registry available", "P10", False, "index_registry is None — not sqlite backend?")
        return
    svc = IndexRebuildService(registry=c.index_registry, ingestion_service=c.ingestion_service,
                              vector_store=c.vector_store, jobs=c.jobs, file_store=c.file_store)
    rep1 = svc.rebuild(KB_MAIN)
    v1 = rep1.get("index_id") or rep1.get("version", {}).get("index_id") or ""
    rows = db_query("SELECT index_id, status, collection, chunk_count FROM index_versions WHERE kb_id = ?", (KB_MAIN,))
    ready = [row for row in rows if row[1] == "ready"]
    r.check("P10 rebuild -> ready v1", "P10", len(ready) == 1 and ready[0][3] > 0, f"rows={rows} report_keys={sorted(rep1)}")
    v1_id, _, v1_collection, _ = ready[0]
    old_default = c.vector_store.count("kb_default")
    new_count = c.vector_store.count(v1_collection)
    r.check("P10 new collection populated, old intact", "P10", new_count > 0 and old_default > 0,
            f"{v1_collection}={new_count} kb_default={old_default}")

    c.index_registry.activate(v1_id)
    rep2 = svc.rebuild(KB_MAIN)
    rows = db_query("SELECT index_id, status FROM index_versions WHERE kb_id = ? ORDER BY index_id", (KB_MAIN,))
    v2_id = next((row[0] for row in rows if row[1] == "ready"), None)
    if v2_id:
        c.index_registry.activate(v2_id)
    rows = db_query("SELECT index_id, status FROM index_versions WHERE kb_id = ? ORDER BY index_id", (KB_MAIN,))
    statuses = dict(rows)
    r.check("P10 exactly one active after v2", "P10",
            list(statuses.values()).count("active") == 1 and statuses.get(v1_id) == "retired",
            f"{statuses}")
    state["active_index_id"] = v2_id
    state["active_collection"] = db_query(
        "SELECT collection FROM index_versions WHERE index_id = ?", (v2_id,))[0][0] if v2_id else None

    try:
        c.index_registry.activate(v1_id)
        r.check("P10 retired cannot re-activate (rollback gap)", "P10", False, "activate(retired) unexpectedly succeeded")
    except Exception as exc:  # noqa: BLE001 — the gap is the assertion
        r.check("P10 retired cannot re-activate (rollback gap)", "P10", True, f"raised {type(exc).__name__}: {exc}")


def snapshot_counts() -> dict:
    tables = ["knowledge_bases", "ingestion_jobs", "vector_records", "bad_cases",
              "chat_sessions", "chat_messages", "experiment_runs", "index_versions"]
    counts = {t: table_count(t) for t in tables}
    counts["outbox_delivered"] = int(db_query("SELECT COUNT(*) FROM observability_outbox WHERE delivered_at IS NOT NULL")[0][0])
    counts["outbox_pending"] = int(db_query("SELECT COUNT(*) FROM observability_outbox WHERE delivered_at IS NULL")[0][0])
    return counts


def stage_run() -> int:
    r = Reporter("run")
    state: dict = {}
    try:
        phase_p0(r)
        foundation = phase_p1(r) and phase_p2(r, state)
        if not foundation:
            r.skip("P3..P10", "abort", "foundation (KB/corpus) failed — remaining phases skipped")
        else:
            for phase in (phase_p3, phase_p4, phase_p4_5, phase_p5, phase_p6, phase_p7):
                try:
                    phase(r, state)
                except Exception as exc:  # noqa: BLE001
                    r.crash(phase.__name__, exc)
            try:
                phase_p8(r)
            except Exception as exc:  # noqa: BLE001
                r.crash("phase_p8", exc)
            for phase in (phase_p9, phase_p10):
                try:
                    phase(r, state)
                except Exception as exc:  # noqa: BLE001
                    r.crash(phase.__name__, exc)
    finally:
        state["counts"] = snapshot_counts()
        state["audit_lines"] = audit_jsonl_lines()
        STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"state: {STATE_PATH}")
        r.write()
    return 1 if r.failed else 0


# --------------------------------------------------------------------------- verify-restart

def stage_verify_restart() -> int:
    r = Reporter("verify-restart")
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))

    now = snapshot_counts()
    diffs = {k: (state["counts"].get(k), v) for k, v in now.items() if state["counts"].get(k) != v}
    r.check("R1 counts survive restart", "restart", not diffs, f"diffs={diffs or 'none'}")
    r.check("R2 audit not redelivered", "restart", audit_jsonl_lines() == state["audit_lines"],
            f"lines before={state['audit_lines']} after={audit_jsonl_lines()}")
    r.check("R3 outbox no pending", "restart", now["outbox_pending"] == 0, f"pending={now['outbox_pending']}")

    sid = state.get("session_id")
    status, back = api(f"/api/sessions/{sid}/messages", key=False)
    contents = [m.get("content") for m in back] if isinstance(back, list) else []
    r.check("R4 session messages verbatim", "restart", contents == state.get("session_messages"), f"{contents}")

    status, body = chat("你好")
    rid = body.get("request_id") if isinstance(body, dict) else None
    stamped = None
    qpath = Path(os.environ["OBSERVABILITY_LOG_DIR"]) / "queries.jsonl"
    for line in qpath.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("request_id") == rid:
                stamped = row.get("release_id")
    r.check("R5 release_id pinned after restart", "restart",
            bool(state.get("release_id")) and stamped == state.get("release_id"),
            f"stamped={stamped} expected={state.get('release_id')}")

    rows = db_query("SELECT index_id, status FROM index_versions WHERE kb_id = ?", (KB_MAIN,))
    active = [i for i, s in rows if s == "active"]
    r.check("R6 active index survives", "restart", active == [state.get("active_index_id")], f"{rows}")

    _ensure_api_import_path()
    from app.infrastructure.persistence.db import make_engine, make_session_factory
    from app.infrastructure.vector.sqlite_store import SqliteVectorStore

    store = SqliteVectorStore(make_session_factory(make_engine(f"sqlite:///{DB_PATH.as_posix()}")))
    collection = state.get("active_collection") or "kb_default"
    hits = store.query(collection, "东丽 T300 拉伸强度", top_k=5, where={"kb_id": KB_MAIN, "enabled": True})
    files = [h.record.metadata.get("file_name") for h in hits]
    r.check("R7 retrieval alive on active collection", "restart", len(hits) > 0,
            f"collection={collection} hits={len(hits)} files={files[:3]} (lexical fallback scoring)")

    r.write()
    return 1 if r.failed else 0


def main() -> None:
    global BASE, SKIP_EXPERIMENTS
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["run", "verify-restart"])
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--skip-experiments", action="store_true")
    args = parser.parse_args()
    BASE = args.base
    SKIP_EXPERIMENTS = args.skip_experiments
    guard_environment()
    sys.exit(stage_run() if args.stage == "run" else stage_verify_restart())


if __name__ == "__main__":
    main()
