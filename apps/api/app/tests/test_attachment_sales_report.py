import asyncio
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.domain.context.attachment_analysis import project_attachment_manifest
from app.domain.context.chat_attachment import ChatAttachmentRecord
from app.domain.ingestion.parsers.csv_parser import CsvParser
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.tests.test_attachment_full_text_primary_runtime import ATTACHMENT_REF, NOW
from app.tests.test_p6_attachment_chat_recovery import _chat_case
from app.tests.test_route_plan_cutover import _answer_text


FIXTURE = (
    Path(__file__).resolve().parents[4]
    / "tests/agent_acceptance/fixtures/report_work_modes/customer_sales.csv"
)
SUMMARY = "sales_month,customer_sales_region,sales_amount_cny\n2026-06,华东,1400000\n2026-07,华东,1000000\n"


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
    ],
)
def test_attached_sales_to_verified_chat(tmp_path, monkeypatch, query, source, expected, absent):
    path = FIXTURE
    if source is not None:
        path = tmp_path / "sales.csv"
        path.write_text(source, encoding="utf-8")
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


def test_sales_attachment_owner_denied_before_calculation(tmp_path, monkeypatch):
    from app.tests.test_attachment_full_text_primary_runtime import _store

    events, _, plans, calls, results, views = _chat_case(
        tmp_path,
        monkeypatch,
        owner_denied=True,
        question="2026年7月销售为什么下滑",
        sales_store=_store(tmp_path),
    )
    assert plans[0].grant is None or plans[0].grant.scope_outcome == "denied"
    assert not calls and not results and not views
    assert all(not event.items for event in events if event.type == "citations")
