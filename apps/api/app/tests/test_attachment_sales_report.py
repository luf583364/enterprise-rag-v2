import asyncio
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.domain.context.attachment_analysis import project_attachment_manifest
from app.domain.context.chat_attachment import ChatAttachmentRecord
from app.domain.ingestion.parsers.csv_parser import CsvParser
from app.domain.query_routing.report_work_intent import (
    AttachmentSalesQuestion,
    attachment_sales_question,
    explicit_report_work_intent,
)
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.tests.test_attachment_full_text_primary_runtime import ATTACHMENT_REF, NOW
from app.tests.test_p6_attachment_chat_recovery import _chat_case
from app.tests.test_route_plan_cutover import _answer_text


FIXTURE = (
    Path(__file__).resolve().parents[4]
    / "tests/agent_acceptance/fixtures/report_work_modes/customer_sales.csv"
)
SUMMARY = "sales_month,customer_sales_region,sales_amount_cny\n2026-06,华东,1400000\n2026-07,华东,1000000\n"
CUSTOMER_QUERY = "2026年7月销售额环比变化，哪位客户的贡献最大？"
CUSTOMER_ROWS = (
    "order_id,sale_date,customer_id,sales_amount_cny\n"
    "1,2026-06-01,A,600000\n2,2026-07-01,A,200000\n"
    "3,2026-06-01,B,800000\n4,2026-07-01,B,400000\n"
)


@pytest.mark.parametrize(
    "query",
    [
        "2026年7月销售环比变化，不要列出影响最大的客户",
        "2026年7月销售环比，排除华东后哪个客户影响最大？",
        "2026年7月销售环比，结合数据库说明哪个客户影响最大？",
        "2026年7月销售同比和环比，哪个客户影响最大？",
        "2026年7月销售额最高的客户是谁？",
        "2026年7月销售环比影响最大的客户群体？",
    ],
)
def test_customer_impact_requires_explicit_comparable_attachment_request(query):
    assert attachment_sales_question(query, NOW.date()) is None


def test_customer_impact_is_optional_and_specific_to_attachment_analysis():
    original = attachment_sales_question("2026年7月销售为什么下滑", NOW.date())
    payload = original.model_dump(mode="json")
    assert "customer_impact" not in payload
    assert AttachmentSalesQuestion.model_validate(payload) == original
    selected = attachment_sales_question(CUSTOMER_QUERY, NOW.date())
    assert selected.customer_impact and selected.mode == "investigation"
    assert AttachmentSalesQuestion.model_validate_json(selected.model_dump_json()) == selected
    assert explicit_report_work_intent(CUSTOMER_QUERY, delivery="report").work_mode == "standard"


def _use_supervisor(monkeypatch, tmp_path, store, manifest, mode):
    from app.application.conversation.chat_service import run_chat_stream
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.core.config import get_settings
    from app.domain.agent_run.attachment_read import AttachmentReadSource
    from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
    from app.tests.test_goal_routing_service import NOW as route_clock

    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime",
        SimpleNamespace(now=lambda _: route_clock),
    )
    monkeypatch.setattr(get_settings().flags, "supervisor_report_specialist_v1", True)
    monkeypatch.setattr(get_settings().flags, "governed_standard_reports_v1", True)

    def collect(request, **options):
        envelope = options["query_envelope"]
        request = request.model_copy(
            update={
                "attachment_refs": [ATTACHMENT_REF],
                "client_correlation_id": "sales-report",
                "expected_session_revision": 0,
            }
        )
        journal = AgentRunStore(tmp_path / "runs")
        state, _ = journal.bind("user-1", request, 300, runner_id=SUPERVISOR_RUNNER)

        def read(ref):
            from hashlib import sha256

            record, raw = store.read_owned_original(
                ref, actor_id="user-1", session_id=request.session_id
            )
            return AttachmentReadSource(manifest, record.created_at, sha256(raw).hexdigest())

        agent = BoundedChatAgent(
            store=journal,
            run_id=state["run_id"],
            runner_id=SUPERVISOR_RUNNER,
            guard=lambda: [],
            query=None,
            read_sources=lambda: (),
            read_manifest=read,
            bind_sources=lambda _: None,
        )

        async def run():
            return [
                event
                async for event in agent.stream(
                    request,
                    runtime=SimpleNamespace(),
                    sources=None,
                    legacy=partial(run_chat_stream, **options),
                    query_envelope=envelope,
                    request_id_override=envelope.request_context.request_id,
                )
            ]

        events = asyncio.run(run())
        after = journal.read(state["run_id"])
        assert after["report_work"]["intent"]["work_mode"] == mode
        assert after["sources"][ATTACHMENT_REF]["manifest_hash"] == manifest.manifest_hash
        assert [
            t["outcome"]
            for t in after["tool_calls"]
            if t["arguments"].get("subagent_type") == "report"
        ] == ["entered", "returned"]
        return events

    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._collect", collect)


def _sales_store(tmp_path, path):
    document = CsvParser().parse(
        str(path), file_id=ATTACHMENT_REF, file_name=path.name, content_type="text/csv"
    )
    manifest = project_attachment_manifest(
        document, attachment_ref=ATTACHMENT_REF, source_truncated=False
    )
    store = FileChatAttachmentStore(tmp_path / "attachments")
    store.save(
        ChatAttachmentRecord(
            attachment_ref=ATTACHMENT_REF,
            actor_id="user-1",
            session_id="session-1",
            file_name=path.name,
            content_type="text/csv",
            size_bytes=path.stat().st_size,
            source_type="document",
            content_truncated=False,
            created_at=NOW.isoformat(),
        ),
        original=path.read_bytes(),
        suffix=".csv",
        extracted_text="\n".join(s.text for s in manifest.segments),
        analysis_manifest_json=manifest.model_dump_json(),
    )
    return store, manifest


@pytest.mark.parametrize(
    ("query", "source", "expected", "absent"),
    [
        (
            "给总经理一份2026年7月简报，解释华东对整体变化的贡献",
            None,
            ("210 万元", "减少 40 万元", "华南增加 10 万元"),
            ("E1",),
        ),
        (
            "2026年7月销售为什么下滑？有必要就按客户查",
            None,
            ("12.5%", "增加 40 万元", "E1减少 35 万元", "E2减少 5 万元"),
            ("客户流失",),
        ),
        ("2026年7月销售同比为什么下滑", None, ("同比增加 40 万元", "未出现同比下滑"), ("E1",)),
        (
            "2026年7月销售为什么下滑",
            SUMMARY,
            ("缺少两期客户明细", "减少 40 万元"),
            ("210 万元", "E1"),
        ),
        ("2026年7月销售简报，重点看华东", SUMMARY, ("无法核对该区域对全公司的贡献",), ("华南",)),
        ("2026年7月销售报告，只看华东", None, ("100 万元", "减少 40 万元"), ("华南", "210 万元")),
        ("2026年8月销售为什么下滑", None, ("缺少 2026-08",), ("0 万元",)),
        (
            "2026年7月销售同比为什么增长",
            None,
            ("同比增加 40 万元", "华东", "E2增加 20 万元"),
            ("未出现同比下滑",),
        ),
        (
            "2026年7月销售为什么下滑",
            "order_id,sale_date,customer_id,customer_sales_region,sales_amount_cny\n"
            "1,2026-06-01,E1,华东,15000\n2,2026-06-02,E1,华东,10000\n3,2026-07-02,E1,华东,10000\n",
            ("订单数从 2 笔变为 1 笔", "E1少 1 笔"),
            ("客户流失",),
        ),
        (
            "2026年7月销售为什么下滑",
            SUMMARY + "2026-07,华东,1000000\n",
            ("重复计数",),
            ("减少 40 万元",),
        ),
        (
            "2026年7月销售为什么下滑",
            SUMMARY + "2026-06,合计,1400000\n2026-07,合计,1000000\n",
            ("重复计数",),
            ("200 万元", "280 万元"),
        ),
        (
            "2026年7月销售为什么下滑",
            SUMMARY + "2026-06,,1400000\n2026-07,,1000000\n",
            ("重复计数",),
            ("200 万元", "280 万元"),
        ),
        (
            "2026年7月销售为什么下滑",
            "order_id,sale_date,customer_sales_region,sales_amount_cny\n"
            "O1,2026-06-10,华东,1400000\nO2,2026-07-10,华东,1000000\n合计,2026-07-31,华东,1000000\n",
            ("重复计数",),
            ("200 万元",),
        ),
        (
            "2026年7月销售为什么增长",
            "sales_month,sales_amount_cny\n2026-06,0\n2026-07,1000000\n",
            ("增加 100 万元", "缺少期间内的客户所属销售区域"),
            ("100.0%", "Infinity"),
        ),
        (
            CUSTOMER_QUERY,
            CUSTOMER_ROWS,
            ("并列最大", "A减少 40 万元", "B减少 40 万元"),
            ("缺少期间内的客户所属销售区域",),
        ),
        (
            CUSTOMER_QUERY,
            CUSTOMER_ROWS + "5,2026-06-02,C,100000\n6,2026-07-02,C,800000\n",
            ("减少 10 万元", "C增加 70 万元", "贡献额并列最大", "A减少 40 万元", "B减少 40 万元"),
            ("流失",),
        ),
        (
            CUSTOMER_QUERY,
            CUSTOMER_ROWS + "5,2026-07-02,A,800000\n",
            ("环比持平", "A增加 40 万元", "B减少 40 万元"),
            ("贡献额最大",),
        ),
        (
            CUSTOMER_QUERY,
            CUSTOMER_ROWS + "5,2026-07-02,C,100000\n",
            ("客户范围不一致", "不能按零元"),
            ("A减少", "C增加"),
        ),
        (CUSTOMER_QUERY, SUMMARY, ("缺少两期客户明细",), ("最大的是",)),
        ("只看深圳，" + CUSTOMER_QUERY, None, ("请明确",), ("E1", "210 万元")),
        (
            "只看华东，2026年7月销售环比贡献最大的客户是谁？",
            None,
            ("100 万元", "E1减少 35 万元"),
            ("华南", "210 万元"),
        ),
        (
            "2026年7月销售额同比贡献最大的客户是谁？",
            None,
            ("同比增加 40 万元", "E2增加 20 万元"),
            ("环比",),
        ),
        (
            "2026年7月销售为什么下滑",
            "order_id,sale_date,actual_payable_cny\nO1,2026-07-10,900000\n",
            ("sales_amount_cny",),
            ("90 万元",),
        ),
    ],
)
def test_attached_sales_to_verified_chat(tmp_path, monkeypatch, query, source, expected, absent):
    path = FIXTURE
    if source is not None:
        path = tmp_path / "sales.csv"
        path.write_text(source, encoding="utf-8")
    store, manifest = _sales_store(tmp_path, path)
    if source is None and ("总经理" in query or "按客户查" in query):
        _use_supervisor(
            monkeypatch,
            tmp_path,
            store,
            manifest,
            "focused" if "总经理" in query else "investigation",
        )
    events, _, plans, calls, results, views = _chat_case(
        tmp_path, monkeypatch, question=query, sales_store=store
    )
    assert len(calls) == len(results) == len(views) == 1, [
        (p.status, p.reason_codes) for p in plans
    ]
    assert results[0].citations and all(
        c.source_type == "temporary_attachment" for c in results[0].citations
    )
    slot = plans[0].plan.goals[0].attachment_sales_question
    assert slot.month and slot.route_code in plans[0].plan.policy_summary.authorization_reason_codes
    answer = _answer_text(events)
    for fragment in expected:
        assert fragment in answer, answer
    for fragment in absent:
        assert fragment not in answer, answer


def test_attachment_customer_change_evidence(tmp_path, monkeypatch):
    """Check the admitted rows and delivered comparison against independent arithmetic."""
    from collections import defaultdict
    from decimal import Decimal

    from app.application.analysis.attachment_full_text_analysis import (
        AttachmentFullTextAnalysisCoordinator,
    )

    store, manifest = _sales_store(tmp_path, FIXTURE)
    _use_supervisor(monkeypatch, tmp_path, store, manifest, "investigation")
    captured = []
    analyze = AttachmentFullTextAnalysisCoordinator.analyze

    def observe(self, request, **options):
        captured.append(request.evidence)
        return analyze(self, request, **options)

    monkeypatch.setattr(AttachmentFullTextAnalysisCoordinator, "analyze", observe)
    events, _, plans, calls, results, views = _chat_case(
        tmp_path,
        monkeypatch,
        question="只使用我上传的文件解释2026年7月销售环比变化，列出影响最大的客户和变化额。",
        sales_store=store,
    )
    assert len(calls) == len(captured) == 1, [p.reason_codes for p in plans]
    bundle = captured[0]
    rows = {i.candidate.content.row_start: i.candidate.content.text for i in bundle.items}
    assert len(rows) == 10
    assert "S04" in rows[5] and "850000" in rows[5]
    assert "S07" in rows[8] and "500000" in rows[8]
    changes = defaultdict(Decimal)
    for line in range(5, 11):
        _, day, customer, _, _, amount, _ = rows[line].split(" | ")
        changes[customer] += Decimal(amount) * {"2026-06": -1, "2026-07": 1}[day[:7]]
    assert changes == {"E1": -350000, "E2": -50000, "S1": 100000}
    assert sum(changes.values()) == -300000
    assert len(results) == len(views) == 1
    assert results[0].citations and all(
        c.source_type == "temporary_attachment" for c in results[0].citations
    )
    answer = _answer_text(events)
    for fragment in ("240 万元", "210 万元", "减少 30 万元", "12.5%", "E1减少 35 万元"):
        assert fragment in answer, answer
    assert "流失" not in answer
    for row in (5, 8):
        item = next(i for i in bundle.items if i.candidate.content.row_start == row)
        assert any(
            c.file_id == ATTACHMENT_REF
            and c.evidence_id == item.evidence_id
            and f"rows:{row}-{row}" in (c.source_span or "").split(" | ")
            for c in results[0].citations
        )


def test_customer_impact_across_regions_in_supervisor(tmp_path, monkeypatch):
    path = tmp_path / "regional.csv"
    path.write_text(
        "order_id,sale_date,customer_id,customer_sales_region,sales_amount_cny\n"
        "1,2026-06-01,A,华东,600000\n2,2026-07-01,A,华东,200000\n"
        "3,2026-06-01,B,华南,800000\n4,2026-07-01,B,华南,200000\n"
        "5,2026-06-01,C,华南,100000\n6,2026-07-01,C,华南,600000\n",
        encoding="utf-8",
    )
    store, manifest = _sales_store(tmp_path, path)
    _use_supervisor(monkeypatch, tmp_path, store, manifest, "investigation")
    events, _, plans, calls, results, views = _chat_case(
        tmp_path,
        monkeypatch,
        sales_store=store,
        question="只看附件，2026年7月销售额环比下降，哪个客户影响最大？",
    )
    assert len(plans) == len(calls) == len(results) == len(views) == 1
    answer = _answer_text(events)
    assert "减少 50 万元" in answer and "B减少 60 万元" in answer, answer


def test_disabled_specialist_keeps_existing_attachment_path(tmp_path, monkeypatch):
    store, _ = _sales_store(tmp_path, FIXTURE)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._store", lambda _: store)
    _, _, plans, calls, results, views = _chat_case(tmp_path, monkeypatch, question=CUSTOMER_QUERY)
    assert len(calls) == len(results) == len(views) == 1
    assert plans[0].plan.goals[0].attachment_sales_question is None


@pytest.mark.parametrize("query", ["2026年7月销售为什么下滑", CUSTOMER_QUERY])
def test_sales_attachment_owner_denied_before_calculation(tmp_path, monkeypatch, query):
    from app.tests.test_attachment_full_text_primary_runtime import _store

    events, _, plans, calls, results, views = _chat_case(
        tmp_path,
        monkeypatch,
        owner_denied=True,
        question=query,
        sales_store=_store(tmp_path),
    )
    assert plans[0].grant is None or plans[0].grant.scope_outcome == "denied"
    assert not calls and not results and not views
    assert all(not event.items for event in events if event.type == "citations")
