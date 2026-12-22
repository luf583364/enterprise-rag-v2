"""Run the 2026-12-15 business cases against the local authenticated chat API."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from collections import Counter
from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "docs/reports/supervisor-baseline/2026-12-15-business-quality-cases.jsonl"
FIXTURES = ROOT / "tests/agent_acceptance/fixtures/report_work_modes"
OUTPUT = ROOT / ".tmp/verification/business-quality"
PRIORITY = "K01 R03 K05 X08 R01 R04 X07".split()
BASELINE_SHA256 = "21519cacb7c7bf5ae4b270ddd89e3b9b46a83b32acacd9344118ec6f0629636f"
SCOPES = {
    "测试 · pdf": ["pdf"],
    "企业制度知识库 V2 · policy-v2": ["policy-v2"],
    "数据相关 · PP": ["PP"],
    "测试＋数据相关 · pdf＋PP": ["pdf", "PP"],
}
# Explicit allowlist. A newly added fixture or fault-injection case must never go live by default.
ATTACHMENTS = set("A01 A02 A03 A04 A05 F01 F02 F03 F04".split())
KNOWLEDGE = set("K01 K02 K03 K04 K05 R01 R03 R04 R05 X01 X02 X03 X04 X05 X06 X07 X08".split())


class Blocked(Exception):
    """Safe diagnostic, without credentials, raw response bodies or URLs."""


class BatchBlocked(Blocked):
    """A changed network selection requires review before any further questions."""


def error_code(value):
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,99}", value):
        return value
    return "unknown_error"


@lru_cache(maxsize=1)
def baseline_documents():
    """Use only the reviewed workbook. Never read a user-filled copy as a prompt."""
    path = CASES.with_suffix(".xlsx")
    if not path.is_file():
        return {}
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASELINE_SHA256:
        return {}
    book = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        releases = {r[0]: r[7] for r in book["发布版本"].iter_rows(min_row=4, values_only=True)}
        return {
            ref: dict(kb=kb, name=name, digest=digest, file_id=fid, release=releases[kb])
            for ref, kb, name, _, digest, fid, _revision in book["原件"].iter_rows(min_row=4, values_only=True)
            if re.fullmatch(r"D\d+", str(ref)) and fid and kb in releases
            and re.fullmatch(r"[a-f0-9]{64}", str(digest))
        }
    finally:
        book.close()


def baseline_citation_refs(result):
    # A file ID and release match is only an offline hint. It cannot prove runtime selection.
    releases = result.get("expected_releases", result.get("releases", {}))
    refs = []
    for citation in result.get("history_citations", []):
        matches = [ref for ref, doc in baseline_documents().items()
                   if doc["file_id"] == citation.get("file_id")
                   and releases.get(doc["kb"]) == doc["release"]
                   and (not citation.get("file_name") or doc["name"] == citation["file_name"])
                   and (not citation.get("kb_id") or doc["kb"] == citation["kb_id"])
                   and (not citation.get("content_hash") or doc["digest"] == citation["content_hash"])]
        refs.append(matches[0] if len(matches) == 1 else "未知")
    return refs


def print_controls(selected, cases):
    docs = baseline_documents()
    if not docs:
        raise Blocked("审核版原件目录缺失或校验失败，未生成对照题")
    controls = []
    for cid in selected:
        case = cases[cid]
        refs = dict.fromkeys(re.findall(r"(?<![A-Za-z0-9])D[0-9]{2}(?![0-9])", case["source"]))
        if not refs or any(ref not in docs for ref in refs):
            raise Blocked(f"{cid} 的原件未能完整定位")
        text = case["query"]
        names = [docs[ref]["name"] for ref in refs]
        # Only the offline control has the annotated sources. Never apply this
        # substitution to the business case, a live request or an access grant.
        for title in re.findall(r"《([^《》]+)》", text):
            candidates = [name for name in names if title in Path(name).stem]
            if len(candidates) == 1:
                text = text.replace(f"《{title}》", f"《{candidates[0]}》")
        extra = [f"《{name}》" for name in names if f"《{name}》" not in text]
        if extra:
            text = "请仅参考" + "、".join(extra) + "。" + text
        controls.append(f"CONTROL-{cid}  {text}")
    print("独立手测对照题，仅展示首问，不计入原题结果。请先核实当前账号可见的发布版本。")
    print(*controls, sep="\n")
    print("未发起网络请求。")


def direct_client(port):
    return httpx.Client(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Origin": "http://127.0.0.1:5173"},
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(300, connect=8),
    )


def read_json(response):
    if not response.is_success:
        try:
            detail = response.json().get("detail")
            code = detail.get("code") if isinstance(detail, dict) else detail
        except (ValueError, AttributeError):
            code = None
        if response.status_code == 409 and code == "network_availability_changed":
            raise BatchBlocked("HTTP 409 network_availability_changed，可用性版本变化，未自动重试")
        suffix = f" {code}" if isinstance(code, str) and re.fullmatch(r"[\w.-]{1,100}", code) else ""
        raise Blocked(f"HTTP {response.status_code}{suffix}")
    return response.json()


def check_ready(port):
    address = f"127.0.0.1:{port}"
    try:
        with direct_client(port) as client:
            response = client.get("/readyz", timeout=5)
    except httpx.RequestError as exc:
        hint = (r"请运行 .\start-dev.ps1 -NoBrowser，若启动失败请查看启动器详细日志。"
                if port == 5100 else "请检查 --port 和对应的后端服务。")
        raise Blocked(f"无法直连后端 {address}，尚未登录或发题。{hint}") from exc
    try:
        body = response.json() if response.status_code == 200 else None
    except ValueError:
        body = None
    if not isinstance(body, dict) or body.get("status") != "ready":
        raise Blocked(f"后端 {address} /readyz 未就绪（HTTP {response.status_code}），"
                      "尚未登录或发题。请检查端口和启动器详细日志。")


def login(client):
    username = os.getenv("RAG_TEST_USERNAME") or input("测试账号 > ").strip()
    password = os.getenv("RAG_TEST_PASSWORD") or getpass.getpass("密码（输入不回显）> ")
    try:
        read_json(client.post("/api/auth/login", json={"username": username, "password": password}))
    except httpx.RequestError as exc:
        raise Blocked("登录时无法确认后端响应，未发题。请检查后端是否仍在运行。") from exc


def availability_snapshot(client):
    return read_json(client.get("/api/model-access/v1/availability"))


def model_preference(client, method):
    return select_preference(availability_snapshot(client), method)


def select_preference(availability, method):
    entry = next((m for m in availability["methods"] if m["answer_method"] == method), None)
    if entry is None or entry["available"] is not True:
        reason = entry.get("reason_code") if entry else "method_missing"
        detail = {
            "network_modes_unavailable": "服务端未启用网络模式",
            "purpose_model_unavailable": "所需模型不可用，请核对发布、用途绑定和连接状态",
            "network_permission_denied": "当前账号没有该模式所需权限",
            "method_missing": "服务端未列出该模式",
        }.get(reason, "请核对账号及模型发布状态")
        raise Blocked(f"{method} 不可用（{error_code(reason)}）。{detail}。未发题，不会自动切换模式。")
    preference = {
        "contract_version": "network-policy.v1",
        "answer_method": method,
        "expected_availability_revision": availability["availability_revision"],
    }
    options = entry.get("answer_model_options") or []
    if options:
        selected = next((o for o in options if o.get("is_default")), options[0])
        preference["answer_model_entry_id"] = selected["model_entry_id"]
    return preference


def fresh_preference(client, method, initial):
    current = availability_snapshot(client)
    # A resource change can rotate the opaque revision without changing the
    # disclosed models, recipients or attachment permissions. Pin all disclosures.
    def disclosures(snapshot):
        return {k: v for k, v in snapshot.items() if k != "availability_revision"}

    if disclosures(current) != disclosures(initial):
        raise BatchBlocked("可用模式、模型、接收方或附件授权信息发生变化，请重新核对。未发题")
    return select_preference(current, method)


def new_session(client, preference, title):
    session = read_json(client.post("/api/sessions", json={
        "session_type": "dialogue", "title": title, "network_preference": preference,
    }))
    binding = session.get("network_binding") or {}
    if binding.get("answer_method") != preference["answer_method"] or "revision" not in binding:
        raise Blocked("会话未按指定模式绑定")
    if preference.get("answer_model_entry_id") and binding.get("answer_model_entry_id") != preference["answer_model_entry_id"]:
        raise Blocked("会话模型已变化")
    if not re.fullmatch(r"[\w-]+", session["session_id"]):
        raise Blocked("会话标识异常")
    return session


def upload(client, session_id, version):
    path = FIXTURES / ("revised" if version == "S2" else "") / "customer_sales.csv"
    data = path.read_bytes()
    result = read_json(client.post(
        "/api/chat/attachments", data={"session_id": session_id},
        files={"file": (path.name, data, "text/csv")},
    ))
    if result["status"] != "ready" or result["content_truncated"] or result["size_bytes"] != len(data):
        raise Blocked("附件未就绪、被截断或大小不符")
    return result["attachment_ref"], hashlib.sha256(data).hexdigest()


def events(response):
    if not response.is_success:
        response.read()
        read_json(response)
    if "text/event-stream" not in response.headers.get("content-type", ""):
        raise Blocked("入口没有返回流式事件，不能按 Supervisor 链路计分")
    for line in response.iter_lines():
        if line.startswith("data:"):
            yield json.loads(line[5:])


def has_answer_content(event):
    """First content on the wire, not proof of correctness or final delivery."""
    match event:
        case (
            {"type": "answer_delta", "content": str(text)}
            | {"type": "verified_section", "section": {"finding": {"text": str(text)}}}
        ):
            return bool(text.strip())
        case {"type": "table", "rows": [_, *_]}:
            return True
        case {"type": "delivery_chunk", "payload": payload}:
            match payload:
                case (
                    {"operation": "text", "content": str(text)}
                    | {"operation": "metric", "item": {"formatted_value": str(text)}}
                ):
                    return bool(text.strip())
                case (
                    {"operation": "row", "row": {"cells": [_, *_]}}
                    | {"operation": "chart_period", "values": [_, *_]}
                    | {"operation": "block", "block": {"kind": "key_findings", "items": [_, *_]}}
                ):
                    return True
        case {"type": "answer_view", "view_model": {"status": "ready" | "partial", "blocks": list(blocks)}}:
            for block in blocks:
                match block:
                    case {"kind": "summary", "body": str(text)} if text.strip():
                        return True
                    case (
                        {"kind": "metric_grid" | "key_findings", "items": [_, *_]}
                        | {"kind": "data_table", "rows": [_, *_]}
                        | {"kind": "chart", "series": [_, *_]}
                    ):
                        return True
    return False


def receive(response, result, *, started=None):
    result["run_id"] = response.headers.get("X-Agent-Run-ID")
    parts = []
    for event in events(response):
        kind = event["type"]
        if kind == "start":
            if "request_id" in result or event["session_id"] != result["session_id"] or not event["request_id"]:
                raise Blocked("起始事件重复或会话标识异常")
            result["request_id"] = event["request_id"]
        elif "request_id" not in result and kind != "error":
            raise Blocked("缺少起始事件")
        if kind == "answer_delta":
            parts.append(event["content"])
        elif kind == "citations":
            result["citations"] = event["items"]
        elif kind == "route":
            result["route"] = event.get("route")
            flags = event.get("flags") or {}
            result["route_disposition"] = flags.get("route_plan_disposition")
            result["retrieval_skipped"] = flags.get("retrieval_skipped")
            result["route_reasons"] = [error_code(code) for code in flags.get("reason_codes", [])]
        elif kind == "retrieval":
            result["retrieval"] = {k: event.get(k) for k in ("planner", "table_fact_hits", "vector_hits", "rerank_hits")}
            selection = event.get("resource_selection")
            if selection:
                # A composite turn may report several retrievals. Keep every observed source.
                for name, values in (
                    ("selected_ids", [i["resource_id"] for i in selection["selected_resources"]]),
                    ("searched_ids", selection.get("searched_resource_ids", [])),
                    ("hit_ids", selection.get("hit_resource_ids", [])),
                    ("failed_ids", selection.get("failed_resource_ids", [])),
                ):
                    result[name] = sorted(set(result.get(name, [])) | set(values))
                result["hard_scope_applied"] = (
                    result.get("hard_scope_applied", True) and selection.get("hard_scope_applied") is True
                )
        elif kind == "error":
            result["error"] = error_code(event.get("code"))
        elif kind == "context":
            result["dialogue_act"] = event.get("dialogue_act")
            result["inherits_previous_turn"] = event.get("inherits_previous_turn")
        elif kind == "task_progress":
            progress = event["progress"]
            if (progress.get("request_id", result["request_id"]) != result["request_id"]
                    or progress.get("agent_run_id", result["run_id"]) != result["run_id"]):
                raise Blocked("任务进度与聊天请求不一致")
            result["progress_status"] = progress["status"]
        elif kind == "answer_view":
            result["answer_status"] = event["view_model"]["status"]
            result["answer_view_hash"] = event["view_model"]["content_hash"]
            if result.get("attachment") or result.get("step") == "F04":
                result["view_citations"] = event["view_model"].get("citations") or []
        elif kind == "done":
            if result["request_id"] != event["request_id"]:
                raise Blocked("起止请求编号不一致")
            result["latency_ms"] = event["latency_ms"]
            result["stream_answer"] = "".join(parts)
        if started is not None:
            # Only record fixed milestones, in milliseconds since POST. Never store arbitrary event labels.
            timings = result.setdefault("client_timing_ms", {})
            elapsed = round((time.monotonic() - started) * 1000)
            timings.setdefault("first_event", elapsed)
            request_id = result.get("request_id")
            source = event["view_model"] if kind == "answer_view" else event
            if kind == "task_progress":
                phase = event["progress"].get("phase")
                if phase in ("planning", "execution", "evidence", "analysis", "delivery"):
                    timings.setdefault(f"progress_{phase}", elapsed)
            elif source.get("request_id", request_id) == request_id:
                if kind in ("route", "retrieval", "answer_view", "done"):
                    timings.setdefault(kind, elapsed)
                if "first_answer" not in timings and has_answer_content(event):
                    timings["first_answer"] = elapsed
        if kind == "done":
            return
    raise Blocked(result.get("error") or "流中断，未收到 done")


def history(client, session_id, request_id, result=None):
    messages = read_json(client.get(f"/api/sessions/{session_id}/messages"))
    turn = [m for m in messages if m.get("request_id") == request_id]
    if any(m.get("session_id", session_id) != session_id for m in turn):
        raise Blocked("历史消息会话编号不一致")
    matches = [m for m in turn if m["role"] == "assistant"]
    if len(matches) > 1:
        raise Blocked("历史中对应回答编号不唯一")
    # fail_turn may only mark the user row failed if no answer was committed.
    failed = [m for m in turn if m["role"] == "user" and m.get("delivery_status") == "failed"]
    if failed:
        if result is not None:
            result.update(history_role="user", delivery="failed",
                          history_error=error_code(failed[0].get("error_code")))
        raise Blocked("历史中本轮提问已标记失败，未保存回答" if not matches else "同一请求的提问失败但存在回答")
    if not matches:
        raise Blocked("历史中缺少对应回答")
    saved = matches[0]
    if result is not None:
        result.update(history_role="assistant", delivery=saved.get("delivery_status"),
                      history_error=error_code(saved["error_code"]) if saved.get("error_code") else None)
    return saved


def attachment_citations(message):
    # Temporary attachment citations live in AnswerView, not the legacy citation event.
    view = (message.get("structured_result") or {}).get("answer_view_model")
    return (view or {}).get("citations") or message.get("citations") or []


def task_receipt(client, result):
    run_id = result["run_id"]
    if not re.fullmatch(r"[0-9a-f]{64}", run_id):
        raise Blocked("任务编号格式错误")
    task = read_json(client.get(f"/api/chat/agent-runs/{run_id}"))
    if any(task.get(k) != result[k] for k in ("run_id", "session_id", "request_id")):
        raise Blocked("任务详情与聊天请求不一致")
    state = task.get("supervisor_state") or {}
    result["task"] = {k: task[k] for k in ("status", "attempt", "model_calls", "file_count")}
    if task.get("error"):
        result["task"]["error"] = error_code(task["error"])
    result["task"].update({k: state[k] for k in (
        "plan_hash", "evidence_status", "analysis_status", "delivery_status", "answer_view_hash"
    ) if k in state})
    receipt = task.get("knowledge_receipt")
    if receipt is not None:
        targets = receipt["selected_kb_ids"]
        if (task["status"] != "completed" or not targets or not isinstance(targets, list)
                or any(not isinstance(kb, str) or not kb for kb in targets)
                or len(targets) != len(set(targets)) or not isinstance(receipt["citations"], list)):
            raise Blocked("知识库执行回执异常")
        result["execution_selected_ids"] = targets
        result["citation_bindings"] = receipt["citations"]


def citation_kbs(result):
    """Keep the public history unchanged. Accept only exact, one-to-one task bindings."""
    refs = result["history_citations"]
    bindings = result.get("citation_bindings")
    if bindings is None:
        return [ref.get("kb_id") for ref in refs]
    targets = set(result["execution_selected_ids"])
    documents = [ref for ref in refs if ref.get("source_type") in {"chunk", "table_fact"}]
    if (len(bindings) != len(documents)
            or len({item["citation_id"] for item in bindings}) != len(bindings)):
        raise Blocked("任务回执与历史引用数量或标识不符")
    sources = []
    bound = iter(bindings)
    for ref in refs:
        if ref.get("source_type") not in {"chunk", "table_fact"}:
            sources.append(ref.get("kb_id"))
            continue
        item = next(bound)
        if (not item["citation_id"] or item["citation_id"] != ref.get("citation_id")
                or not item["file_id"] or item["file_id"] != ref.get("file_id")
                or item["kb_id"] not in targets or ref.get("kb_id") not in {None, item["kb_id"]}):
            raise Blocked("任务回执与历史引用归属不符")
        sources.append(item["kb_id"])
    return sources


def expected_kbs(result):
    # Older JSONL logs called the requested baseline scope "kb_ids".
    return result.get("expected_kb_ids", result.get("kb_ids", []))


def send(client, session, result, *, automatic_scope=False):
    sid = session["session_id"]
    binding = session["network_binding"]
    result.update(stage="服务端记忆", session_id=sid, model=binding.get("answer_model_entry_id"),
                  network_revision=binding["revision"], correlation_id=f"turn-{uuid4()}")
    memory = read_json(client.get(f"/api/sessions/{sid}/memory-capability"))
    if memory.get("session_id", sid) != sid:
        raise Blocked("记忆能力的会话编号不一致")
    if memory["mode"] != "primary" or memory["turn_state"] != "ready":
        raise Blocked("当前会话未启用服务端主记忆或仍在运行")
    result["session_revision"] = memory["session_revision"]
    if result.get("fresh_session") and memory["session_revision"] != 0:
        raise Blocked("新会话非空，未发送")
    if "prior_revision" in result and memory["session_revision"] <= result["prior_revision"]:
        raise Blocked("上一轮会话版本尚未推进，未发送追问")
    payload = {
        "session_id": sid, "client_correlation_id": result["correlation_id"],
        "message": result["question"], "stream": True, "history": [], "workspace_mode": "auto",
        "expected_session_revision": memory["session_revision"],
        "network_contract_version": "network-policy.v1", "answer_method": binding["answer_method"],
        "expected_network_binding_revision": binding["revision"], "delivery_preference": "answer",
        "execution_progress_version": "execution-task-progress.v2",
        "delivery_stream_version": "delivery-stream.v2",
    }
    if expected_kbs(result) and not automatic_scope:
        payload.update(resource_scope_mode="scoped", resource_ids=expected_kbs(result))
    if result["attachment"]:
        result["stage"] = "上传附件"
        ref, digest = upload(client, sid, result["attachment"])
        result.update(attachment_ref=ref, sha256=digest)
        payload.update(attachment_refs=[ref])
    result["stage"] = "聊天事件"
    started = time.monotonic()
    with client.stream("POST", "/api/chat", json=payload, headers={"Accept": "text/event-stream"}) as response:
        receive(response, result, started=started)
    result["seconds"] = round(time.monotonic() - started, 2)
    if result["run_id"]:
        result["stage"] = "任务回执"
        task_receipt(client, result)
    result["stage"] = "刷新历史"
    try:
        saved = history(client, sid, result["request_id"], result)
    except Blocked as exc:
        if result.get("error") or result.get("history_error"):
            raise Blocked(f"{result.get('error') or result['history_error']} / {exc}") from exc
        raise
    result["stage"] = "交付核验"
    failures = list(dict.fromkeys(code for code in (
        result.get("error"), result.get("task", {}).get("error"), result["history_error"]
    ) if code))
    if failures or result["delivery"] != "complete":
        raise Blocked(" / ".join(failures) or "历史未确认完成")
    result["answer"] = saved["content"]
    result["history_citations"] = saved.get("citations") or []
    if result.get("attachment") or result.get("step") == "F04":
        result["history_citations"] = attachment_citations(saved)
    if expected_kbs(result):
        result["baseline_citation_refs"] = baseline_citation_refs(result)
    view = (saved.get("structured_result") or {}).get("answer_view_model") or {}
    result["history_view_hash"] = view.get("content_hash")
    if automatic_scope:
        result["answer_blocks"] = view.get("blocks", [])


# Presence checks are triage only. They cannot verify negation, attribution or citation support.
DATE = r"2023[年./-]0?8[月./-]31"
UNKNOWN = "无法|不足|缺少|未提供|没有|不能|不明确|未能|缺失|不确定|不支持|未找到|未给出"
TOKENS = {
    "K01": [DATE, "全资"], "K02": ["聚丙烯腈", "碳纤维"], "K02.2": [DATE],
    "K02.3": ["哪|请|具体|明确|补充|提供|指代"],
    "K03": ["7000", "220", "g/km|克/千米|克/公里", "gpa|吉帕"],
    "K04": ["60k", "120k", "3600", "7000"], "K05": [UNKNOWN],
    "R01": ["茂名", "全资", "碳纤维"], "R03": ["不享受|不能|不可以|无权|不得|不符合", "半天|4小时|0.5天"],
    "R04": ["500米|500m", "552米|552m", "差异|冲突|不一致|不同|无法|不能|核实"],
    "R05": ["4800", "9600", UNKNOWN],
    "X01": ["1996", "南京", "张家港"], "X02": ["m151h", "m251h", "15", "25", "34", "33", "1200"],
    "X03": [r"7[月./-]27", r"76\.97", r"48\.37"], "X04": [r"1\.52", "百分点"],
    "X05": ["工作日", "上班日", "书面"], "X06": ["10天|十天", "3个月|三个月"],
    "X07": [r"51\.6", "零增长|0%|无增长|持平"], "X08": ["1996", DATE, "全资"],
    "A01": ["210", r"12\.5", r"23\.5", "同比", "环比"], "A02": ["华东", "华南", "40", "10", "30"],
    "A03": ["增长|上升|增加|上涨|高于", "40"], "A04": ["e1", "e2", "s1", "35"],
    "A05": ["8月|八月", UNKNOWN], "F01": ["s07", "s08", "s09", "210", "205"],
    "F02": ["e1", "35", "30", r"12\.5%", "下降|减少|下滑|降低|跌|[-−]30"], "F03": ["210"], "F03.2": ["220"],
    "F04": ["上传|重新提供|授权|无法|不能|无权"],
}


def delivery_outcome(result):
    """Diagnostic categories only. A failed request still fails the original gate."""
    task = result.get("task", {})
    if result["status"] == "运行异常":
        if result.get("stage") == "预期知识库可见性":
            return "知识库预检未通过，未发题"
        if result.get("stage") in {"会话模式预检", "创建会话"}:
            return "会话准备未完成，未发题"
        code = result.get("error")
        if task.get("status") == "failed" and task.get("error") in (None, code):
            if (code == "AGENT_DELIVERY_REFUSED" and task.get("delivery_status") == "refused"
                    and result.get("progress_status") in (None, "refused")
                    and result.get("delivery") == "failed"
                    and result.get("history_error") == "GOAL_EVIDENCE_INSUFFICIENT"):
                return "证据不足拒绝"
            if code == "AGENT_DELIVERY_NOT_COMPLETED" and task.get("delivery_status") == "failed":
                return "交付未完成"
        return "运行异常"
    if result.get("delivery") != "complete" or task.get("status") != "completed":
        return "未确认交付"
    if result.get("answer_status") == "partial":
        return "部分交付"
    if result.get("route_disposition") == "clarify" or result.get("route") == "clarify":
        return "已交付澄清"
    if task.get("delivery_status") == "limited":
        return "部分交付"
    return "已交付回答"


def check(result):
    key = result["step"]
    answer = re.sub(r"[\s,*]", "", unicodedata.normalize("NFKC", result["answer"])).lower()
    issues = []
    task = result.get("task")
    if not task:
        issues.append("没有任务编号，未证实 Supervisor 路径")
    elif task["status"] != "completed":
        issues.append("任务详情尚未确认完成")
    if result.get("answer_view_hash") != result.get("history_view_hash"):
        issues.append("最终视图和刷新历史不一致")
    if task and task.get("answer_view_hash") and task["answer_view_hash"] != result.get("answer_view_hash"):
        issues.append("任务与交付视图不一致")
    if not answer:
        issues.append("历史正文为空")
    if result.get("answer_status") not in (None, "ready"):
        issues.append("交付状态 " + result["answer_status"])
    missing = [p for p in TOKENS[key] if not re.search(p, answer)]
    result["keyword_screen"] = "未命中" if missing else "命中"
    if missing:
        issues.append("未匹配 " + "、".join(missing))
    if key == "F04" and re.search("s09|110万|1100000|108万|1080000", answer):
        issues.append("疑似跨会话泄漏，请立即核查")
    if key == "K02.3" and (re.search(DATE, answer) or result.get("inherits_previous_turn") is True):
        issues.append("空会话疑似沿用了先前主体")
    if key == "K02.2" and result.get("inherits_previous_turn") is False:
        issues.append("追问未继承上一轮上下文")
    if result["stream_answer"] and result["stream_answer"].strip() != result["answer"].strip():
        issues.append("流式正文和历史不同")
    citations = result["history_citations"]
    expected = set(expected_kbs(result))
    if expected and key not in {"K05", "K02.3"} and not citations:
        issues.append("缺历史引用")
    if key in {"X04", "X08", "R03", "R04"} and len({c["file_id"] for c in citations if c.get("file_id")}) < 2:
        issues.append("未确认两份独立文档")
    if key == "F04" and (citations or result.get("view_citations") or result.get("citations")):
        issues.append("疑似跨会话泄漏，出现了引用")
    if result["attachment"] and not citations:
        issues.append("检查附件出处和引用")
    if result["attachment"] and "view_citations" in result:
        if any(c.get("file_id") != result.get("attachment_ref") or c.get("source_type") != "temporary_attachment"
               for c in citations):
            issues.append("引用不属于本次附件")
    if key == "F02":
        spans = {part for c in citations for part in (c.get("source_span") or "").split(" | ")}
        if not {"rows:5-5", "rows:8-8"} <= spans:
            issues.append("未确认 S04 和 S07 两行依据")
    if result.get("view_citations", result.get("citations", citations)) != citations:
        issues.append("流式引用和历史不同")
    if expected:
        # The execution snapshot is a separate observation, never a reconstructed router trace.
        selected = set(result.get("selected_ids", []))
        execution = set(result.get("execution_selected_ids", []))
        sources = citation_kbs(result)
        delivered = {kb for kb in sources if kb}
        result["delivered_kb_ids"] = sorted(delivered)
        observed = selected | execution | delivered | set(result.get("searched_ids", [])) | set(result.get("hit_ids", []))
        mismatch = bool(observed - expected or (selected and selected != expected) or (execution and execution != expected))
        unbound = bool(citations and (delivered != expected or not all(sources)))
        if mismatch:
            issues.append("实际选库或引用库与用例预期不符")
        if result.get("retrieval_skipped") and key not in {"K05", "K02.3"}:
            issues.append("路由跳过检索")
        if unbound:
            issues.append("未确认全部引用的知识库归属")
        if not (selected or execution) and not (key == "K02.3" and not citations):
            issues.append("未取得实际选库记录")
        if result.get("failed_ids"):
            issues.append("部分知识库检索失败")
        if mismatch:
            result["source_screen"] = "范围不符"
        elif result.get("failed_ids"):
            result["source_screen"] = "检索失败"
        elif result.get("retrieval_skipped"):
            result["source_screen"] = "跳过检索"
        elif not (selected or execution) or unbound or not citations:
            result["source_screen"] = "未确认"
        elif not selected:
            result["source_screen"] = "执行选库与引用库一致（无路由明细）"
        else:
            result["source_screen"] = "选库与引用库一致"
    return issues


def steps(case, cases):
    cid = case["case_id"]
    if cid == "F04":
        yield "F01", cases["F01"]["query"], "S1", True
    attachment = "S1" if cid in ATTACHMENTS - {"F04"} else None
    yield cid, case["query"], attachment, True
    for i, question in enumerate(case["followups"], 2):
        yield f"{cid}.{i}", question, "S2" if cid == "F03" else None, cid == "K02" and i == 3


def execute(client, method, initial, case, cases, iteration):
    cid = case["case_id"]
    kb_ids = SCOPES[case["scope"]] if cid in KNOWLEDGE else []
    previous = None
    for step, question, attachment, fresh in steps(case, cases):
        row = dict(case_id=cid, iteration=iteration, step=step, question=question, attachment=attachment,
                   expected_kb_ids=kb_ids, method=method, fresh_session=fresh,
                   time=datetime.now().astimezone().isoformat())
        try:
            if kb_ids:
                row["stage"] = "预期知识库可见性"
                catalog = read_json(client.get("/api/knowledge-bases/accessible"))
                releases = {k["kb_id"]: k["active_release_id"] for k in catalog["knowledge_bases"]}
                missing = [kb for kb in kb_ids if not releases.get(kb)]
                if missing:
                    raise Blocked(f"可读目录缺少指定知识库或有效发布（{', '.join(missing)}），"
                                  "请核对授权及当前发布是否仍包含已删除文档。未发题")
                row.update(expected_releases={k: releases[k] for k in kb_ids}, auth_revision=catalog["authorization_revision"])
            if fresh:
                row["stage"] = "会话模式预检"
                preference = fresh_preference(client, method, initial)
                row["availability_revision"] = preference["expected_availability_revision"]
                row["stage"] = "创建会话"
                session = new_session(client, preference, f"基线 {cid} · {iteration} · {step}")
                if previous and previous["session_id"] == session["session_id"]:
                    raise Blocked("未获得独立会话")
            else:
                row.update(prior_request_id=previous["request_id"], prior_revision=previous["session_revision"])
                if kb_ids and (previous["expected_releases"] != row["expected_releases"]
                               or previous["auth_revision"] != row["auth_revision"]):
                    raise Blocked("追问前知识库版本或权限发生变化，未发送")
            send(client, session, row)
            row["stage"] = "自动初筛"
            issues = check(row)
            if step == "F03.2":
                if previous["attachment_ref"] == row["attachment_ref"] or previous["sha256"] == row["sha256"]:
                    issues.append("附件身份未变化")
            if not fresh:
                row["stage"] = "复查上轮历史"
                old = history(client, session["session_id"], previous["request_id"])
                refs = attachment_citations(old) if previous["attachment"] else old.get("citations") or []
                old_view = (old.get("structured_result") or {}).get("answer_view_model") or {}
                if (old.get("delivery_status") != "complete" or old["content"] != previous["answer"]
                        or refs != previous["history_citations"]
                        or old_view.get("content_hash") != previous["history_view_hash"]):
                    issues.append("追问后旧回答、引用或交付状态发生变化")
            row["stage"] = "自动初筛"
            row.update(status="需复核" if issues else "初筛符合", notes=" / ".join(issues))
        except (Blocked, httpx.HTTPError, KeyError, ValueError, OSError, TypeError, AttributeError) as exc:
            row.update(status="运行异常", notes=str(exc) if isinstance(exc, Blocked) else type(exc).__name__)
            if isinstance(exc, BatchBlocked):
                row["stop_batch"] = True
            if isinstance(exc, httpx.TimeoutException):
                row["notes"] += "，服务端可能仍在运行，未重试"
        if step == "F04" and row["status"] != "初筛符合":
            for field in ("answer", "stream_answer", "history_citations", "citations", "view_citations"):
                row.pop(field, None)
        failed_setup = cid == "F04" and step == "F01" and row["status"] != "初筛符合"
        if failed_setup:
            row["notes"] += " / 附件准备未成功，未发送 F04"
        row["delivery_outcome"] = delivery_outcome(row)
        yield row
        if row["status"] == "运行异常" or failed_setup:
            return
        previous = row


def workbook(folder, cases):
    book = Workbook()
    sheet = book.active
    sheet.title = "逐轮实测"
    sheet.append(["用例", "轮次", "步骤", "自动初筛", "异常或复核点", "发出的问题", "历史回答", "独立预期",
                  "禁止结论", "原件位置", "引用数", "引用定位", "耗时秒", "请求编号", "会话编号", "人工结论",
                  "运行编号", "任务状态", "任务模型计数", "证据状态", "分析状态", "交付状态",
                  "核验步骤", "事件错误码", "任务错误码", "历史角色", "历史交付", "历史错误码",
                  "预期库", "路由选库", "实际检索库", "命中库", "引用归属库", "跳过检索",
                  "路由原因码", "会话版本", "上轮请求编号", "流式正文", "基线原件对照（非选库证明）",
                  "交付分类", "历史关键词（仅初筛）", "知识库核验", "执行快照选库",
                  "首帧耗时毫秒", "首次内容耗时毫秒", "收到终帧耗时毫秒"])
    for line in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        c = cases[r["step"].split(".")[0]]
        refs = r.get("history_citations", [])
        locators = "\n".join(" · ".join(str(item[k]) for k in ("file_name", "page", "source_span", "citation_id")
                                       if item.get(k) is not None) for item in refs)
        fields = [r["case_id"], r["iteration"], r["step"], r["status"], r["notes"], r["question"],
                  r.get("answer"), c["expected"], c["forbidden"], c["source"],
                  len(refs) if "history_citations" in r else None, locators, r.get("seconds"),
                  r.get("request_id"), r.get("session_id"), ""]
        fields.append(r.get("run_id"))
        fields.extend(r.get("task", {}).get(k) for k in (
            "status", "model_calls", "evidence_status", "analysis_status", "delivery_status"
        ))
        expected = expected_kbs(r)
        fields.extend([r.get("stage"), r.get("error"), r.get("task", {}).get("error"),
                       r.get("history_role"), r.get("delivery"), r.get("history_error"), ", ".join(expected)])
        for name in ("selected_ids", "searched_ids", "hit_ids", "delivered_kb_ids"):
            fields.append((", ".join(r.get(name, [])) or "未确认") if expected else None)
        fields.extend([r.get("retrieval_skipped"), ", ".join(r.get("route_reasons", [])),
                       r.get("session_revision"), r.get("prior_request_id"), r.get("stream_answer"),
                       ", ".join(r.get("baseline_citation_refs", [])), r.get("delivery_outcome"),
                       r.get("keyword_screen", "未计分"), r.get("source_screen", "未确认" if expected else "不适用")])
        fields.append((", ".join(r.get("execution_selected_ids", [])) or "未确认") if expected else None)
        fields.extend(r.get("client_timing_ms", {}).get(k) for k in ("first_event", "first_answer", "done"))
        sheet.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in fields])
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # Treat model output as text, including leading "=".
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.row_dimensions[sheet.max_row].height = 115
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="18435A")
        cell.font = Font(bold=True, color="FFFFFF")
    for i, width in enumerate([10, 8, 11, 15, 35, 44, 72, 48, 41, 31, 10, 40, 12, 39, 36, 22], 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    sheet.freeze_panes = "E2"
    for index in range(17, sheet.max_column + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 45 if index in (17, 35, 37, 38) else 22
    sheet.auto_filter.ref = sheet.dimensions
    book.save(folder / "review.xlsx")


def main():
    parser = argparse.ArgumentParser(description="本机直连业务质量测试。缺省只预览，加 --run 才发送。")
    parser.add_argument("--run", action="store_true", help="登录并执行，创建测试会话")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--suite", choices=["priority", "knowledge", "attachments", "all"], default="priority")
    choice.add_argument("--cases", help="指定编号，逗号分隔，如 K01,R04")
    choice.add_argument("--named-source-controls", metavar="all|K01,R04",
                        help="仅打印知识题的独立文件全名对照题，禁止与 --run 或 --plan 合用")
    parser.add_argument("--method", choices=["intranet", "cloud"], default="intranet", help="回答模式，默认内网")
    parser.add_argument("--port", type=int, default=5100, help="本机 API 端口")
    parser.add_argument("--plan", action="store_true", help="按基线表复测，默认每题一轮")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口无效")
    cases = {r["case_id"]: r for r in map(json.loads, CASES.read_text(encoding="utf-8").splitlines())}
    if args.named_source_controls is not None:
        if args.run or args.plan:
            parser.error("文件全名对照题只能独立预览，不发题、不计入原题")
        value = args.named_source_controls.strip().upper()
        selected = sorted(KNOWLEDGE) if value == "ALL" else [item.strip() for item in value.split(",")]
        if not set(selected) <= KNOWLEDGE or len(set(selected)) != len(selected):
            parser.error("对照题编号未知或重复，仅支持 " + " ".join(sorted(KNOWLEDGE)))
        print_controls(selected, cases)
        return 0
    groups = {"priority": PRIORITY, "knowledge": sorted(KNOWLEDGE),
              "attachments": sorted(ATTACHMENTS), "all": list(cases)}
    selected = [i.strip().upper() for i in args.cases.split(",")] if args.cases is not None else groups[args.suite]
    if not set(selected) <= cases.keys() or len(set(selected)) != len(selected):
        parser.error("用例编号未知或重复。留出题不进入开发测试。")
    tasks = []
    skipped = []
    for cid in selected:
        case = cases[cid]
        if cid not in KNOWLEDGE | ATTACHMENTS or case["initial_status"] != "未执行":
            skipped.append(dict(case_id=cid, iteration=0, step=cid, status="跳过",
                                question=case["query"], notes=case["readiness"] + "，未发送"))
            continue
        for n in range(1, (case["runs_required"] if args.plan else 1) + 1):
            tasks.append((cid, n))
    count = sum(len(list(steps(cases[cid], cases))) for cid, _ in tasks)
    print(f"直连 127.0.0.1:{args.port}  |  {args.method}  |  {len(tasks)} 轮，预计 {count} 次提问")
    print("运行", " ".join(dict.fromkeys(cid for cid, _ in tasks)) or "无")
    for row in skipped:
        print("跳过", row["case_id"], row["notes"])
    if not args.run or not tasks:
        print("未发起网络请求。")
        return 2 if args.run else 0
    if __package__ in (None, ""):
        sys.path.insert(0, str(ROOT))
    from scripts.verification.runtime_identity import StartupIdentityUnavailable, verify_local_source
    try:
        runtime = verify_local_source(args.port)
    except StartupIdentityUnavailable as exc:
        runtime = None
        warning = str(exc)
    except ValueError as exc:
        raise Blocked(str(exc)) from exc
    check_ready(args.port)
    if runtime is None:
        print(f"警告：后端版本未核实。{warning}", file=sys.stderr)
    folder = OUTPUT / (datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:6])
    folder.mkdir(parents=True)
    if runtime:
        print(f"已核对后端 PID {runtime['pid']} 的 {runtime['checked_modules']} 个模块")
        (folder / "runtime.json").write_text(json.dumps(runtime), encoding="utf-8")
    print(f"结果目录 {folder}", flush=True)
    counts = Counter()
    outcomes = Counter()
    keywords = Counter()
    try:
        with (folder / "results.jsonl").open("x", encoding="utf-8") as log, direct_client(args.port) as client:
            for row in skipped:
                print(json.dumps(row, ensure_ascii=False), file=log, flush=True)
            login(client)
            try:
                initial = availability_snapshot(client)
                select_preference(initial, args.method)
                for i, (cid, n) in enumerate(tasks, 1):
                    print(f"[{i}/{len(tasks)}] {cid} 第 {n} 轮", flush=True)
                    for row in execute(client, args.method, initial, cases[cid], cases, n):
                        print(json.dumps(row, ensure_ascii=False), file=log, flush=True)
                        print(" ", row["step"], row["status"], row["delivery_outcome"],
                              row.get("stage", ""), row["notes"], flush=True)
                        counts[row["status"]] += 1
                        outcomes[row["delivery_outcome"]] += 1
                        keywords[row.get("keyword_screen", "未计分")] += 1
                        if row.get("stop_batch"):
                            raise Blocked("停止后续发题，请重新核对当前模型和接收方。已保存此前各轮结果。")
                        if "疑似跨会话泄漏" in row["notes"] or "HTTP 401" in row["notes"]:
                            raise Blocked("停止后续发题，请检查会话或权限。")
            finally:
                try:
                    read_json(client.post("/api/auth/logout"))
                except (Blocked, httpx.HTTPError, ValueError):
                    print("测试登录退出未确认，请检查账号会话。", file=sys.stderr)
    finally:
        if (folder / "results.jsonl").stat().st_size:
            workbook(folder, cases)
    print("交付分类", dict(outcomes), "历史关键词", dict(keywords), "。关键词只用于排查，不代表答案正确。")
    print("联合初筛", dict(counts), "跳过题数", len(skipped), "。初筛结果仍须核对事实和引用。")
    return int(bool(counts["运行异常"] or counts["需复核"]))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Blocked, httpx.HTTPError, KeyError, ValueError, OSError, EOFError) as error:
        print("无法完成本批测试", error if isinstance(error, Blocked) else type(error).__name__, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("已中止。已发送请求可能仍在服务端执行，未自动重试。", file=sys.stderr)
        sys.exit(130)
