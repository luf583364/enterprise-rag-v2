"""Exact synthetic inputs for the three-batch system acceptance, without external I/O."""

from collections import Counter
import csv
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from openpyxl import load_workbook

from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
from app.domain.context.chat_attachment import ChatAttachmentRejected
from app.infrastructure.ocr.factory import build_parser_router
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.core.config import get_settings
from app.tests.test_chat_attachment_catalog_v1 import rig


ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / "docs/reports/2026-11-10-system-acceptance-kit"
MIMES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
}


def prompt(case_id):
    with (KIT / "test-cases.csv").open(encoding="utf-8-sig", newline="") as handle:
        return next(row["steps_or_questions"] for row in csv.DictReader(handle) if row["id"] == case_id)


@pytest.fixture
def upload(tmp_path, record_property):
    store = FileChatAttachmentStore(tmp_path / "attachments")
    service = ChatAttachmentService(store=store, parser_router=build_parser_router(get_settings()))
    scope = {"actor_id": "acceptance-a", "session_id": "kit-session"}

    def read(name):
        path = KIT / "inputs" / name
        data = path.read_bytes()
        record_property(name + "_sha256", sha256(data).hexdigest())
        record_property("session_id", scope["session_id"])
        record = service.upload(file_name=name, content_type=MIMES[path.suffix], data=data, **scope)
        record_property("attachment_ref", record.attachment_ref)
        _, stored_original = store.read_owned_original(record.attachment_ref, **scope)
        assert stored_original == data
        _, raw = store.read_owned_analysis_manifest(record.attachment_ref, **scope)
        manifest = AttachmentAnalysisManifestV1.model_validate_json(raw)
        assert manifest.attachment_ref == record.attachment_ref
        record_property("derived_manifest_hash", manifest.manifest_hash)
        return manifest

    return read, store, scope


@pytest.mark.parametrize("case_id", ["A01", "A02", "A04", "A08"])
def test_batch1_exact_attachment_evidence(upload, record_property, case_id):
    read, _, _ = upload
    if case_id in {"A01", "A02"}:
        manifest = read("inspection.docx")
        lines = [segment.text for segment in manifest.segments if segment.text.startswith("问题I")]
        record_property("inspection_lines", json.dumps(lines, ensure_ascii=False))
        assert len(lines) == 5
        assert [line[2:5] for line in lines] == [f"I{i:02}" for i in range(1, 6)]
        assert [line[2:5] for line in lines if "状态：已完成" in line] == ["I01"]
        assert all(term in lines[1] for term in ("11月12日", "测试负责人乙", "未完成"))
        assert all(term in lines[2] for term in ("11月13日", "负责人未登记"))
        assert "尚未收到补正记录" in lines[3] and "待复核" in lines[4]
    elif case_id == "A04":
        current, archived = (read(name) for name in ("policy-current.docx", "policy-archived.docx"))
        record_property("manifests", f"{current.manifest_id};{archived.manifest_id}")
        active = "\n".join(seg.text for seg in current.segments)
        old = "\n".join(seg.text for seg in archived.segments)
        assert "2026年10月1日" in active and "8小时" in active and "12小时" in active
        assert "2026年9月30日" in old and "6小时" in old and "8小时" in old
        assert "测试甲厂" in active and "测试甲厂" in old
    else:
        manifest = read("long-manual.pdf")
        text = {page: "\n".join(s.text for s in manifest.segments if s.locator.page == page)
                for page in (2, 19, 39, 40)}
        record_property("page_excerpts", json.dumps(text, ensure_ascii=False))
        assert not manifest.source_truncated and max(s.locator.page or 0 for s in manifest.segments) == 40
        assert "7.5" in text[2]
        assert "R17" in text[39] and "未登记" in text[39]
        assert "没有记载补发完成" in text[40]


@pytest.mark.parametrize("case_id,name,code", [
    ("A03", "policy-scan.pdf", "ATTACHMENT_PARSE_FAILED"),
    ("A05", "empty.docx", "ATTACHMENT_TEXT_EMPTY"),
    ("A06", "broken.pdf", "ATTACHMENT_PARSE_FAILED"),
])
def test_batch1_rejected_upload_has_no_ready_attachment(upload, record_property, case_id, name, code):
    read, store, scope = upload
    with pytest.raises(ChatAttachmentRejected) as caught:
        read(name)
    record_property("rejection", f"{caught.value.code};{type(caught.value.__cause__).__name__}")
    assert caught.value.code == code
    assert store.list_owned(**scope) == []
    if case_id == "A03":
        assert type(caught.value.__cause__).__name__ == "NeedsOcrError"


@pytest.mark.parametrize("case_id,name,code", [
    ("A05", "empty.docx", "ATTACHMENT_TEXT_EMPTY"),
    ("A06", "broken.pdf", "ATTACHMENT_PARSE_FAILED"),
])
def test_batch1_failed_original_job_is_terminal(rig, record_property, case_id, name, code):
    from app.application.conversation.chat_attachment_job_service import ChatAttachmentJobService
    from app.infrastructure.persistence.sqlite_chat_attachment_job_store import SqliteChatAttachmentJobStore
    from app.tests.test_attachment_original_jobs import allowed_scope
    from app.tests.test_network_policy import state

    scope = {"actor_id": "a", "session_id": "a1"}
    service = ChatAttachmentService(store=rig.store, parser_router=build_parser_router(get_settings()))
    path = KIT / "inputs" / name
    original = service.save_original(file_name=name, content_type=MIMES[path.suffix], data=path.read_bytes(), **scope)
    network = state()[0].context.model_copy(update={"actor_id": "a", "conversation_session_id": "a1"})
    store = SqliteChatAttachmentJobStore(rig.sessions, catalog_required=True)
    jobs = ChatAttachmentJobService(store=store, attachments=service)
    job, _ = jobs.create_original_job(original.attachment_ref, client_correlation_id=case_id, network_context=network, **scope)
    jobs.process_job(job.job_id, model_scope=allowed_scope, **scope)
    result = store.get_owned(job.job_id, **scope)
    record_property("job", f"{result.job_id};{result.status};{result.error_code}")
    assert result.status == "failed" and result.error_code == code
    assert rig.store.list_owned(**scope) == []
    assert rig.catalog.get(original.attachment_ref, "a").state == "uploaded"


def test_batch1_O01_O02_clean_workbook_raw_rows_and_oracle(upload, record_property):
    read, _, _ = upload
    manifest = read("orders-clean.xlsx")
    from app.infrastructure.office_table_files import TableArea, read_xlsx_table

    data = (KIT / "inputs/orders-clean.xlsx").read_bytes()
    parsed = read_xlsx_table(data, source_ref=manifest.attachment_ref, sheet="orders",
                             area=TableArea(1, 2, 14, 1, 6))
    rows = [row.values for row in parsed.table.rows if "2025-04-01" <= row.values["order_date"] < "2025-07-01"]
    actual = [
        (month, len(group), sum(r["quantity_t"] for r in group), sum(r["amount_cny"] for r in group))
        for month in ("2025-04", "2025-05", "2025-06")
        for group in [[r for r in rows if r["order_date"].startswith(month)]]
    ]
    record_property("parsed_workbook_oracle", json.dumps(actual))
    assert actual == [("2025-04", 3, 30, 3000), ("2025-05", 2, 20, 2000), ("2025-06", 1, 10, 1000)]
    assert tuple(map(sum, zip(*(item[1:] for item in actual)))) == (6, 60, 6000)
    zero = [r for r in rows if r["quantity_t"] == r["amount_cny"] == 0]
    assert len(zero) == 1 and zero[0]["order_date"] == "2025-04-30"
    assert any("2025-04-30" in s.text and s.locator.sheet_name == "orders" for s in manifest.segments)


def test_batch1_O05_dirty_workbook_preserves_source_cells(upload, record_property):
    read, _, _ = upload
    manifest = read("orders-dirty.xlsx")
    from app.infrastructure.office_table_files import TableArea, read_xlsx_table

    data = (KIT / "inputs/orders-dirty.xlsx").read_bytes()
    selected = read_xlsx_table(data, source_ref=manifest.attachment_ref, sheet="待核对",
                               area=TableArea(1, 2, 8, 1, 4))
    rows = [r.values for r in selected.table.rows]
    record_property("original_rows", json.dumps(rows, ensure_ascii=False))
    assert Counter(row["记录号"] for row in rows)["D01"] == 2
    assert rows[2]["数量原文"] is None and rows[3]["数量原文"] == "1,200"
    assert rows[4]["数量原文"] == "2t"
    assert {"t", "kg"} <= {row["单位原文"] for row in rows}
    assert any(isinstance(row["数量原文"], int) and row["数量原文"] < 0 for row in rows)


def test_batch1_O06_formula_source_survives_chat_attachment_parser(upload, record_property):
    read, _, _ = upload
    manifest = read("orders-dirty.xlsx")
    data = (KIT / "inputs/orders-dirty.xlsx").read_bytes()
    with BytesIO(data) as stream:
        book = load_workbook(stream, data_only=False)
        formula, literal = (book["公式与文本"][cell] for cell in ("B2", "B3"))
        assert (formula.value, formula.data_type, literal.value, literal.data_type) == ("=SUM(1,2)", "f", "=1+1", "s")
        book.close()
    contents = "\n".join(s.text for s in manifest.segments if s.locator.sheet_name == "公式与文本")
    record_property("chat_manifest_formula_sheet", contents)
    from app.infrastructure.office_table_files import TableArea, read_xlsx_table
    exact = read_xlsx_table(data, source_ref=manifest.attachment_ref, sheet="公式与文本",
                            area=TableArea(1, 2, 3, 1, 2), preserve_formulas=True)
    assert exact.formula_cells == {(2, "内容")}
    assert [row.values["内容"] for row in exact.table.rows] == ["=SUM(1,2)", "=1+1"]
    assert "=1+1" in contents
    assert "=SUM(1,2)" in contents, "B2 formula expression is absent from the chat attachment manifest"


@pytest.mark.parametrize("case_id,response", [
    ("R01", "我可以协助查找获准资料、解答问题和整理工作内容。"),
    ("R02", "你想查2025年第二季度订单数，按月展示，不生成文件。"),
])
def test_batch1_chat_stream_exact_questions(monkeypatch, record_property, case_id, response):
    from app.application.execution.goal_execution_resolver import GoalExecutionResolver
    from app.schemas.chat import ChatRequest
    from app.schemas.events import ErrorEvent, RouteEvent
    from app.tests.test_route_plan_cutover import _collect, _answer_text, _FixedRoutePlanService, _enable_shared_context
    from app.tests.test_semantic_task_context import Generator, proposal, runtime

    _enable_shared_context(monkeypatch)
    query = prompt(case_id)
    service, _, _, _, envelope, packet = runtime(
        query, operational=True, tasks=[proposal(query, "conversation.social_reply")]
    )
    planned = service.plan(packet=packet, envelope=envelope)
    retrieval, database, business = (Mock() for _ in range(3))
    model = Generator([response])
    events = _collect(ChatRequest(message=query), query_envelope=envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_execution_resolver=GoalExecutionResolver(service._validator, clock=service._clock),
        answer_service=retrieval, db_service=database, business_service=business, generator=model)
    record_property(case_id, json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False))
    assert not any(isinstance(event, ErrorEvent) or event.type == "agent_files" for event in events)
    assert next(event.route for event in events if isinstance(event, RouteEvent)) == "chat"
    assert _answer_text(events) == response
    assert not retrieval.mock_calls and not database.mock_calls and not business.mock_calls


def test_batch1_R06_order_request_without_number_has_no_database_io(record_property):
    from app.application.conversation.chat_service import _db_answer_text
    from app.tests.test_db_unregistered_query import _service, _order_catalog_item

    service, executor, sink = _service(_order_catalog_item())
    result = service.query(prompt("R06"), request_id="kit-r06")
    record_property("actual", _db_answer_text(result))
    assert executor.calls == 0
    assert result.warnings == ["no_db_slots"] and sink.records[0].reason == "no_db_slots"
    assert "提供订单号" in _db_answer_text(result)


def test_batch1_R03_missing_referent_is_clarified(record_property):
    from app.application.conversation.chat_service import run_chat_stream
    from app.domain.context.agent import ConversationQueryAgent
    from app.schemas.chat import ChatRequest
    from app.tests.test_route_plan_cutover import _collect
    from app.schemas.events import RouteEvent

    query = prompt("R03")
    plan = ConversationQueryAgent().plan(query, [], [])
    record_property("query_plan", plan.model_dump_json())
    retrieval, database, business = (Mock() for _ in range(3))
    events = _collect(ChatRequest(message=query), answer_service=retrieval, db_service=database,
                      business_service=business, query_plan_override=plan)
    record_property("sse", json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False))
    assert not retrieval.mock_calls and not database.mock_calls and not business.mock_calls
    assert next(event.route for event in events if isinstance(event, RouteEvent)) == "clarify"


def test_batch1_O03_artifact_boundary_with_independent_aggregate(tmp_path, monkeypatch, record_property):
    """Exercise the actual export/download seam; the aggregate is supplied by the verifier."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import bounded_agent
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.tests.test_bounded_chat_agent import request, setup

    chat = request().model_copy(update={"message": prompt("O03")})
    store, run = setup(tmp_path, chat)
    agent = BoundedChatAgent(store=store, run_id=run, guard=lambda: [], query=None,
                             read_sources=lambda: (), bind_sources=lambda _: None)
    columns = ["月份", "订单数", "数量（吨）", "金额（元）"]
    source_data = (KIT / "inputs/orders-clean.csv").read_text(encoding="utf-8-sig")
    source_rows = list(csv.DictReader(source_data.splitlines()))
    rows = []
    for month in ("2025-04", "2025-05", "2025-06"):
        group = [row for row in source_rows if row["order_date"].startswith(month)]
        rows.append([month, len(group), sum(int(r["quantity_t"]) for r in group), sum(int(r["amount_cny"]) for r in group)])
    rows.append(["合计", *map(sum, zip(*(row[1:] for row in rows)))])
    exported = agent.export("kit-o03", "二季度月汇总", columns, rows)
    state = store.read(run)
    artifact_id = exported["artifact_id"]
    app = FastAPI()
    app.include_router(bounded_agent.router)
    app.dependency_overrides[bounded_agent.router.dependencies[0].dependency] = lambda: None
    app.dependency_overrides[bounded_agent.require_authenticated] = lambda: "fixture-owner"
    monkeypatch.setattr(bounded_agent, "owned", lambda selected, principal: (store, None, state))
    with TestClient(app) as client:
        resp = client.get(str(app.url_path_for("download", run_id=run, artifact_id=artifact_id)))
    assert resp.status_code == 200
    assert sha256(resp.content).hexdigest() == exported["sha256"]
    downloaded = tmp_path / "o03-downloaded.xlsx"
    downloaded.write_bytes(resp.content)
    book = load_workbook(downloaded, read_only=True)
    try:
        assert list(book["二季度月汇总"].values) == [
            tuple(columns), ("2025-04", 3, 30, 3000), ("2025-05", 2, 20, 2000),
            ("2025-06", 1, 10, 1000), ("合计", 6, 60, 6000),
        ]
    finally:
        book.close()
    record_property("run_id", run)
    record_property("artifact", str(downloaded))
    record_property("artifact_sha256", sha256(resp.content).hexdigest())


def steps(case_id):
    return [line[1:] for line in prompt(case_id).splitlines()]


@pytest.mark.parametrize("case_id", ["M01", "M02", "M03", "M04"])
def test_batch2_exact_context_rewrite(case_id, record_property):
    from app.domain.agent_run.models import AgentRunEnvelope
    from app.domain.context.tool import ConversationContextTool
    from app.schemas.chat import ChatTurn

    sequence = steps(case_id)
    history = [ChatTurn(role="user", content=sequence[0])]
    if case_id == "M04":
        for _ in range(8):
            history += [ChatTurn(role="user", content="你好。"), ChatTurn(role="assistant", content="你好。")]
        sequence = [sequence[0], sequence[-1]]
    tool = ConversationContextTool(memory_config={"max_effective_turns": 2})
    plans = []
    for message in sequence[1:]:
        packet = tool.build_packet(full_history=history, envelope=AgentRunEnvelope(
            raw_query=message, workspace_mode="auto", request_id=f"kit-{case_id}", session_id="kit-memory"))
        plans.append(packet)
        history.append(ChatTurn(role="user", content=message))
        record_property("context", json.dumps(dict(
            raw=message, effective=packet.effective_query, action=packet.query_plan.action,
            selected=packet.selected_count, reason=packet.relevance_reason, historical=len(history)-1),
            ensure_ascii=False))
    final = plans[-1]
    if case_id == "M03":
        assert final.query_plan.action == "clarify"
    elif case_id == "M02":
        assert plans[0].query_plan.action == "rewrite"
        assert "按月" in plans[0].effective_query and "公司" in plans[0].effective_query
        assert final.query_plan.action == "rewrite"
        assert "按月" not in final.effective_query and "公司" in final.effective_query
        assert all(term in final.effective_query for term in ("2025年第二季度", "订单数", "不生成文件"))
    elif case_id == "M04" and final.query_plan.action == "clarify":
        assert final.query_plan.effective_query is None
    else:
        assert final.query_plan.action == "rewrite"
        assert all(term in final.effective_query for term in ("2025年第二季度", "订单数", "按月", "不生成文件"))
        assert "2024年" not in final.effective_query


def test_batch2_M06_M08_isolated_owned_sessions(tmp_path, monkeypatch, record_property):
    from app.application.conversation.server_memory_service import ServerMemoryService
    from app.core.config import Settings
    from app.schemas.chat import ChatRequest
    from app.tests.test_server_memory_primary import _enable_memory_flags, _service

    _enable_memory_flags(monkeypatch)
    sessions = _service(tmp_path)
    for session in ("case-A", "case-B"):
        sessions.create_session(session_type="dialogue", title=session, session_id=session)
    memory = ServerMemoryService(sessions, Settings(server_session_memory_mode="primary", _env_file=None))
    store = FileChatAttachmentStore(tmp_path / "files")
    service = ChatAttachmentService(store=store, parser_router=build_parser_router(get_settings()))
    source = service.upload(actor_id="actor-a", session_id="case-A", file_name="private-note.docx",
                            content_type=MIMES[".docx"], data=(KIT / "inputs/private-note.docx").read_bytes())
    first = memory.prepare(ChatRequest(session_id="case-A", client_correlation_id="kit-m06-a",
        expected_session_revision=0, message="分析私有资料。这次只看表格，不生成文件。", attachment_refs=[source.attachment_ref]))
    sessions.complete_turn("case-A", correlation_id=first.correlation_id, content="预算为7319。",
                           request_id="kit-m06-a", expected_revision=first.user_revision, citations=None)
    second = memory.prepare(ChatRequest(session_id="case-B", client_correlation_id="kit-m06-b",
        expected_session_revision=0, message="刚才那份文件的项目预算是多少？"))
    assert not second.history_messages and not second.request.history and not second.inherited_attachment_refs
    assert not second.request.attachment_refs and not store.list_owned(actor_id="actor-a", session_id="case-B")
    sessions.complete_turn("case-B", correlation_id=second.correlation_id, content="请先选择文件。",
                           request_id="kit-m06-b", expected_revision=second.user_revision, citations=None)
    third = memory.prepare(ChatRequest(session_id="case-B", client_correlation_id="kit-m08-b",
        expected_session_revision=2, message="请把这条合成项目清单生成Excel。"))
    assert "不生成文件" not in third.request.model_dump_json()
    assert "7319" not in third.request.model_dump_json()
    record_property("session_id", "case-A;case-B")
    record_property("request_id", "kit-m06-a;kit-m06-b;kit-m08-b")


@pytest.fixture
def o03_download():
    configured = os.environ.get("SYSTEM_ACCEPTANCE_O03_DOWNLOAD")
    if configured:
        paths = [Path(configured)]
    else:
        work = ROOT / ".tmp/verification/system-functional-20261110/batch-1-recheck"
        paths = list(work.glob("*/o03-downloaded.xlsx"))
    if len(paths) != 1 or not paths[0].is_file():
        pytest.skip("O03 controlled download prerequisite is missing or ambiguous")
    return paths[0]


def test_batch2_O04_exact_download_fixture_copy(tmp_path, record_property, o03_download):
    from app.infrastructure.office_workbook_copy_check import CopyCellChange, apply_workbook_copy

    original = o03_download.read_bytes()
    old_hash = sha256(original).hexdigest()
    out, proof = apply_workbook_copy(original, original_sha256=old_hash, changes=(
        CopyCellChange("二季度月汇总", "D1", "金额（元）", "销售额（元）"),
    ))
    before = load_workbook(BytesIO(original), read_only=True)
    after = load_workbook(BytesIO(out), read_only=True)
    assert before.sheetnames == after.sheetnames
    for sheet in before.sheetnames:
        old = [list(row) for row in before[sheet].values]
        if sheet == "二季度月汇总":
            old[0][3] = "销售额（元）"
        assert [list(row) for row in after[sheet].values] == old
    before.close()
    after.close()
    with pytest.raises(ValueError, match="copy_original_version_changed"):
        apply_workbook_copy(original, original_sha256="0" * 64, changes=())
    artifact = tmp_path / "o04-copy.xlsx"
    artifact.write_bytes(out)
    record_property("original_artifact_sha256", old_hash)
    record_property("artifact_sha256", sha256(out).hexdigest())
    record_property("artifact", str(artifact))
    record_property("copy_proof", json.dumps(proof, ensure_ascii=False))


@pytest.mark.anyio
async def test_batch2_C02_exact_attachment_success_query_failure(upload, tmp_path, record_property):
    from app.domain.agent_run.attachment_read import AttachmentReadSource
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    from app.tests.test_bounded_chat_agent import run_agent, request
    from app.tests.test_bounded_request_time import envelope

    read, _, _ = upload
    manifest = read("inspection.docx")
    ref = manifest.attachment_ref
    raw = (KIT / "inputs/inspection.docx").read_bytes()
    source = AttachmentReadSource(manifest, "kit-version-1", sha256(raw).hexdigest(), raw)
    findings = [segment.text for segment in manifest.segments if segment.text.startswith("问题I")]
    calls, verified = [], []

    async def query(rule, start, end):
        calls.append((rule, start, end))
        raise RuntimeError("SYNTHETIC_DATABASE_UNAVAILABLE")

    async def verifier(_request, *, attachment_analysis_draft, **_):
        actual = [claim.document.body for claim in attachment_analysis_draft.claims]
        assert actual == findings
        assert all(claim.source_chunk_ids for claim in attachment_analysis_draft.claims)
        verified.extend(actual)
        yield AnswerDeltaEvent(content="\n".join(actual))
        yield DoneEvent(request_id="kit-C02", latency_ms=1)

    draft = {"claims": [{"source_refs": [ref], "document": {"slot": "finding", "body": line}}
                        for line in findings]}
    turns = [
        ("read_attachment", {"attachment_ref": ref}),
        ("fixed_monthly_query", {"rule_id": "sales_order_count", "period_start": "2025-04-01",
                                 "period_end_exclusive": "2025-07-01", "excel": False}),
        ("submit_attachment_analysis", {"draft": draft}),
    ]
    req = request(attachment_refs=[ref]).model_copy(update={
        "message": prompt("C01"), "execution_progress_version": "execution-task-progress.v2",
    })
    state, _, events, _ = await run_agent(tmp_path, turns, chat_request=req, read_manifest=lambda _: source,
        query=query, delegate=verifier, query_envelope=envelope(), request_id_override="kit-C02",
        guard=lambda: [{"rule_id": "sales_order_count", "display_name": "订单数", "metric_id": "sales_order_count"}])
    record_property("run_id", state["run_id"])
    record_property("request_id", "kit-C02")
    record_property("session_id", req.session_id)
    record_property("actual_tool_calls", json.dumps(calls))
    record_property("events", json.dumps([e.model_dump(mode="json") for e in events], ensure_ascii=False))
    assert calls == [("sales_order_count", "2025-04-01", "2025-07-01")]
    assert verified == findings
    text = "".join(event.content for event in events if event.type == "answer_delta")
    assert all(line in text for line in findings)
    assert state["execution_progress"]["status"] in {"failed", "limited"}
    assert state["files"] == []


def test_batch2_G07_redownload_after_agent_store_reopen(record_property, o03_download):
    from app.application.orchestration.bounded_agent_online import artifact_file
    from app.infrastructure.storage.bounded_agent_runs import AgentRunStore

    path = o03_download
    recovered = AgentRunStore(path.parent / "runs")
    state = recovered.list("owner", "owned-session")[0]
    artifact, stored_path = artifact_file(recovered, state, "kit-o03")
    assert stored_path.read_bytes() == path.read_bytes()
    assert artifact["sha256"] == sha256(path.read_bytes()).hexdigest()
    book = load_workbook(stored_path, read_only=True)
    try:
        assert tuple(book["二季度月汇总"].values)[-1] == ("合计", 6, 60, 6000)
    finally:
        book.close()
    record_property("run_id", state["run_id"])
    record_property("artifact_sha256", artifact["sha256"])
    record_property("artifact", str(path))


@pytest.mark.parametrize("case_id,files", [
    ("K01", ["policy-current.docx"]),
    ("K02", ["policy-current.docx"]),
    ("K03", ["policy-current.docx", "policy-archived.docx"]),
    ("K04", ["policy-current.docx", "policy-other-company.docx"]),
    ("K05", ["policy-current.docx"]),
    ("K06", ["cross-page-table.pdf"]),
    ("K07", ["long-manual.pdf"]),
])
def test_batch3_originals_through_kb_ingestion_and_retrieval(tmp_path, record_property, case_id, files):
    """Actual KB upload/index/search with memory vector storage and mock embedding."""
    from app.api.citations import citation_items_from_evidence
    from app.tests.test_documents_api import _container_with_upload_root, _enable, _post_file_to, app

    container, _ = _container_with_upload_root(tmp_path)
    _enable(container)
    evidence = []
    try:
        for i, name in enumerate(files):
            kb_id = f"kit-kb-{i}"
            container.kb_registry.create(kb_id, "隔离合成知识库")
            file = KIT / "inputs" / name
            raw = file.read_bytes()
            response = _post_file_to(kb_id, name, raw, MIMES[file.suffix])
            record_property(f"{kb_id}_ingest", json.dumps(response.json(), ensure_ascii=False))
            assert response.status_code == 200 and response.json()["status"] == "ready"
            pack = container.retrieval_service.retrieve(prompt(case_id), kb_id, top_k=80)
            citations = citation_items_from_evidence(pack.items)
            record_property("kb_search", json.dumps(dict(
                kb=kb_id, file_sha256=sha256(raw).hexdigest(), query=prompt(case_id),
                items=[{"file": item.file_name, "page": item.page, "body": item.text} for item in pack.items],
                citations=[item.model_dump(mode="json") for item in citations],
            ), ensure_ascii=False))
            assert pack.items and all(item.file_name == name for item in pack.items)
            assert citations and all(item.file_name == name for item in citations)
            evidence.append(pack.items)
    finally:
        app.dependency_overrides.clear()
    texts = ["\n".join(item.text for item in items) for items in evidence]
    if case_id in {"K01", "K02", "K03", "K04", "K05"}:
        assert "第3.1条" in texts[0] and "8小时" in texts[0] and "12小时" in texts[0]
    if case_id == "K02":
        assert all(term in texts[0] for term in ("3个月", "同厂同类", "有效记录", "4小时", "不适用"))
    elif case_id == "K03":
        assert "2026年10月1日" in texts[0] and "2026年9月30日" in texts[1] and "6小时" in texts[1]
    elif case_id == "K04":
        assert "测试甲厂" in texts[0] and "测试乙厂" in texts[1] and "20小时" in texts[1]
    elif case_id == "K05":
        assert "没有规定罚款金额、负责人姓名、电话" in texts[0]
    elif case_id == "K06":
        import re
        rows = re.findall(r"DEMO-([ABC]\d{2})\s*\|[^|]+\|\s*\d+\s*\|\s*\d+\s*\|\s*(\d+)\s*\|", texts[0])
        assert sorted(rows) == [("A01", "24"), ("B02", "18"), ("C03", "17")]
        assert sum(int(quantity) for _, quantity in rows) == 59
        assert "暂停验收" in texts[0].replace("\n", "") and "待核对" in texts[0]
        assert {item.page for item in evidence[0]} == {1, 2}
    elif case_id == "K07":
        excerpts = {page: "\n".join(item.text for item in evidence[0] if item.page == page)
                    for page in (19, 40)}
        assert all(term in excerpts[19] for term in ("45分钟", "15分钟", "外观检查"))
        assert all(term in excerpts[40] for term in ("应收18件", "实收17件", "差异1件"))


def test_batch3_scope_and_source_bytes_when_lexical_query_has_no_hit(tmp_path, record_property):
    from app.tests.test_documents_api import _container_with_upload_root, _enable, _post_file_to, app, COLLECTION

    container, _ = _container_with_upload_root(tmp_path)
    _enable(container)
    indexed = {}
    try:
        for label, name in (("current", "policy-current.docx"), ("archive", "policy-archived.docx"),
                            ("other", "policy-other-company.docx")):
            kb = f"kit-{label}"
            container.kb_registry.create(kb, label)
            file = KIT / "inputs" / name
            result = _post_file_to(kb, name, file.read_bytes(), MIMES[".docx"])
            assert result.status_code == 200 and result.json()["status"] == "ready"
            records = container.vector_store.list_by_file(COLLECTION, result.json()["file_id"], kb_id=kb)
            assert records
            assert not container.vector_store.list_by_file(COLLECTION, result.json()["file_id"], kb_id="other-scope")
            indexed[label] = "\n".join(row.text for row in records)
    finally:
        app.dependency_overrides.clear()
    record_property("indexed_policy_evidence", json.dumps(indexed, ensure_ascii=False))
    assert all(term in indexed["current"] for term in ("3个月", "同厂同类", "有效记录", "4小时", "不适用"))
    assert "2026年9月30日" in indexed["archive"] and "6小时" in indexed["archive"]
    assert "测试乙厂" in indexed["other"] and "20小时" in indexed["other"]
    assert "没有规定罚款金额、负责人姓名、电话" in indexed["current"]


@pytest.mark.anyio
async def test_batch3_G02_independent_sqlite_baseline(tmp_path, record_property):
    import sqlite3
    from app.tests.test_bounded_chat_agent import run_agent, request
    from app.tests.test_bounded_request_time import envelope

    # Independent business snapshot with different totals from the attachment.
    path = tmp_path / "governed-synthetic.db"
    data = ["2025-03-31", "2025-04-01", "2025-04-11", "2025-05-04", "2025-06-02", "2025-06-20",
            "2025-06-30", "2025-07-01"]
    with sqlite3.connect(path) as db:
        db.execute("create table orders (placed_on text not null)")
        db.executemany("insert into orders values (?)", ((date,) for date in data))
    calls = []

    async def query(rule, start, end):
        calls.append((rule, start, end))
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            result = db.execute(
                "select substr(placed_on,1,7) as month,count(*) from orders "
                "where placed_on >= ? and placed_on < ? group by month order by month",
                (start, end),
            ).fetchall()
        return {"columns": ["month", "count"], "rows": [list(row) for row in result],
                "period_start": start, "period_end_exclusive": end}

    query_args = {"rule_id": "sales_order_count", "period_start": "2025-04-01",
                  "period_end_exclusive": "2025-07-01", "excel": True}
    # The clause after the delimiter is the reviewer's independent comparison step.
    chat = request().model_copy(update={"message": prompt("G02").partition("；")[0] + "。"})
    state, _, events, _ = await run_agent(tmp_path, [("fixed_monthly_query", query_args), (None, {})],
        query=query, chat_request=chat, query_envelope=envelope(), request_id_override="kit-G02",
        guard=lambda: [{"rule_id": "sales_order_count", "display_name": "订单数", "metric_id": "sales_order_count"}])
    observed = next(iter(state["operations"].values()))["rows"]
    oracle = [[month, sum(date.startswith(month) for date in data)] for month in ("2025-04", "2025-05", "2025-06")]
    record_property("actual_tool_calls", json.dumps(calls))
    record_property("actual_rows", json.dumps(observed))
    record_property("run_id", state["run_id"])
    record_property("request_id", "kit-G02")
    if state["files"]:
        record_property("artifact_sha256", state["files"][0]["sha256"])
        record_property("unexpected_files", json.dumps(state["files"], ensure_ascii=False))
    assert calls == [("sales_order_count", "2025-04-01", "2025-07-01")]
    assert observed == oracle == [["2025-04", 2], ["2025-05", 1], ["2025-06", 3]]
    assert not state["files"] and not any(event.type in {"error", "agent_files"} for event in events)


@pytest.mark.anyio
async def test_batch3_G08_single_request_timing(tmp_path, record_property):
    from time import perf_counter
    from types import SimpleNamespace
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    from app.tests.test_bounded_chat_agent import Adapter, request, setup

    chat = request().model_copy(update={"message": prompt("R01")})
    store, run = setup(tmp_path, chat)
    agent = BoundedChatAgent(store=store, run_id=run, guard=lambda: [], query=None,
                            read_sources=lambda: (), bind_sources=lambda _: None)
    model = Adapter([(None, {"content": "我可以协助查找和整理获准资料。"})])

    async def legacy(_request, **_):
        yield AnswerDeltaEvent(content="我可以协助查找和整理获准资料。")
        yield DoneEvent(request_id="kit-G08", latency_ms=0)

    start = perf_counter()
    times = {}
    async for event in agent.stream(chat, runtime=SimpleNamespace(resolve=lambda *args: model),
                                    sources=None, legacy=legacy, request_id_override="kit-G08"):
        times.setdefault("first_event_ms", (perf_counter() - start) * 1_000)
        if event.type == "answer_delta":
            times.setdefault("first_answer_ms", (perf_counter() - start) * 1_000)
        if event.type == "error":
            pytest.fail(event.code)
    times["total_ms"] = (perf_counter() - start) * 1_000
    state = store.read(run)
    times.update(model_calls=len(model.inputs), tools=len(state["tool_calls"]),
                 file_count=len(state["files"]), input_tokens=None, output_tokens=None)
    record_property("run_id", run)
    record_property("request_id", "kit-G08")
    record_property("single_request", json.dumps(times))
    assert times["first_event_ms"] <= times["first_answer_ms"] <= times["total_ms"]
    assert times["model_calls"] == 1 and times["tools"] == times["file_count"] == 0
