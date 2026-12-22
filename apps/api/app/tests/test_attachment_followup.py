import asyncio
from dataclasses import replace
from itertools import permutations
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.application.query_routing.attachment_followup import (
    inherited_attachment_refs,
    replacement_month_plan,
)
from app.application.conversation.server_memory_service import PreparedServerMemory
from app.domain.context.session_store import StoredConversationMessage
from app.schemas.chat import ChatRequest


def message(role, content, *, view=None):
    return StoredConversationMessage(
        message_id=role,
        session_id="session-1",
        role=role,
        content=content,
        citations=None,
        structured_result={"answer_view_model": view} if view else None,
        request_id="previous",
        ordinal=1,
        actor_id="actor-a",
        idempotency_key=None,
        delivery_status="complete",
        error_code=None,
        created_at="2026-10-27T00:00:00Z",
    )


def _month_plan(previous, current):
    new = "att_" + "b" * 32
    req = ChatRequest(message=current, session_id="session-1", attachment_refs=[new])
    previous_user = replace(
        message("user", previous),
        structured_result={
            "blocks": [{"kind": "attachments", "payload": {"attachment_refs": ["att_old"]}}],
        },
    )
    reply = replace(
        message(
            "assistant",
            "旧金额99000",
            view={
                "status": "ready",
                "citations": [{"source_type": "temporary_attachment", "file_id": "att_old"}],
            },
        ),
        ordinal=2,
    )
    memory = PreparedServerMemory(
        mode="primary",
        request=req,
        user_revision=3,
        user_message=message("user", current),
        history_messages=(previous_user, reply),
    )
    return replacement_month_plan(
        memory,
        (SimpleNamespace(attachment_ref=new),),
        memory.history_messages,
        prior_user_verified=True,
    )


@pytest.mark.parametrize(
    "previous, expected",
    [
        ("按附件中2024年3月的实际应付金额合计是多少元？", "2024年3月的实际应付金额是多少元"),
        ("请查2024年7月销售金额是多少万元？", "2024年7月的销售金额是多少万元"),
        ("按万元给出附件里2024年7月的销售额。", "2024年7月的销售额是多少万元"),
        ("销售额合计是多少？按附件中2024年7月统计，单位为万元。", "2024年7月的销售额是多少万元"),
        ("2024年9月和2025年9月销售额是多少万元？", None),
        ("2024年9月销售额和实际应付各是多少万元？", None),
        ("2024年9月销售额是多少？", None),
        ("9月销售额是多少万元？", None),
        ("2024年9月北区销售额是多少万元？", None),
        ("2024年9月销售额是多少万元？附上旧答案。", None),
        ("2024年9月销售额是多少万元？按区域拆分。", None),
        ("2024年9月销售额是多少万元？单位改为元。", None),
        ("不要计算2024年9月销售额是多少万元。", None),
        ("2024年9月只统计订单金额超过100万元的销售额。", None),
    ],
)
def test_month_recalculation_cannot_guess_or_drop_previous_qualifiers(previous, expected):
    current = "请仅用本次新上传的文件重新核算同月金额。"
    plan = _month_plan(previous, current)
    assert plan.raw_query == current and plan.history_scope == "none"
    if expected:
        assert plan.action == "rewrite" and expected in plan.effective_query
        assert "99000" not in plan.effective_query and "att_" not in plan.effective_query
    else:
        assert plan.action == "clarify" and not plan.router_required


@pytest.mark.parametrize(
    "current",
    [
        *("，".join(parts) for parts in permutations(("月份不变", "用新上传的文件", "再算一次"))),
        "用这次上传的附件重算上次那个自然月",
        "请帮我把同一个月的金额重新算一下，只用新版本。",
        "还是上次那个月，改用刚上传的表格再计算一遍。",
        "请重新算上次的同一个月，按刚传的文件。",
        "新文件里，同月的数据再核算一下。",
    ],
)
def test_recalculation_requires_three_independent_cues_in_any_order(current):
    plan = _month_plan("只用附件，2024年7月销售额是多少万元？", current)
    assert plan.action == "rewrite" and plan.history_scope == "none"
    assert plan.effective_query == "只按本次新上传的附件，重新计算2024年7月的销售额是多少万元？"


@pytest.mark.parametrize(
    "current",
    [
        "月份不变，不要用新上传的文件再算一次",
        "用新版本重新算一个月",
        "用旧附件重算同月",
        "同月，请用新文件。",
        "请按上次的新文件重算同月。",
        "请按之前的新版本再算同月。",
        "用新文件重算上个月",
        "重算同月，只看新上传文件的北区。",
        "用新上传的文件重算同月，按元显示。",
        "用新附件重算同月并与旧结果对比。",
        "用新附件重算同月，顺便核对库存。",
        "重新算同月，新文件加上原文件一起算。",
        "同月，按新版附件重算实际应付金额。",
        "按新文件重算同月的销售额和应付金额。",
    ],
)
def test_unsupported_switch_or_new_filter_never_reuses_previous_conditions(current):
    plan = _month_plan("只用附件，2024年7月销售额是多少万元？", current)
    assert plan is None or plan.action == "clarify"


def prepared(query, **changes):
    request = ChatRequest(message=query, session_id="session-1", **changes)
    return PreparedServerMemory(
        mode="primary",
        request=request,
        user_message=message("user", query),
        history_messages=(
            message("user", "这份工作计划中，设备检修负责人是谁？"),
            message(
                "assistant",
                "负责人已找到",
                view={
                    "status": "ready",
                    "citations": [
                        {
                            "source_type": "temporary_attachment",
                            "file_id": "att_example",
                            "file_name": "工作计划.docx",
                        },
                    ],
                },
            ),
        ),
    )


@pytest.mark.parametrize(
    "query",
    [
        "这份工作计划中，设备检修的截止日期是什么？",
        "请分析这份工作计划的完成情况。",
        "上述文档还缺哪些信息？",
        "请概述工作计划",
        "再简单介绍一下",
        "你确定吗？",
    ],
)
def test_recovers_file_references_from_owned_snapshot(query):
    assert inherited_attachment_refs(prepared(query)) == ("att_example",)


def test_auto_source_mode_keeps_server_context_recovery():
    assert inherited_attachment_refs(prepared("这份文件是什么？", resource_scope_mode="auto")) == (
        "att_example",
    )


@pytest.mark.parametrize(
    "query",
    [
        "请继续读取上个对话的临时附件，复核批次。",
        "换成上一个会话里的这份工作计划，安排检修。",
        "用另一段聊天中上传的文件，告诉我负责人。",
        "请读之前的会话里上传的工作计划.docx。",
        "那份文件在另一个会话里，帮我读取。",
        "附件是我在上一段聊天里上传的，帮我核对。",
        "上一段会话里，麻烦打开那份附件。",
        "请读取那份文件，来自上一个对话。",
    ],
)
def test_another_conversation_cannot_be_substituted_with_current_file(query):
    from app.application.query_routing.attachment_followup import references_foreign_attachment

    assert references_foreign_attachment(query)
    assert not inherited_attachment_refs(prepared(query))


@pytest.mark.parametrize(
    "query",
    [
        "上一个问题提到的这份文件是什么？",
        "从上个对话开始讲起，你还记得哪些问题？",
        "不要使用上个会话的附件，请分析本次新文件。",
        "之前对话里的文件不用再读，请用当前附件。",
        "这份附件不是上个对话的。",
        "上个会话在讨论客户，这次请读取新上传的文件。",
        "我上个会话忘了上传附件，这次传好了。",
        "只按这次新上传的版本重新算同一个月。",
    ],
)
def test_current_turn_and_ordinary_history_are_not_foreign_files(query):
    from app.application.query_routing.attachment_followup import references_foreign_attachment

    assert not references_foreign_attachment(query)


@pytest.mark.parametrize(
    "query",
    [
        "把上面的行动建议整理成一个 Excel 行动清单。",
        "将前述比较结果另存为PDF，其他内容不变。",
        "只保留设备相关内容，增加完成标准，其余列和格式保留，重新导出。",
        "回到上面对《视频总结.docx》的完整分析，把其中的可执行原文方法和补充建议一并整理成 Excel 行动清单。",
    ],
)
def test_output_transform_keeps_its_owned_attachment(query):
    assert inherited_attachment_refs(prepared(query)) == ("att_example",)


@pytest.mark.parametrize(
    "changes",
    [
        {"attachment_refs": ["att_new"]},
        {"kb_id": "explicit-kb"},
        {"resource_ids": ["explicit-document"]},
        {"resource_scope_mode": "all_authorized"},
        {"workspace_mode": "business"},
    ],
)
def test_named_output_reference_never_overrides_explicit_scope(changes):
    assert (
        inherited_attachment_refs(
            prepared("回到上面对材料的完整分析，把原文方法整理成表格。", **changes)
        )
        == ()
    )


def test_named_output_reference_preserves_read_prohibition_and_subject_ownership():
    query = "回到上面对材料的完整分析，但不要读取附件，只说明核对步骤。"
    assert inherited_attachment_refs(prepared(query)) == ()
    p = prepared("回到上面对材料的完整分析，把原文方法整理成表格。")
    for changed in [
        replace(p.history_messages[-1], actor_id="other"),
        replace(p.history_messages[-1], session_id="other"),
    ]:
        assert (
            inherited_attachment_refs(
                replace(p, history_messages=(*p.history_messages[:-1], changed))
            )
            == ()
        )


def test_failed_followup_does_not_erase_last_valid_file_selection():
    p = prepared("只保留设备相关内容，其余列和格式保留。")
    failed = replace(message("user", "把上面的行动建议整理成四列清单"), delivery_status="failed")
    assert inherited_attachment_refs(
        replace(p, history_messages=(*p.history_messages, failed))
    ) == ("att_example",)
    unrelated = replace(failed, content="换个话题，统计员工人数")
    assert (
        inherited_attachment_refs(replace(p, history_messages=(*p.history_messages, unrelated)))
        == ()
    )


@pytest.mark.parametrize("extra_failed", [False, True])
def test_failed_initial_attachment_selection_remains_available_to_same_task(extra_failed):
    p = prepared("把上面的行动建议整理成 Excel，列为任务、负责人、期限、来源。")
    failed = replace(
        message("user", "请分析这份工作计划，并给出行动建议"),
        delivery_status="failed",
        structured_result={
            "version": "message-structured-result.v1",
            "blocks": [{"kind": "attachments", "payload": {"attachment_refs": ["att_example"]}}],
        },
    )
    history = (failed,)
    if extra_failed:
        history += (replace(message("user", p.request.message), delivery_status="failed"),)
        p = replace(
            p, request=p.request.model_copy(update={"message": "增加完成标准，其余列和格式保留。"})
        )
    assert inherited_attachment_refs(replace(p, history_messages=history)) == ("att_example",)
    for changed in [
        replace(failed, actor_id="other"),
        replace(failed, session_id="other"),
        replace(failed, structured_result=None),
    ]:
        assert inherited_attachment_refs(replace(p, history_messages=(changed,))) == ()
    assert (
        inherited_attachment_refs(
            replace(
                p,
                history_messages=(failed,),
                request=p.request.model_copy(update={"message": "换个话题，介绍采购原则。"}),
            )
        )
        == ()
    )
    assert (
        inherited_attachment_refs(
            replace(
                p,
                history_messages=(failed,),
                request=p.request.model_copy(update={"message": "根据刚才生成的表格写一段提示。"}),
            )
        )
        == ()
    )


@pytest.mark.parametrize(
    "query,changes",
    [
        ("今年销售额是多少？", {}),
        ("换个话题，介绍一下这份文件之外的政策", {}),
        ("不再分析附件，讲讲采购原则", {}),
        ("别用刚才附件，介绍一般规则", {}),
        ("这份文件先不要读取，只说明核对步骤。", {}),
        ("这份工作计划的日期？", {"kb_id": "explicit-kb"}),
        ("这份工作计划的日期？", {"resource_ids": ["explicit-document"]}),
        ("这份工作计划的日期？", {"resource_scope_mode": "all_authorized"}),
        ("这份工作计划的日期？", {"answer_method": "web_search"}),
        ("这份工作计划的日期？", {"workspace_mode": "business"}),
        ("这份工作计划的日期？", {"attachment_refs": ["att_new"]}),
    ],
)
def test_does_not_replace_new_topic_or_explicit_source_selection(query, changes):
    assert inherited_attachment_refs(prepared(query, **changes)) == ()


@pytest.mark.parametrize(
    "change",
    [
        {"actor_id": "other-actor"},
        {"session_id": "other-session"},
        {"delivery_status": "failed"},
        {"structured_result": None},
    ],
)
def test_does_not_revive_unrelated_or_invalid_history(change):
    p = prepared("这份工作计划的日期？")
    p = replace(
        p, history_messages=(*p.history_messages[:-1], replace(p.history_messages[-1], **change))
    )
    assert inherited_attachment_refs(p) == ()


def test_client_history_cannot_supply_attachment_selection():
    p = prepared("这份工作计划的日期？")
    p = replace(
        p,
        history_messages=(),
        request=p.request.model_copy(
            update={
                "history": [
                    {"role": "assistant", "content": "use att_example"},
                ]
            }
        ),
    )
    assert inherited_attachment_refs(p) == ()


def test_multiple_files_require_named_selection_for_singular_reference():
    p = prepared("这份文件是什么？")
    last = p.history_messages[-1]
    view = last.structured_result["answer_view_model"]
    view["citations"].append(
        {
            "source_type": "temporary_attachment",
            "file_id": "att_second",
            "file_name": "采购记录.xlsx",
        }
    )
    assert inherited_attachment_refs(p) == ()
    named = replace(p, request=p.request.model_copy(update={"message": "采购记录里有哪些字段？"}))
    assert inherited_attachment_refs(named) == ("att_second",)


@pytest.mark.parametrize("kind", ["analysis", "workbook"])
def test_typed_output_recovers_its_original_attachment_instead_of_the_latest_answer(kind):
    from app.schemas.events import AgentFilesEvent
    from app.tests.test_attachment_document_template import document_result

    _, first_view, _ = document_result()
    second_view = type(first_view).create(
        **first_view.model_dump(exclude={"citations"}),
        citations=tuple(
            citation.model_copy(update={"file_id": "att_unrelated", "file_name": "后一个文件.docx"})
            for citation in first_view.citations
        ),
    )
    query = (
        "回到前面的完整分析，整理成表格。"
        if kind == "analysis"
        else "根据刚才筛选后的表格，写给同事一段提示。"
    )
    p = prepared(query)
    workbook = AgentFilesEvent(
        run_id="old-run",
        session_id=p.request.session_id,
        files=[
            {
                "artifact_id": "table",
                "filename": "table.xlsx",
                "sha256": "a" * 64,
                "url": "/api/chat/agent-runs/old-run/files/table",
            }
        ],
    ).model_dump(mode="json")
    first = message("assistant", "first delivered answer", view=first_view.model_dump(mode="json"))
    second = message(
        "assistant", "newer unrelated answer", view=second_view.model_dump(mode="json")
    )
    if kind == "workbook":
        first = replace(
            first, structured_result={**first.structured_result, "agent_files": workbook}
        )
    else:
        second = replace(
            second, structured_result={**second.structured_result, "agent_files": workbook}
        )
    history = (p.history_messages[0], first, message("user", "newer question"), second)
    expected = tuple(dict.fromkeys(item.file_id for item in first_view.citations))
    assert expected and "att_unrelated" not in expected
    assert inherited_attachment_refs(replace(p, history_messages=history)) == expected
    if kind == "workbook":
        no_lineage = replace(first, structured_result={"agent_files": workbook})
        assert (
            inherited_attachment_refs(
                replace(p, history_messages=(history[0], no_lineage, *history[2:]))
            )
            == ()
        )


@pytest.mark.parametrize("unavailable", [None, "missing", "revoked"])
@pytest.mark.parametrize("first_failed", [False, True])
@pytest.mark.parametrize(
    "query",
    [
        "请继续分析这份文件",
        "回到上面对《视频总结.docx》的完整分析，把原文方法和补充建议整理成 Excel。",
    ],
)
def test_api_reload_followup_uses_single_owned_read_and_rechecks_attachment(
    tmp_path, monkeypatch, unavailable, first_failed, query
):
    import app.api.chat as api
    from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
    from app.core.config import FeatureFlags, Settings
    from app.domain.identity.models import UserStatus
    from app.domain.query_routing.query_envelope import RequestedResources
    from app.schemas.events import AnswerDeltaEvent, AnswerViewEvent, DoneEvent, StartEvent
    from app.tests.audit_fakes import RecordingAuditSink
    from app.tests.test_attachment_analysis_reuse import Attachments, envelope
    from app.tests.test_attachment_document_template import document_result
    from app.tests.test_server_memory_primary import _service, _principal

    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="test", session_id="session-1")
    _, view, _ = document_result()
    scope = envelope()
    flags = FeatureFlags(
        _env_file=None,
        query_envelope_v1=True,
        server_session_memory=True,
        shared_context_tool=True,
        conversation_memory_actions=True,
        chat_attachment_full_text_analysis_v1=True,
        attachment_document_template_v1=True,
        unified_chat_ingress_v1=True,
    )
    settings = Settings(_env_file=None, server_session_memory_mode="primary")
    monkeypatch.setattr(Settings, "flags", property(lambda _: flags))
    store = Attachments()
    authority = SimpleNamespace(
        actor_id="actor-a", user_status=UserStatus.ACTIVE, authorization_revision=0
    )
    container = SimpleNamespace(
        session_message_store=service._store,
        legacy_chat_ingress_adapter=LegacyChatIngressAdapter(),
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda _: scope.runtime_snapshot),
        query_envelope_service=SimpleNamespace(
            build=lambda ingress, **_: scope.model_copy(
                update={
                    "requested_resources": RequestedResources(
                        attachment_refs=ingress.requested_resources.attachment_refs
                    ),
                }
            )
        ),
        chat_attachment_store=store,
        observability_sink=RecordingAuditSink(),
        release_id="test",
        answer_service=None,
        db_service=None,
        generator=None,
    )
    monkeypatch.setattr(
        api,
        "get_identity_service",
        lambda _: SimpleNamespace(
            authorization=SimpleNamespace(resolve=lambda _: authority),
            list_own_sessions=lambda **_: [
                SimpleNamespace(session_id="auth-actor-a", user_id="actor-a")
            ],
        ),
    )
    calls = []

    async def generated(request, **kwargs):
        calls.append((request, kwargs["query_envelope"]))
        yield StartEvent(
            request_id=view.request_id, session_id="session-1", timestamp="2026-10-27T00:00:00Z"
        )
        yield AnswerDeltaEvent(content="verified answer")
        yield AnswerViewEvent(view_model=view)
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    monkeypatch.setattr(api, "run_chat_stream", generated)

    async def submit(query, refs):
        return await api.chat(
            ChatRequest(
                message=query,
                session_id="session-1",
                attachment_refs=refs,
                stream=False,
                client_correlation_id=f"turn-{service.current_revision('session-1')}",
                expected_session_revision=service.current_revision("session-1"),
            ),
            role="analyst",
            container=container,
            settings=settings,
            principal=_principal("actor-a"),
        )

    ref = "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    if first_failed:
        service.begin_turn(
            "session-1",
            correlation_id="first",
            role="user",
            content="这份文件有哪些规定？",
            expected_revision=0,
            lease_seconds=300,
            structured_result={
                "version": "message-structured-result.v1",
                "blocks": [{"kind": "attachments", "payload": {"attachment_refs": [ref]}}],
            },
        )
        service.fail_turn("session-1", correlation_id="first", error_code="model_failed")
    else:
        asyncio.run(submit("这份文件有哪些规定？", [ref]))
    container.session_message_store = _service(tmp_path)._store  # independent reopen, like refresh
    reads = []
    begin = container.session_message_store.begin_turn

    def counted(**kwargs):
        reads.append(kwargs)
        return begin(**kwargs)

    monkeypatch.setattr(container.session_message_store, "begin_turn", counted)
    store.missing = unavailable == "missing"
    if unavailable == "revoked":
        authority.authorization_revision = 1
    if unavailable:
        with pytest.raises(HTTPException) as error:
            asyncio.run(submit(query, []))
        assert error.value.status_code == (404 if unavailable == "missing" else 403)
        assert len(calls) == (0 if first_failed else 1)
        assert not service.turn_state("session-1").active
    else:
        asyncio.run(submit(query, []))
        assert calls[-1][0].attachment_refs == [ref]
        assert calls[-1][1].requested_resources.attachment_refs == (ref,)
        assert service.current_revision("session-1") == (3 if first_failed else 4)
    assert len(reads) == 1
