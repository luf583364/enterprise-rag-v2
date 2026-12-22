"""Offline checks for the business baseline runner. No real API, model or proxy."""

import hashlib
import json
import sys
from types import SimpleNamespace

import httpx
import pytest
from openpyxl import Workbook, load_workbook

from scripts.evaluation import run_business_quality as runner
from scripts.verification import runtime_identity


@pytest.fixture(scope="module", autouse=True)
def synthetic_baseline(tmp_path_factory):
    """Exercise the real readers without installing a substitute for the live case files."""
    cases = tmp_path_factory.mktemp("offline-baseline") / "synthetic.jsonl"
    book = Workbook()
    releases = book.active
    releases.title = "发布版本"
    releases["A4"], releases["H4"] = "pdf", "release-a"
    releases["A5"], releases["H5"] = "PP", "release-b"
    documents = book.create_sheet("原件")
    documents["A3"] = "ID"
    for index, (kb, name) in enumerate([
        ("pdf", "试验场地.docx"), ("pdf", "20301201公告.docx"),
        ("PP", "设备指南2030(1).docx"), ("pdf", "样本参数表.xlsx"),
        ("PP", "东站季报.pdf"), ("PP", "西站季报.pdf"),
    ], 1):
        documents.append([f"D{index:02}", kb, name, None, hashlib.sha256(name.encode()).hexdigest(),
                          f"file-{index}", f"revision-{index}"])
    workbook = cases.with_suffix(".xlsx")
    book.save(workbook)

    controls = {
        "K03": ("按《样本参数表》甲站工作表列出读数。", "D04"),
        "R04": ("《试验场地》和《20301201公告》分别说场地多大？", "D01、D02"),
        "X02": ("对照设备目录，列出两种零件的尺寸。", "D03"),
        "X04": ("比较《东站》和《西站》的读数。", "D05、D06"),
        "X08": ("对照《设备指南2030》和《20301201公告》，说明设备用途。", "D03、D02"),
    }
    followups = {"K02": ["何时启用？", "何时启用？"], "F03": ["按新版重算。"]}
    with cases.open("w", encoding="utf-8") as out:
        for cid in sorted(runner.KNOWLEDGE | runner.ATTACHMENTS | {"R02", "B04", "P01", "F05"}):
            query, source = controls.get(cid, (f"合成请求 {cid}", "D01"))
            scope = "测试＋数据相关 · pdf＋PP" if cid == "X08" else (
                "数据相关 · PP" if cid.startswith("X") else "测试 · pdf"
            )
            row = dict(case_id=cid, scope=scope, query=query, source=source,
                       followups=followups.get(cid, []), initial_status="未执行", runs_required=1,
                       readiness="合成样本", expected="测试预期", forbidden="测试排除项")
            print(json.dumps(row, ensure_ascii=False), file=out)

    runner.baseline_documents.cache_clear()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runner, "CASES", cases)
        patch.setattr(runner, "BASELINE_SHA256", hashlib.sha256(workbook.read_bytes()).hexdigest())
        yield
    runner.baseline_documents.cache_clear()


def test_missing_local_cases_stop_before_live_preflight(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "CASES", tmp_path / "missing.jsonl")
    monkeypatch.setattr(runtime_identity, "verify_local_source", lambda *_: pytest.fail("preflight attempted"))
    monkeypatch.setattr(runner, "direct_client", lambda *_: pytest.fail("network attempted"))
    monkeypatch.setattr(sys, "argv", ["runner", "--run", "--suite", "all"])
    with pytest.raises(FileNotFoundError):
        runner.main()


def test_direct_client_ignores_proxy_and_redirects(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://invalid.proxy.test:8888")
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    targets = []

    def stop_at_socket(address, *args, **kwargs):
        targets.append(address)
        raise ConnectionRefusedError("offline check")

    monkeypatch.setattr("socket.create_connection", stop_at_socket)
    with runner.direct_client(5100) as client:
        assert not client.trust_env and not client.follow_redirects
        with pytest.raises(httpx.ConnectError):
            client.get("/api/model-access/v1/availability")
    assert targets == [("127.0.0.1", 5100)]


@pytest.mark.parametrize("status", [None, 503, 302, 200])
def test_unready_api_stops_before_credentials_and_output(monkeypatch, tmp_path, status):
    def missing(_):
        raise runtime_identity.StartupIdentityUnavailable("no record")

    def api(request):
        assert request.method == "GET" and request.url.path == "/readyz"
        if status is None:
            raise httpx.ConnectError("unreachable")
        return httpx.Response(status, text="unexpected backend response")

    monkeypatch.setattr(runtime_identity, "verify_local_source", missing)
    monkeypatch.setattr(runner, "OUTPUT", tmp_path)
    monkeypatch.setattr(runner, "login", lambda _: pytest.fail("credentials requested"))
    monkeypatch.setattr(runner, "direct_client", lambda port: httpx.Client(
        base_url=f"http://127.0.0.1:{port}", transport=httpx.MockTransport(api), trust_env=False,
    ))
    monkeypatch.setattr(sys, "argv", ["runner", "--run", "--suite", "all", "--method", "cloud"])
    with pytest.raises(runner.Blocked, match="127.0.0.1:5100.*尚未登录或发题"):
        runner.main()
    assert not list(tmp_path.iterdir())


def test_login_disconnect_is_reported_without_retry(monkeypatch):
    monkeypatch.setenv("RAG_TEST_USERNAME", "test")
    monkeypatch.setenv("RAG_TEST_PASSWORD", "offline-value")
    paths = []

    def api(request):
        paths.append(request.url.path)
        raise httpx.ConnectError("offline-value")

    with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(api)) as client:
        with pytest.raises(runner.Blocked, match="登录.*未发题") as caught:
            runner.login(client)
    assert paths == ["/api/auth/login"]
    assert "offline-value" not in str(caught.value)


def test_preview_and_isolated_cases_never_login(monkeypatch):
    monkeypatch.setattr(runner, "direct_client", lambda _: pytest.fail("network attempted"))
    monkeypatch.setattr(sys, "argv", ["runner", "--suite", "all", "--plan"])
    assert runner.main() == 0
    monkeypatch.setattr(sys, "argv", ["runner", "--run", "--cases", "B04,P01,R02,F05"])
    assert runner.main() == 2
    monkeypatch.setattr(sys, "argv", ["runner", "--run", "--cases", "H01"])
    with pytest.raises(SystemExit):
        runner.main()


def test_local_source_requires_live_listener_and_exact_startup_digest(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_identity, "ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("V2_RUNTIME_IDENTITY_FILE", raising=False)
    monkeypatch.setattr(runtime_identity, "process_start", lambda pid: ("token", 0))
    monkeypatch.setattr(runtime_identity, "_listener_matches", lambda pid, port: pid == 12 and port == 5100)
    monkeypatch.setattr(runtime_identity, "_read_http", lambda *args: (b'{"status":"ok","version":"1"}', {}))
    source = tmp_path / "apps/api/app/main.py"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"old")
    startup = tmp_path / "enterprise-rag-v2/runtime-identities/api-test.json"
    startup.parent.mkdir(parents=True)
    startup.write_text(json.dumps({
        "schema_version": "api-startup-identity.v1", "api_version": "1", "api_port": 5100,
        "process": {"pid": 12, "creation_token": "token"}, "build_id": "sha256:example",
        "startup_loaded_app_modules": {
            "app.main": {"path": str(source), "file_sha256_at_startup": runner.hashlib.sha256(b"old").hexdigest()}
        },
    }), encoding="utf-8")
    assert runtime_identity.verify_local_source(5100) == {
        "pid": 12, "checked_modules": 1, "build_id": "sha256:example",
    }
    with pytest.raises(runtime_identity.StartupIdentityUnavailable):
        runtime_identity.verify_local_source(5101)
    source.write_bytes(b"new")
    monkeypatch.setattr(runner, "direct_client", lambda _: pytest.fail("stale worker received login"))
    monkeypatch.setattr(sys, "argv", ["runner", "--run", "--cases", "K01"])
    with pytest.raises(runner.Blocked, match="RestartApi"):
        runner.main()
    monkeypatch.setattr(runtime_identity, "_listener_matches", lambda *args: False)
    with pytest.raises(runtime_identity.StartupIdentityUnavailable):
        runtime_identity.verify_local_source(5100, startup)


def stream(*items):
    return httpx.Response(
        200, headers={"Content-Type": "text/event-stream; charset=utf-8"},
        text=": heartbeat\n\n" + "".join(f"data: {json.dumps(e)}\n\n" for e in items),
    )


START = dict(type="start", session_id="s", request_id="id")
DONE = dict(type="done", request_id="id", latency_ms=51)


def test_timings_start_at_chat_post_and_exclude_empty_progress_and_metadata(monkeypatch):
    now = SimpleNamespace(value=10.0)
    monkeypatch.setattr(runner, "time", SimpleNamespace(monotonic=lambda: now.value))

    def api(request):
        if request.url.path.endswith("/memory-capability"):
            now.value = 15.0
            return httpx.Response(200, json=dict(mode="primary", turn_state="ready", session_revision=0))
        if request.url.path == "/api/chat":
            now.value = 15.125
            return stream(
                START, dict(type="route"), dict(type="retrieval"),
                dict(type="task_progress", progress=dict(status="running", phase="analysis")),
                dict(type="task_progress", progress=dict(status="running", phase="private")),
                dict(type="delivery_chunk", payload=dict(operation="begin")),
                dict(type="answer_delta", content="  "), dict(type="citations", items=[]),
                dict(type="answer_delta", content="answer"), dict(type="answer_delta", content="!"), DONE,
            )
        assert request.url.path.endswith("/messages")
        return httpx.Response(200, json=[dict(role="assistant", request_id="id", delivery_status="complete",
                                              content="  answer!")])

    original = runner.events

    def timed_events(response):
        for event in original(response):
            now.value += 0.125
            yield event

    monkeypatch.setattr(runner, "events", timed_events)
    row = dict(kb_ids=[], question="q", attachment=None)
    session = dict(session_id="s", network_binding=dict(answer_method="intranet", revision=1))
    with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(api), trust_env=False) as client:
        runner.send(client, session, row)
    assert row["client_timing_ms"] == {
        "first_event": 250, "route": 375, "retrieval": 500, "progress_analysis": 625,
        "first_answer": 1250, "done": 1500,
    }
    assert row["latency_ms"] == 51 and row["seconds"] == 1.5
    assert row["stream_answer"] == "  answer!"


@pytest.mark.parametrize("event", [
    dict(type="verified_section", section={"finding": {"text": "fact"}}),
    dict(type="table", rows=[[0]]),
    dict(type="delivery_chunk", payload=dict(operation="row", row={"cells": [0]})),
    dict(type="answer_view", view_model=dict(status="partial", content_hash="hash",
                                             blocks=[dict(kind="summary", body="fact")])),
])
def test_timing_records_only_first_structured_content_and_no_fake_done(event, monkeypatch):
    ticks = iter([1.0, 2.0, 3.0, 4.0, 5.0])
    monkeypatch.setattr(runner, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    row = {"session_id": "s"}
    metadata = dict(type="delivery_chunk", payload=dict(operation="block", block={"kind": "limitations"}))
    other = dict(event, request_id="other")
    if event["type"] == "answer_view":
        other = dict(event, view_model=dict(event["view_model"], request_id="other"))
    with pytest.raises(runner.Blocked, match="未收到 done"):
        runner.receive(stream(START, metadata, other, event, event), row, started=0)
    assert row["client_timing_ms"]["first_answer"] == 4000
    assert "done" not in row["client_timing_ms"]
    if event["type"] == "answer_view":
        assert row["client_timing_ms"]["answer_view"] == 4000


@pytest.mark.parametrize("frames", [
    [START, dict(type="answer_delta", content="partial")],
    [START, dict(DONE, request_id="other")],
    [dict(START, session_id="other"), DONE],
    [DONE],
])
def test_incomplete_or_mixed_stream_fails(frames):
    with pytest.raises(runner.Blocked):
        runner.receive(stream(*frames), {"session_id": "s"})


def test_controlled_full_run(monkeypatch, tmp_path):
    calls, uploads, questions, sessions = [], [], [], {}
    refs = [{"citation_id": "e1", "file_name": "制度"}, {"citation_id": "e2", "page": 4}]
    replies = iter(["聚丙烯腈和碳纤维", "2023年8月31日", "请明确主体",
                    "母公司1996年，2023年8月31日成立的全资子公司", "210万元", "220万元",
                    "S07 S08 S09 210万元 205万元", "请重新上传", "=1+1"])

    def api(request):
        path = request.url.path
        calls.append(path)
        assert request.url.host == "127.0.0.1"
        if path == "/readyz":
            return httpx.Response(200, json={"status": "ready"})
        if path == "/api/auth/login":
            return httpx.Response(200, json={}, headers={"Set-Cookie": "auth=mock-session; Path=/"})
        assert "auth=mock-session" in request.headers["cookie"]
        if path == "/api/model-access/v1/availability":
            body = dict(availability_revision=f"v{len(sessions)}",
                        methods=[dict(answer_method="intranet", available=True)])
        elif path == "/api/knowledge-bases/accessible":
            body = dict(authorization_revision=1, knowledge_bases=[
                dict(kb_id=x, active_release_id="v1") for x in ("pdf", "PP")])
        elif path == "/api/sessions":
            pref = json.loads(request.content)["network_preference"]
            assert pref["answer_method"] == "intranet"
            assert pref["expected_availability_revision"] == f"v{len(sessions)}"
            sid = f"s{len(sessions)}"
            sessions[sid] = []
            body = dict(session_id=sid, network_binding=dict(revision=1, answer_method="intranet"))
        elif path.endswith("/memory-capability"):
            body = dict(mode="primary", turn_state="ready", session_revision=len(sessions[path.split("/")[3]]))
        elif path == "/api/chat/attachments":
            data = request.content.split(b"Content-Type: text/csv\r\n\r\n")[1].split(b"\r\n--")[0]
            uploads.append(data)
            body = dict(attachment_ref=f"a{len(uploads)}", status="ready", content_truncated=False, size_bytes=len(data))
        elif path == "/api/chat":
            payload = json.loads(request.content)
            questions.append(payload)
            assert payload["stream"] and not payload["history"]
            assert "expected" not in payload and "forbidden" not in payload
            sid = payload["session_id"]
            rid = str(len(questions))
            answer = next(replies)
            citations = refs if payload.get("resource_ids") or payload.get("attachment_refs") else []
            sessions[sid].append(dict(role="assistant", request_id=rid, delivery_status="complete",
                                      citations=citations, content=answer))
            response = stream(dict(START, session_id=sid, request_id=rid),
                              dict(type="answer_delta", content=answer),
                              dict(type="citations", items=citations), dict(DONE, request_id=rid))
            response.headers["X-Agent-Run-ID"] = rid.zfill(64)
            return response
        elif path.startswith("/api/chat/agent-runs/"):
            rid = str(len(questions))
            assert path.endswith(rid.zfill(64))
            body = dict(request_id=rid, session_id=questions[-1]["session_id"], run_id=rid.zfill(64),
                        status="completed", model_calls=3, attempt=0, file_count=0)
        elif path.endswith("/messages"):
            body = sessions[path.split("/")[3]]
        else:
            assert path == "/api/auth/logout"
            body = {}
        return httpx.Response(200, json=body)

    monkeypatch.setenv("RAG_TEST_USERNAME", "test")
    monkeypatch.setenv("RAG_TEST_PASSWORD", "fake-password-for-test")
    monkeypatch.setattr(runner, "OUTPUT", tmp_path)
    monkeypatch.setattr(runtime_identity, "verify_local_source", lambda port: {"pid": 1, "checked_modules": 2})
    monkeypatch.setattr(runner, "direct_client", lambda port: httpx.Client(
        base_url=f"http://127.0.0.1:{port}", transport=httpx.MockTransport(api), trust_env=False,
    ))
    monkeypatch.setattr(sys, "argv", ["runner", "--run", "--cases", "K02,X08,F03,F04,K01,B04"])
    assert runner.main() == 1  # K01 has a deliberately wrong answer
    assert calls[:2] == ["/readyz", "/api/auth/login"]
    assert calls[-1] == "/api/auth/logout"
    assert len(sessions) == 7
    assert [q["session_id"] for q in questions] == ["s0", "s0", "s1", "s2", "s3", "s3", "s4", "s5", "s6"]
    assert questions[1]["expected_session_revision"] == 1
    assert questions[3]["resource_ids"] == ["pdf", "PP"]
    cases = {c["case_id"]: c for c in map(json.loads, runner.CASES.read_text(encoding="utf-8").splitlines())}
    assert questions[3]["message"] == cases["X08"]["query"]
    assert questions[4]["attachment_refs"] == ["a1"] and questions[5]["attachment_refs"] == ["a2"]
    assert b"1100000" in uploads[0] and b"1200000" in uploads[1]
    assert "attachment_refs" not in questions[7]
    folder = next(tmp_path.iterdir())
    log = (folder / "results.jsonl").read_text(encoding="utf-8")
    assert "fake-password-for-test" not in log and "mock-session" not in log
    rows = list(map(json.loads, log.splitlines()))
    assert rows[0]["status"] == "跳过"
    assert "client_timing_ms" not in rows[0]
    timings = rows[1]["client_timing_ms"]
    assert 0 <= timings["first_event"] <= timings["first_answer"] <= timings["done"]
    # Neither an expected scope nor a readable release proves the server selected it.
    assert [r["status"] for r in rows[1:-1]] == ["需复核"] * 4 + ["初筛符合"] * 4
    assert rows[2]["prior_request_id"] == rows[1]["request_id"]
    assert rows[3]["fresh_session"] and "prior_request_id" not in rows[3]
    assert rows[4]["expected_kb_ids"] == ["pdf", "PP"]
    assert rows[4]["delivered_kb_ids"] == [] and "selected_ids" not in rows[4]
    assert rows[4]["notes"] == "未确认两份独立文档 / 未确认全部引用的知识库归属 / 未取得实际选库记录"
    assert rows[-1]["status"] == "需复核"
    assert rows[-1]["task"]["model_calls"] == 3
    sheet = load_workbook(folder / "review.xlsx").active
    assert sheet.max_row == 11 and sheet["G11"].data_type == "s"
    assert sheet["AC6"].value == "pdf, PP" and sheet["AD6"].value == "未确认"
    assert [cell.value for cell in sheet[1][-3:]] == ["首帧耗时毫秒", "首次内容耗时毫秒", "收到终帧耗时毫秒"]
    assert all(cell.value is None for cell in sheet[2][-3:])
    assert [cell.value for cell in sheet[3][-3:]] == [timings[k] for k in ("first_event", "first_answer", "done")]


def test_stream_error_cannot_be_counted_as_success():
    def api(request):
        if request.url.path.endswith("/memory-capability"):
            return httpx.Response(200, json=dict(mode="primary", turn_state="ready", session_revision=0))
        if request.url.path == "/api/chat":
            return stream(START, dict(type="error", code="AGENT_DELIVERY_REFUSED"), DONE)
        return httpx.Response(200, json=[dict(role="assistant", request_id="id", delivery_status="failed",
                                              error_code="GOAL_DELIVERY_NOT_READY")])

    row = dict(kb_ids=[], question="q", attachment=None)
    session = dict(session_id="s", network_binding=dict(answer_method="intranet", revision=1))
    with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(api), trust_env=False) as client:
        with pytest.raises(runner.Blocked, match="AGENT_DELIVERY_REFUSED"):
            runner.send(client, session, row)
    assert row["history_error"] == "GOAL_DELIVERY_NOT_READY"
    assert set(row["client_timing_ms"]) == {"first_event", "done"}


def test_missing_scope_never_falls_back_to_all():
    def api(request):
        assert request.url.path == "/api/knowledge-bases/accessible"
        return httpx.Response(200, json={"knowledge_bases": [{"kb_id": "pdf", "active_release_id": "r"}]})

    cases = {c["case_id"]: c for c in map(json.loads, runner.CASES.read_text(encoding="utf-8").splitlines())}
    with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(api), trust_env=False) as client:
        result, = runner.execute(client, "intranet", {}, cases["X08"], cases, 1)
    assert result["status"] == "运行异常" and "缺少指定知识库" in result["notes"]
    assert "PP" in result["notes"] and "pdf" not in result["notes"]
    assert result["delivery_outcome"] == "知识库预检未通过，未发题"


def test_leaked_answer_is_flagged_and_not_saved(monkeypatch):
    def fake_send(client, session, row):
        text = "S07 S08 S09 210万元 205万元" if row["step"] == "F01" else "S09 金额为110万元"
        row.update(session_id=row["step"], stream_answer=text, answer=text, history_citations=[{"citation_id": "c"}],
                   task={"status": "completed"})

    cases = {c["case_id"]: c for c in map(json.loads, runner.CASES.read_text(encoding="utf-8").splitlines())}
    monkeypatch.setattr(runner, "fresh_preference", lambda *_: {"expected_availability_revision": "v"})
    monkeypatch.setattr(runner, "new_session", lambda client, pref, title: {"session_id": title})
    monkeypatch.setattr(runner, "send", fake_send)
    setup, row = runner.execute(None, "intranet", {}, cases["F04"], cases, 1)
    assert setup["status"] == "初筛符合"
    assert "疑似跨会话泄漏" in row["notes"]
    assert "answer" not in row and "history_citations" not in row and "stream_answer" not in row


def test_execution_receipt_confirms_citations_without_inventing_router_selection():
    row = dict(session_id="s", request_id="current", run_id="a" * 64)
    refs = [dict(citation_id="c", source_type="chunk", file_id="d")]
    receipt = dict(selected_kb_ids=["pdf"], citations=[dict(citation_id="c", file_id="d", kb_id="pdf")])
    task = dict(**row, status="completed", attempt=1, model_calls=2, file_count=0, knowledge_receipt=receipt)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=task))
    with httpx.Client(base_url="http://127.0.0.1", transport=transport, trust_env=False) as client:
        runner.task_receipt(client, row)
    row.update(step="K01", answer="2023年8月31日全资", stream_answer="", attachment=None,
               expected_kb_ids=["pdf"], history_citations=refs, citations=refs)
    runner.check(row)
    assert "selected_ids" not in row and "kb_id" not in refs[0]
    assert row["source_screen"] == "执行选库与引用库一致（无路由明细）"
    for change in (dict(selected_ids=["PP"]), dict(execution_selected_ids=["PP", "pdf"])):
        assert "实际选库或引用库与用例预期不符" in runner.check(row | change)
    for change in (dict(citation_id="c2"), dict(file_id="other"), dict(kb_id="PP")):
        with pytest.raises(runner.Blocked):
            runner.check(row | dict(history_citations=[refs[0] | change]))
    with pytest.raises(runner.Blocked):
        runner.check(row | dict(citation_bindings=[]))


def test_detail_must_belong_to_same_request():
    row = dict(session_id="s", request_id="current", run_id="a" * 64)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={**row, "request_id": "previous"}))
    with httpx.Client(base_url="http://127.0.0.1", transport=transport, trust_env=False) as client:
        with pytest.raises(runner.Blocked, match="任务详情与聊天请求不一致"):
            runner.task_receipt(client, row)
    assert "task" not in row


def test_attachment_view_citations_survive_empty_legacy_event_and_require_both_rows():
    answer = "环比减少 30 万元（12.5%），E1减少 35 万元。"
    refs = [
        dict(citation_id=f"e{n}", file_id="att", source_type="temporary_attachment",
             source_span=f"table:t:row:{n} | rows:{n}-{n} | chars:0-48")
        for n in (5, 8)
    ]
    view = dict(status="ready", content_hash="hash", citations=refs)
    row = dict(session_id="s", step="F02", attachment="S1", attachment_ref="att", kb_ids=[],
               answer=answer, history_view_hash="hash", task={"status": "completed"})
    runner.receive(stream(START, dict(type="answer_view", view_model=view),
                          dict(type="citations", items=[]), DONE), row)
    row["history_citations"] = runner.attachment_citations(
        {"citations": [], "structured_result": {"answer_view_model": view}}
    )
    assert runner.check(row) == []
    row["history_citations"] = refs[:1]
    assert set(runner.check(row)) == {"未确认 S04 和 S07 两行依据", "流式引用和历史不同"}
    assert "引用不属于本次附件" in runner.check({**row, "attachment_ref": "new"})
    assert "疑似跨会话泄漏，出现了引用" in runner.check(
        {**row, "step": "F04", "attachment": None, "answer": "请重新上传", "history_citations": []}
    )


@pytest.mark.parametrize("step,answer", [
    ("R04", "500米和552米，两个数字不同。"),
    ("X04", "两份报告相差1.52个百分点。"),
])
def test_two_passages_in_one_file_do_not_count_as_two_sources(step, answer):
    row = dict(step=step, task={"status": "completed"}, answer=answer,
               stream_answer="", attachment=None, kb_ids=["pdf"], selected_ids=["pdf"],
               history_citations=[{"file_id": "first", "kb_id": "pdf"}, {"file_id": "first", "kb_id": "pdf"}])
    assert runner.check(row) == ["未确认两份独立文档"]
    row["history_citations"][1]["file_id"] = "second"
    assert runner.check(row) == []


@pytest.mark.parametrize("change", ["recipients", "answer_model_options", "attachment", "race"])
def test_network_change_stops_before_upload_and_preserves_failure(monkeypatch, tmp_path, change):
    paths = []

    def api(request):
        path = request.url.path
        paths.append(path)
        if path == "/readyz":
            return httpx.Response(200, json={"status": "ready"})
        if path in {"/api/auth/login", "/api/auth/logout"}:
            return httpx.Response(200, json={})
        if path == "/api/model-access/v1/availability":
            entry = dict(answer_method="cloud", available=True, recipients=[{"destination_id": "a"}],
                         answer_model_options=[{"model_entry_id": "original", "is_default": True}])
            response = dict(availability_revision="old", methods=[entry])
            if paths.count(path) > 1:
                response["availability_revision"] = "new"
                if change == "recipients":
                    entry["recipients"] = [{"destination_id": "b"}]
                elif change == "answer_model_options":
                    entry["answer_model_options"][0]["model_entry_id"] = "replacement"
                elif change == "attachment":
                    response["attachment_preauthorization"] = {"policy_hash": "changed"}
            return httpx.Response(200, json=response)
        assert path == "/api/sessions" and change == "race"
        pref = json.loads(request.content)["network_preference"]
        assert pref["expected_availability_revision"] == "new"
        assert pref["answer_model_entry_id"] == "original"
        return httpx.Response(409, json={"detail": {"code": "network_availability_changed"}})

    monkeypatch.setenv("RAG_TEST_USERNAME", "test")
    monkeypatch.setenv("RAG_TEST_PASSWORD", "offline")
    monkeypatch.setattr(runner, "OUTPUT", tmp_path)
    monkeypatch.setattr(runtime_identity, "verify_local_source", lambda port: {"pid": 1, "checked_modules": 2})
    monkeypatch.setattr(runner, "direct_client", lambda port: httpx.Client(
        base_url=f"http://127.0.0.1:{port}", transport=httpx.MockTransport(api), trust_env=False,
    ))
    monkeypatch.setattr(sys, "argv", ["runner", "--run", "--method", "cloud", "--cases", "A01,A02"])
    with pytest.raises(runner.Blocked, match="停止后续发题"):
        runner.main()
    assert paths[-1] == "/api/auth/logout"
    assert paths.count("/api/sessions") == int(change == "race")
    folder = next(tmp_path.iterdir())
    row = json.loads((folder / "results.jsonl").read_text(encoding="utf8"))
    assert row["step"] == "A01" and row["stop_batch"]
    assert row["delivery_outcome"] == "会话准备未完成，未发题"
    assert (folder / "review.xlsx").exists()


def test_unavailable_intranet_explains_reason_without_cloud_fallback():
    def api(request):
        assert request.url.path == "/api/model-access/v1/availability"
        return httpx.Response(200, json=dict(default_answer_method="cloud", methods=[
            dict(answer_method="cloud", available=True),
            dict(answer_method="intranet", available=False, reason_code="purpose_model_unavailable"),
        ]))

    with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(api), trust_env=False) as client:
        with pytest.raises(runner.Blocked, match="purpose_model_unavailable.*用途绑定.*不会自动切换"):
            runner.model_preference(client, "intranet")


def test_failed_turn_with_user_only_keeps_server_error_and_no_answer():
    calls = []

    def api(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/memory-capability"):
            return httpx.Response(200, json=dict(mode="primary", turn_state="ready", session_revision=0))
        if request.url.path == "/api/chat":
            response = stream(START, dict(type="error", code="ValueError", message="not for the log"), DONE)
            response.headers["X-Agent-Run-ID"] = "c" * 64
            return response
        if request.url.path.startswith("/api/chat/agent-runs/"):
            return httpx.Response(200, json=dict(run_id="c" * 64, request_id="id", session_id="s",
                                                  status="failed", attempt=1, model_calls=4, file_count=0,
                                                  error="ValueError", supervisor_state={"delivery_status": "pending"}))
        assert request.url.path.endswith("/messages")
        return httpx.Response(200, json=[
            dict(role="assistant", request_id="other", content="unrelated"),
            dict(role="user", request_id="id", delivery_status="failed", error_code="ValueError"),
        ])

    row = dict(expected_kb_ids=["pdf"], question="Q", attachment=None)
    session = dict(session_id="s", network_binding=dict(answer_method="intranet", revision=1))
    with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(api), trust_env=False) as client:
        with pytest.raises(runner.Blocked, match="ValueError.*未保存回答"):
            runner.send(client, session, row)
    assert row["history_role"] == "user" and row["delivery"] == "failed"
    assert row["error"] == row["history_error"] == row["task"]["error"] == "ValueError"
    assert row["stage"] == "刷新历史" and "answer" not in row
    assert calls.count("/api/chat") == 1 and "not for the log" not in str(row)


@pytest.mark.parametrize(("messages", "reason"), [
    ([], "缺少"),
    ([dict(role="assistant", request_id="id")] * 2, "不唯一"),
    ([dict(role="assistant", request_id="id", session_id="wrong")], "会话编号"),
])
def test_history_requires_unique_same_session_reply(messages, reason):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=messages))
    with httpx.Client(base_url="http://127.0.0.1", transport=transport, trust_env=False) as client:
        with pytest.raises(runner.Blocked, match=reason):
            runner.history(client, "s", "id")


@pytest.mark.parametrize(("turn", "reason"), [
    ({"prior_revision": 2}, "未发送追问"),
    ({"fresh_session": True}, "新会话非空"),
])
def test_stale_or_nonempty_control_session_is_not_used(turn, reason):
    def api(request):
        assert request.url.path.endswith("/memory-capability")
        return httpx.Response(200, json=dict(mode="primary", turn_state="ready", session_revision=2))

    session = dict(session_id="s", network_binding=dict(answer_method="intranet", revision=1))
    with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(api), trust_env=False) as client:
        with pytest.raises(runner.Blocked, match=reason):
            runner.send(client, session, turn)


def test_composite_retrieval_preserves_wrong_selection_even_when_last_event_is_correct():
    def retrieval(kb):
        return dict(type="retrieval", resource_selection={
            "selected_resources": [{"resource_id": kb}], "searched_resource_ids": [kb],
            "hit_resource_ids": [kb], "hard_scope_applied": False,
        })

    row = dict(session_id="s", step="K01", task={"status": "completed"}, answer="2023年8月31日全资",
               attachment=None, expected_kb_ids=["pdf"], history_citations=[{"kb_id": "pdf"}])
    runner.receive(stream(START, retrieval("PP"), retrieval("pdf"), DONE), row)
    assert row["selected_ids"] == row["searched_ids"] == row["hit_ids"] == ["PP", "pdf"]
    assert "实际选库或引用库与用例预期不符" in runner.check(row)
    assert "实际选库或引用库与用例预期不符" in runner.check(
        {**row, "selected_ids": ["pdf"], "searched_ids": ["pdf"], "hit_ids": ["pdf"],
         "history_citations": [{"kb_id": "PP"}]}
    )


def test_route_and_context_reasons_visible_without_rewritten_query():
    row = dict(session_id="s", step="K02.2", task={"status": "completed"}, answer="2023年8月31日",
               attachment=None, expected_kb_ids=["pdf"], history_citations=[])
    runner.receive(stream(
        START, dict(type="context", dialogue_act="new_question", inherits_previous_turn=False,
                    standalone_query="must not be logged"),
        dict(type="route", route="clarify", flags=dict(retrieval_skipped=True,
             route_plan_disposition="clarify", reason_codes=["ROUTE_PLAN_CLARIFY"])), DONE,
    ), row)
    assert row["route_reasons"] == ["ROUTE_PLAN_CLARIFY"] and "must not be logged" not in str(row)
    assert {"路由跳过检索", "追问未继承上一轮上下文", "缺历史引用"} <= set(runner.check(row))


def test_named_source_controls_are_separate_and_cannot_run(monkeypatch, capsys):
    monkeypatch.setattr(runner, "direct_client", lambda *_: pytest.fail("network attempted"))
    original = runner.CASES.read_bytes()
    argv = ["runner", "--named-source-controls", "all"]
    monkeypatch.setattr(sys, "argv", argv)
    assert runner.main() == 0
    output = capsys.readouterr().out
    assert output.count("CONTROL-") == 17 and "未发起网络请求" in output
    assert "CONTROL-R04  《试验场地.docx》和《20301201公告.docx》分别说" in output
    assert "CONTROL-X08  对照《设备指南2030(1).docx》和《20301201公告.docx》" in output
    assert "CONTROL-K03  按《样本参数表.xlsx》甲站工作表" in output
    assert "CONTROL-X02  请仅参考《设备指南2030(1).docx》。" in output
    comparison = next(line for line in output.splitlines() if line.startswith("CONTROL-X04 "))
    assert comparison.count("《") == comparison.count(".pdf》") == 2
    assert "《20301201公告》" not in output
    assert "测试预期" not in output and "测试排除项" not in output
    for args in (argv + ["--run"], argv + ["--plan"], ["runner", "--named-source-controls", "A01"]):
        monkeypatch.setattr(sys, "argv", args)
        with pytest.raises(SystemExit):
            runner.main()
    assert runner.CASES.read_bytes() == original


def test_unreviewed_workbook_cannot_supply_control_questions(monkeypatch, tmp_path):
    cases = tmp_path / "cases.jsonl"
    cases.with_suffix(".xlsx").write_bytes(b"unreviewed")
    monkeypatch.setattr(runner, "CASES", cases)
    runner.baseline_documents.cache_clear()
    try:
        with pytest.raises(runner.Blocked, match="校验失败"):
            runner.print_controls(["K01"], {})
    finally:
        runner.baseline_documents.cache_clear()


def test_baseline_citation_match_is_not_runtime_source_proof():
    doc = runner.baseline_documents()["D01"]
    citation = {"file_id": doc["file_id"], "file_name": doc["name"]}
    row = dict(releases={doc["kb"]: doc["release"]}, history_citations=[
        citation, dict(citation, file_id="unrelated"), dict(citation, content_hash="wrong"),
        dict(citation, kb_id="other"), dict(citation, file_name="wrong"),
    ])
    assert runner.baseline_citation_refs(row) == ["D01", "未知", "未知", "未知", "未知"]
    assert "selected_ids" not in row and "delivered_kb_ids" not in row
    row["releases"][doc["kb"]] = "newer"
    assert runner.baseline_citation_refs(row) == ["未知"] * 5


@pytest.mark.parametrize("answer,signal", [
    ("该公司于2023年8月31日设立，是全资子公司。", "命中"),
    ("尚不明确。", "未命中"),
])
def test_goal_stream_has_answer_signal_even_when_kb_bindings_are_not_projected(answer, signal):
    # The actual goal producer reports counts, and CitationItem has no kb_id.
    refs = [dict(citation_id="e1", file_id="f", source_type="chunk", source_span="p2")]
    row = dict(step="K01", session_id="s", task={"status": "completed"}, answer=answer,
               delivery="complete", attachment=None, expected_kb_ids=["pdf"], history_citations=refs)
    runner.receive(stream(
        START, dict(type="route", route="doc", flags={"answer_view_expected": True}),
        dict(type="retrieval", planner="goal_execution_plan.v1", vector_hits=1),
        dict(type="answer_delta", content=answer), dict(type="citations", items=refs),
        dict(type="task_progress", progress={"status": "completed"}), DONE,
    ), row)
    issues = runner.check(row)
    assert "未取得实际选库记录" in issues and "未确认全部引用的知识库归属" in issues
    assert row["keyword_screen"] == signal and row["source_screen"] == "未确认"
    assert bool([i for i in issues if i.startswith("未匹配")]) == (signal == "未命中")


@pytest.mark.parametrize("code,task_status,history_code,label", [
    ("AGENT_DELIVERY_REFUSED", "refused", "GOAL_EVIDENCE_INSUFFICIENT", "证据不足拒绝"),
    ("AGENT_DELIVERY_NOT_COMPLETED", "failed", None, "交付未完成"),
    ("AGENT_DELIVERY_REFUSED", "failed", "GOAL_EVIDENCE_INSUFFICIENT", "运行异常"),
    ("ValueError", "pending", "ValueError", "运行异常"),
])
def test_refused_or_incomplete_streams_never_count_as_answers(code, task_status, history_code, label):
    row = dict(step="K05", status="运行异常", stream_answer="不能确认", delivery="failed",
               error=code, history_error=history_code, task=dict(status="failed", delivery_status=task_status))
    assert runner.delivery_outcome(row) == label
    assert "answer" not in row and "keyword_screen" not in row


def test_completed_clarification_is_not_an_evidence_refusal():
    row = dict(status="需复核", delivery="complete", task={"status": "completed"},
               route="clarify", route_disposition="clarify")
    assert runner.delivery_outcome(row) == "已交付澄清"
    row["task"]["delivery_status"] = "limited"
    assert runner.delivery_outcome(row) == "已交付澄清"
    assert runner.delivery_outcome({**row, "answer_status": "partial"}) == "部分交付"
