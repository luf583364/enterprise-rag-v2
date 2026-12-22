"""Owned SQLite history and typed Evidence source projection, without live models."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.application.model_access.chat_model_sources import (
    ChatModelSources,
    NETWORK_MESSAGE_SOURCES_KEY,
    StoredModelSourcesV1,
    message_source,
)
from app.application.model_access.model_evidence_scope import (
    current_model_evidence,
    model_evidence_observer,
    model_evidence_scope,
)
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.conversation.server_memory_service import PreparedServerMemory
from app.application.conversation.session_message_service import SessionMessageService
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.domain.context.conversation_outcome import (
    CONVERSATION_OUTCOME_KEY,
    stored_conversation_outcome,
)
from app.domain.agent_run.execution_result import (
    AttachmentChunkFactV1,
    AttachmentChunkFactsPayloadV1,
    Freshness,
    ToolResultEnvelope,
)
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.schemas.chat import ChatRequest
from app.domain.context.query_plan import HistorySelectionUnavailable
from app.domain.context.rewriter import LlmQueryRewriter
from app.schemas.events import TableEvent
from app.tests import _evidence_ingress_fixtures as ingress
from app.tests._analysis_v2_fixtures import metric_envelope, requirement
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests.test_network_mode_context import _call
from app.tests.test_network_source_service import (
    sources as source_fixture,
    configured as shared_configured,
    harness as shared_harness,
)

sources = source_fixture
configured = shared_configured
harness = shared_harness


@pytest.fixture
def chat(sources, monkeypatch, request):
    h = sources
    h.messages = SessionMessageService(
        SqliteSessionMessageStore(h.sessions), owned_mode=True, actor_id=h.actor.actor_id
    )
    h.owner_checks = 0

    def owned():
        h.owner_checks += 1
        h.messages.current_revision(h.context.conversation_session_id)

    h.owned = owned
    old_refs = ingress.refs

    def refs():
        request, plan, grant, runtime = old_refs()
        request = type(request).model_validate(
            request.model_dump()
            | {
                "request_id": h.context.request_id,
                "trace_id": h.context.request_id,
                "actor_id": h.context.actor_id,
            }
        )
        runtime = type(runtime).model_validate(
            runtime.model_dump()
            | {
                "release_id": h.context.release_id,
                "runtime_data_profile_version": h.context.data_profile_version,
                "source_binding_version": h.context.source_binding_version,
            }
        )
        return request, plan, grant, runtime

    monkeypatch.setattr(ingress, "refs", refs)
    h.prepared = prepare(h, getattr(request, "param", "Initial question"), "correlation-1")
    return h


def prepare(h, text, correlation):
    revision = h.messages.current_revision(h.context.conversation_session_id)
    started = h.messages.begin_turn(
        h.context.conversation_session_id,
        correlation_id=correlation,
        role="user",
        content=text,
        expected_revision=revision,
        lease_seconds=60,
    )
    return PreparedServerMemory(
        mode="primary",
        request=ChatRequest(
            message=text,
            session_id=h.context.conversation_session_id,
            history=started.context_history,
        ),
        correlation_id=correlation,
        user_revision=started.session_revision,
        user_message=started.user_message,
        history_messages=started.history_messages,
    )


def collector(h, prepared=None, context=None, attachments=(), order_grade_enabled=False):
    return ChatModelSources(
        context or h.context,
        prepared or h.prepared,
        h.sources,
        require_owned=h.owned,
        attachments=attachments,
        order_grade_enabled=order_grade_enabled,
    )


def complete(h, first, *, metadata=None, text="Follow up", correlation="correlation-2"):
    content = "A grounded synthetic answer"
    saved = metadata if metadata is not None else first.completed_sources(content)
    h.messages.complete_turn(
        h.context.conversation_session_id,
        correlation_id=h.prepared.correlation_id,
        content=content,
        citations=None,
        request_id=h.context.request_id,
        expected_revision=h.prepared.user_revision,
        structured_result={NETWORK_MESSAGE_SOURCES_KEY: saved},
    )
    return prepare(h, text, correlation)


def test_order_grade_followup_uses_only_the_owned_previous_user_question(chat):
    from app.domain.query_routing.order_grade import ORDER_GRADE_REFERENCE, order_grade_identifiers

    order_question = "查一下订单 RD0000000123 的运单"
    first = collector(chat)
    second = complete(chat, first, text="它是什么牌号的")
    prior = second.history_messages[0]
    second = replace(
        second,
        request=second.request.model_copy(update={"workspace_mode": "auto"}),
        history_messages=(replace(prior, content=order_question), *second.history_messages[1:]),
    )
    source = collector(chat, second, order_grade_enabled=True)
    history = source.select_history(
        SimpleNamespace(requires_history=lambda _: pytest.fail("no model rewrite"))
    )
    assert [turn.content for turn in history] == [order_question]
    assert source.query_plan_override.rule_hit == ORDER_GRADE_REFERENCE
    assert order_grade_identifiers(second.request.message, history) == ("RD0000000123",)
    assert all(fact.source.kind == "conversation_turn" for fact in source.base.conversation_sources)
    assert len(source.base.input_sources) == 2


def test_explicit_topic_change_after_a_failed_turn_drops_prior_source_closure(chat):
    first = collector(chat)
    prepared = complete(chat, first, text="那你告诉我，公司的请假制度是什么样的")
    selected = collector(chat, prepared)
    history = selected.select_history(
        SimpleNamespace(requires_history=lambda _: pytest.fail("no model rewrite"))
    )
    assert history == []
    assert selected.base.input_sources == (selected.user_source,)


def document_pack(h):
    return EvidencePack(
        query="query",
        items=[
            EvidenceItem(
                text="Document evidence",
                source_type="chunk",
                kb_id=h.lineage.kb_id,
                file_id=h.lineage.document_id,
                index_version=h.lineage.document_index_version_id,
                knowledge_base_lineage=h.lineage,
            )
        ],
    )


def test_agent_knowledge_tool_sources_remain_bound_for_next_model_and_history(chat):
    selected = collector(chat)
    selected.bind_agent_knowledge((chat.lineage, chat.lineage))
    assert selected.for_model("answer", None).document_lineages == (chat.lineage,)
    assert chat.document_source in selected.for_model("answer", None).input_sources
    next_turn = complete(chat, selected)
    assert chat.lineage in collector(chat, next_turn).for_model("answer", None).document_lineages
    chat.readable = False
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        selected.bind_agent_knowledge((chat.lineage,))


def metrics():
    envelope = metric_envelope(
        suffix="one", subjects=("product",), requirement_id="metric", metric_id="count", value=12
    )
    return assembler().assemble_bundle(
        admit(envelope), (requirement("metric", ("product",)),), built_at=ingress.NOW
    )


@pytest.mark.parametrize("purpose", ["answer", "document_rerank"])
def test_pinned_document_lineage_uses_source_file_version_and_rechecks_access(chat, purpose):
    h = chat
    selected = collector(h).for_model(purpose, document_pack(h))
    assert h.document_source in selected.input_sources
    assert selected.document_lineages == (h.lineage,)
    assert h.owner_checks == 1
    h.readable = False
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        collector(h).for_model(purpose, document_pack(h))


@pytest.mark.parametrize("purpose", ["answer", "document_rerank"])
def test_legacy_evidence_without_lineage_is_explicitly_denied(chat, purpose):
    pack = EvidencePack(
        query="q",
        items=[EvidenceItem(text="Unknown", source_type="chunk", kb_id="kb-1", file_id="doc-1")],
    )
    with pytest.raises(NetworkPolicyError, match="source_lineage_unresolved"):
        collector(chat).for_model(purpose, pack)


@pytest.mark.parametrize("purpose", ["query_rewrite", "query_understanding"])
def test_requested_attachment_is_not_a_query_model_source_before_evidence(chat, purpose):
    h = chat
    binding = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.context.conversation_session_id,
        attachment_refs=("att-1",),
    ).manifest_bindings[0]
    model_sources = collector(h, attachments=(binding,))
    selected = model_sources.for_model(purpose, None)
    source = h.sources.attachment_source(binding)
    assert source not in selected.input_sources
    assert selected.attachment_bindings == ()
    assert selected.input_sources == (model_sources.user_source,)


def test_explicit_attachment_request_isolates_attachment_derived_history(chat):
    h = chat
    binding = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.context.conversation_session_id,
        attachment_refs=("att-1",),
    ).manifest_bindings[0]
    first = collector(h)
    saved = first.completed_sources("A grounded synthetic answer")
    saved["sources"]["input_sources"].append(
        h.sources.attachment_source(binding).model_dump(mode="json")
    )
    saved["sources"]["attachment_bindings"].append(binding.model_dump(mode="json"))
    prepared = complete(h, first, metadata=saved)

    model_sources = collector(h, prepared, attachments=(binding,))
    selected = model_sources.for_model("query_rewrite", None)

    assert model_sources.safe_history == []
    assert selected.input_sources == (model_sources.user_source,)


@pytest.mark.parametrize(
    "chat", ["请继续读取上一段对话里上传的临时附件，核对第二行发货日期。"], indirect=True
)
@pytest.mark.parametrize("has_history", [False, True])
def test_foreign_conversation_file_requests_reupload_without_model_or_history(chat, has_history):
    from app.tests.test_route_clarification_diagnostics import _runtime

    query = chat.prepared.request.message
    current = complete(chat, collector(chat), text=query) if has_history else chat.prepared
    tracker = collector(chat, current)
    assert (
        tracker.select_history(
            SimpleNamespace(
                requires_history=lambda _: pytest.fail("must not ask a model to select history")
            )
        )
        == []
    )
    assert tracker.base.input_sources == (tracker.user_source,)
    plan = tracker.query_plan_override
    assert plan.action == "clarify" and plan.history_scope == "none"
    service, model, _, _, envelope, packet = _runtime(query)
    result = service.plan(packet=packet.model_copy(update={"query_plan": plan}), envelope=envelope)
    assert result.status == "planned" and result.plan.disposition == "clarify"
    assert result.grant is None and not model.calls
    notice = result.plan.clarification.safe_question
    assert "重新上传" in notice and "当前" in notice


@pytest.mark.parametrize("chat", ["只用这份附件，2024年9月销售额是多少万元？"], indirect=True)
@pytest.mark.parametrize("change", ["valid", "stale_user", "partial", "other_session", "same_file"])
def test_replacement_only_carries_user_conditions_as_governed_source(chat, change):
    h = chat
    binding = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.context.conversation_session_id,
        attachment_refs=("att-1",),
    ).manifest_bindings[0]
    current = complete(h, collector(h), text="请只按这次新上传的版本重新算同一个月。")
    prior, reply = current.history_messages
    ref = binding.attachment_ref if change == "same_file" else "att-old"
    prior = replace(
        prior,
        structured_result={
            "blocks": [
                {"kind": "attachments", "payload": {"attachment_refs": [ref]}},
            ]
        },
    )
    if change == "stale_user":
        prior = replace(prior, content=prior.content.replace("9月", "8月"))
    if change == "other_session":
        prior = replace(prior, session_id="other")
    reply = replace(
        reply,
        structured_result={
            **reply.structured_result,
            "answer_view_model": {
                "status": "partial" if change == "partial" else "ready",
                "citations": [{"source_type": "temporary_attachment", "file_id": ref}],
            },
        },
    )
    prepared = replace(
        current,
        request=current.request.model_copy(update={"attachment_refs": ["att-1"]}),
        history_messages=(prior, reply),
    )
    tracker = collector(h, prepared, attachments=(binding,))
    assert tracker.select_history(None) == [] and tracker.safe_history == []
    plan = tracker.query_plan_override
    selected = tracker.for_model("attachment_analysis", None)
    assert not selected.attachment_bindings
    if change == "valid":
        assert plan.action == "rewrite"
        assert plan.effective_query == "只按本次新上传的附件，重新计算2024年9月的销售额是多少万元？"
        assert selected.input_sources == (message_source(prior), tracker.user_source)
    else:
        assert plan.action == "clarify"
        assert selected.input_sources == (tracker.user_source,)


@pytest.mark.parametrize(
    "query",
    [
        "把上面的行动建议整理成一个 Excel 行动清单",
        "回到上面对《视频总结.docx》的完整分析，把其中的可执行原文方法和补充建议一并整理成 Excel 行动清单。",
    ],
)
def test_inherited_attachment_preserves_verified_answer_for_output_transform(chat, query):
    h = chat
    binding = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.context.conversation_session_id,
        attachment_refs=("att-1",),
    ).manifest_bindings[0]
    first = collector(h)
    saved = first.completed_sources("A grounded synthetic answer")
    saved["sources"]["input_sources"].append(
        h.sources.attachment_source(binding).model_dump(mode="json")
    )
    saved["sources"]["attachment_bindings"].append(binding.model_dump(mode="json"))
    prepared = replace(
        complete(h, first, metadata=saved, text=query),
        inherited_attachment_refs=("att-1",),
    )
    selected = collector(h, prepared, attachments=(binding,))

    def no_model_history_selection(_):
        raise AssertionError("owned attachment continuation must not call query_rewrite preflight")

    history = selected.select_history(SimpleNamespace(requires_history=no_model_history_selection))
    assert [item.role for item in history] == ["user", "assistant"]
    assert history[-1].content == "A grounded synthetic answer"
    assert h.sources.attachment_source(binding) in selected.base.input_sources


@pytest.mark.parametrize(
    "query,needs_history,retained",
    [
        ("把上面的表格增加完成标准，其余内容保留", True, True),
        ("A standalone question", False, False),
        ("不要读取文件，只解释核对步骤", True, False),
    ],
)
def test_generated_file_manifest_follows_the_same_selected_history(
    chat, query, needs_history, retained
):
    from app.schemas.events import AgentFilesEvent

    first = collector(chat)
    prepared = complete(chat, first, text=query)
    event = AgentFilesEvent(
        run_id="old-run",
        session_id=prepared.request.session_id,
        files=[
            dict(
                artifact_id="analysis",
                filename="analysis.xlsx",
                sha256="a" * 64,
                url="/api/chat/agent-runs/old-run/files/analysis",
            )
        ],
    )
    previous = prepared.history_messages[-1]
    prepared = replace(
        prepared,
        history_messages=(
            *prepared.history_messages[:-1],
            replace(
                previous,
                structured_result={
                    **previous.structured_result,
                    "agent_files": event.model_dump(mode="json"),
                },
            ),
        ),
    )
    selected = collector(chat, prepared)
    assert selected.latest_generated_files == event
    selected.select_history(SimpleNamespace(requires_history=lambda _: needs_history))
    assert selected.latest_generated_files == (event if retained else None)


@pytest.mark.parametrize("kind", ["missing", "foreign_session", "invalid_url"])
def test_generated_file_history_rejects_invalid_binding_and_accepts_legacy_absence(chat, kind):
    first = collector(chat)
    prepared = complete(chat, first)
    if kind == "missing":
        assert collector(chat, prepared).latest_generated_files is None
        return
    previous = prepared.history_messages[-1]
    event = dict(
        type="agent_files",
        run_id="old-run",
        session_id=prepared.request.session_id,
        files=[
            dict(
                artifact_id="analysis",
                filename="analysis.xlsx",
                sha256="a" * 64,
                url="/api/chat/agent-runs/old-run/files/analysis",
            )
        ],
    )
    if kind == "foreign_session":
        event["session_id"] = "foreign"
    else:
        event["files"][0]["url"] = "/api/chat/agent-runs/other/files/analysis"
    prepared = replace(
        prepared,
        history_messages=(
            *prepared.history_messages[:-1],
            replace(
                previous, structured_result={**previous.structured_result, "agent_files": event}
            ),
        ),
    )
    with pytest.raises(NetworkPolicyError):
        collector(chat, prepared)


@pytest.mark.parametrize(
    "query,status,new_file,expected",
    [
        ("把上面的行动建议整理成 Excel", "complete", False, None),
        ("把上面的表格增加完成标准，其余内容保留", "complete", True, "new-run"),
        ("把上面的行动建议整理成 Excel", "failed", False, "old-run"),
        ("把上面的行动建议整理成 Excel", "pending", False, "old-run"),
        ("A standalone question", "complete", False, "old-run"),
        ("回到上面对《视频总结.docx》的完整分析，把行动整理成 Excel", "complete", False, None),
        ("根据文档上面对项目的完整分析计算成本", "complete", False, "old-run"),
    ],
)
def test_relative_generated_base_stops_at_latest_completed_answer(
    chat, query, status, new_file, expected
):
    from app.schemas.events import AgentFilesEvent

    first = collector(chat)
    second = complete(chat, first, text="Analyze again")
    second_sources = collector(chat, second)
    content = "A newer analysis with supplementary recommendations, without a file."
    chat.messages.complete_turn(
        chat.context.conversation_session_id,
        correlation_id=second.correlation_id,
        content=content,
        citations=None,
        request_id=chat.context.request_id,
        expected_revision=second.user_revision,
        structured_result={NETWORK_MESSAGE_SOURCES_KEY: second_sources.completed_sources(content)},
    )
    prepared = prepare(chat, query, "correlation-3")

    def event(run):
        return AgentFilesEvent(
            run_id=run,
            session_id=prepared.request.session_id,
            files=[
                dict(
                    artifact_id="analysis",
                    filename="analysis.xlsx",
                    sha256="a" * 64,
                    url=f"/api/chat/agent-runs/{run}/files/analysis",
                )
            ],
        ).model_dump(mode="json")

    history = list(prepared.history_messages)
    assistants = [i for i, m in enumerate(history) if m.role == "assistant"]
    old_index, new_index = assistants
    old, latest = history[old_index], history[new_index]
    history[old_index] = replace(
        old, structured_result={**old.structured_result, "agent_files": event("old-run")}
    )
    history[new_index] = replace(
        latest,
        delivery_status=status,
        structured_result={
            **latest.structured_result,
            **({"agent_files": event("new-run")} if new_file else {}),
        },
    )
    prepared = replace(prepared, history_messages=tuple(history))
    selected = collector(chat, prepared)
    actual = selected.latest_generated_files
    assert (actual.run_id if actual else None) == expected
    assert selected.safe_history[-1].content == content
    assert history[old_index].structured_result["agent_files"] == event("old-run")


@pytest.mark.parametrize(
    "scenario",
    [
        "self_contained",
        "sticky",
        "later_failed_user",
        "no_target",
        "non_relative",
        "new_file",
        "named_output",
        "spatial_reference",
    ],
)
def test_relative_history_uses_completed_answer_source_closure(chat, scenario):
    from app.schemas.events import AgentFilesEvent

    first = collector(chat)
    second = complete(chat, first, text="A self-contained new analysis")
    second_sources = collector(chat, second)
    second_sources.select_history(SimpleNamespace(requires_history=lambda _: scenario == "sticky"))
    content = "New completed analysis and its recommendations."
    metadata = {NETWORK_MESSAGE_SOURCES_KEY: second_sources.completed_sources(content)}
    event = AgentFilesEvent(
        run_id="new-run",
        session_id=second.request.session_id,
        files=[
            dict(
                artifact_id="analysis",
                filename="analysis.xlsx",
                sha256="b" * 64,
                url="/api/chat/agent-runs/new-run/files/analysis",
            )
        ],
    )
    if scenario == "new_file":
        metadata["agent_files"] = event.model_dump(mode="json")
    chat.messages.complete_turn(
        chat.context.conversation_session_id,
        correlation_id=second.correlation_id,
        content=content,
        citations=None,
        request_id=chat.context.request_id,
        expected_revision=second.user_revision,
        structured_result=metadata,
    )
    query = "A separate question" if scenario == "non_relative" else "把上面的行动建议整理成 Excel"
    if scenario == "named_output":
        query = "回到上面对《视频总结.docx》的完整分析，把原文方法和补充建议整理成 Excel"
    elif scenario == "spatial_reference":
        query = "根据文档上面对项目的完整分析计算成本"
    prepared = prepare(chat, query, "correlation-3")
    history = prepared.history_messages
    if scenario == "later_failed_user":
        constraint = replace(
            second.user_message,
            message_id="later-failed-user",
            content="Keep the new confidentiality condition.",
            ordinal=history[-1].ordinal + 1,
            delivery_status="failed",
            idempotency_key="failed-constraint",
        )
        history = (*history, constraint)
    elif scenario == "no_target":
        history = tuple(m for m in history if m.role == "user")
    prepared = replace(prepared, history_messages=history)
    selected = collector(chat, prepared)
    expected = (
        history
        if scenario in {"sticky", "non_relative", "no_target", "spatial_reference"}
        else history[2:]
    )
    assert [(m.role, m.content) for m in selected.safe_history] == [
        (m.role, m.content) for m in expected
    ]
    ids = {
        item.source_id for item in selected.base.input_sources if item.kind == "conversation_turn"
    }
    assert ids == {m.message_id for m in (*expected, prepared.user_message)}
    assert selected.latest_generated_files == (event if scenario == "new_file" else None)
    # The projection does not remove old messages from the owned store.
    assert len(prepared.history_messages) >= 2
    assert prepared.history_messages == history


def _recommendation_target(h, *, query="把上面的行动建议整理成清单"):
    from app.domain.agent_run.answer_view_model import (
        AnswerViewModelV1,
        KeyFindingsBlockV1,
        FindingItemV1,
    )
    from app.tests.test_answer_view_model_contract_v1 import _view

    first = collector(h)
    view = _view()
    body = "建议按当前条件逐项核对；不保证结果。"
    content = "给读者的补充建议：" + body + "\n给复核者的补充建议：" + body + "\n原文事实。"
    block = KeyFindingsBlockV1(
        block_id="recommendations",
        order=0,
        binding=view.blocks[0].binding,
        citation_ids=view.blocks[0].citation_ids,
        items=tuple(
            FindingItemV1(
                finding_id=f"finding-{i}",
                claim_id="claim-1",
                text=text,
                statement_kind=kind,
                citation_ids=("citation-1", "citation-2"),
                evidence_ids=("evidence-1", "evidence-2"),
            )
            for i, (text, kind) in enumerate(
                [
                    (body, "recommendation"),
                    (body, "recommendation"),
                    ("原文事实。", "fact"),
                    ("原文事实。", "fact"),
                    ("未展示的事实。", "fact"),
                    ("原文事实。", "inference"),
                    ("未展示的建议。", "recommendation"),
                ]
            )
        ),
    )
    view = AnswerViewModelV1.create(**view.model_dump(exclude={"blocks"}), blocks=(block,))
    h.messages.complete_turn(
        h.context.conversation_session_id,
        correlation_id=h.prepared.correlation_id,
        content=content,
        citations=None,
        request_id=h.context.request_id,
        expected_revision=h.prepared.user_revision,
        structured_result={
            NETWORK_MESSAGE_SOURCES_KEY: first.completed_sources(content),
            "answer_view_model": view.model_dump(mode="json"),
        },
    )
    return prepare(h, query, "correlation-2"), body


@pytest.mark.parametrize(
    "query,kind",
    [
        ("回到上面对《样例.docx》的完整分析，把行动整理成 Excel 表格", "analysis"),
        ("把上面的完整文档分析做成清单", "analysis"),
        ("把上面的 Excel 工作簿按日期排序", "workbook"),
        ("根据刚才筛选后的表格，写给同事一段提示。", "workbook"),
        ("结合上面的分析和之前讨论的内容", "analysis"),
        ("把上面的表格与前面的分析对照", None),
        ("把上面的行动建议整理成 Excel 行动清单", None),
        ("根据文档上面对项目的完整分析计算成本", None),
    ],
)
def test_previous_output_kind_uses_only_the_referenced_object(query, kind):
    from app.domain.context.resolver import previous_output_kind

    assert previous_output_kind(query) == kind


@pytest.mark.parametrize("target_kind", ["analysis", "workbook"])
def test_explicit_previous_output_selects_the_compatible_delivery_and_its_source_closure(
    chat, target_kind
):
    from app.schemas.events import AgentFilesEvent

    second, body = _recommendation_target(chat, query="Generate another result")
    earlier = second.history_messages[-1]
    second_sources = collector(chat, second)
    second_sources.select_history(SimpleNamespace(requires_history=lambda _: False))
    newer_content = "Newer independent result: " + body
    chat.messages.complete_turn(
        chat.context.conversation_session_id,
        correlation_id=second.correlation_id,
        content=newer_content,
        citations=None,
        request_id=chat.context.request_id,
        expected_revision=second.user_revision,
        structured_result={
            NETWORK_MESSAGE_SOURCES_KEY: second_sources.completed_sources(newer_content)
        },
    )
    query = (
        "回到上面对《样例.docx》的完整分析，把行动整理成 Excel"
        if target_kind == "analysis"
        else "按上面的工作簿核对这些行"
    )
    prepared = prepare(chat, query, "correlation-3")
    old_user, old_answer, newer_user, newer_answer = prepared.history_messages
    event = AgentFilesEvent(
        run_id="workbook-run",
        session_id=prepared.request.session_id,
        files=[
            dict(
                artifact_id="table",
                filename="table.xlsx",
                sha256="a" * 64,
                url="/api/chat/agent-runs/workbook-run/files/table",
            )
        ],
    )
    if target_kind == "analysis":
        newer_answer = replace(
            newer_answer,
            structured_result={
                **newer_answer.structured_result,
                "agent_files": event.model_dump(mode="json"),
            },
        )
    else:
        old_answer = replace(
            old_answer,
            structured_result={
                **old_answer.structured_result,
                "agent_files": event.model_dump(mode="json"),
            },
        )
        newer_answer = replace(
            newer_answer,
            structured_result={
                **newer_answer.structured_result,
                "answer_view_model": earlier.structured_result["answer_view_model"],
            },
        )
    selected = collector(
        chat, replace(prepared, history_messages=(old_user, old_answer, newer_user, newer_answer))
    )
    assert selected.transformation_target_turn is selected.safe_history[1]
    assert selected.transformation_target_turn.content == old_answer.content
    assert selected.safe_history[-1].content == newer_user.content
    assert selected.latest_generated_files == (event if target_kind == "workbook" else None)
    assert selected.transformation_recommendations == (
        (body, body) if target_kind == "analysis" else ()
    )
    assert message_source(newer_answer) not in selected.base.input_sources
    assert message_source(old_answer) in selected.base.input_sources
    selected.select_history(
        SimpleNamespace(requires_history=lambda _: pytest.fail("explicit output dependency"))
    )
    assert selected.transformation_target_turn.content == old_answer.content
    assert selected.latest_generated_files == (event if target_kind == "workbook" else None)


def test_transformation_recommendations_copy_only_displayed_bodies_without_dedup(chat):
    prepared, body = _recommendation_target(chat)
    selected = collector(chat, prepared)
    assert selected.transformation_recommendations == (body, body)
    assert selected.transformation_source_findings == ("原文事实。", "原文事实。")
    assert [(t.role, t.content) for t in selected.safe_history] == [
        (t.role, t.content) for t in prepared.history_messages
    ]
    before = selected.base
    assert (
        selected.select_history(SimpleNamespace(requires_history=lambda _: True))
        == selected.safe_history
    )
    assert selected.base == before
    with pytest.raises(AttributeError):
        selected.transformation_recommendations = ()
    with pytest.raises(AttributeError):
        selected.transformation_source_findings = ()
    selected.safe_history = [turn for turn in selected.safe_history if turn.role == "user"]
    assert selected.safe_history and selected.transformation_recommendations == ()
    assert selected.transformation_source_findings == ()
    selected = collector(chat, prepared)
    selected.select_history(SimpleNamespace(requires_history=lambda _: False))
    assert selected.safe_history == [] and selected.transformation_recommendations == ()
    assert selected.transformation_source_findings == ()


def test_transformation_excerpts_share_target_identity_and_clear_on_user_only_selection(chat):
    prepared, body = _recommendation_target(chat)
    selected = collector(chat, prepared)
    target = selected.safe_history[-1]
    selected.safe_history[-1] = target.model_copy()
    assert selected.transformation_recommendations == ()
    assert selected.transformation_source_findings == ()
    selected = collector(chat, prepared)
    selected._current_query = "先不要读取文件，不生成文件，只解释处理方案"
    selected.select_history(SimpleNamespace(requires_history=lambda _: True))
    assert selected.safe_history and all(turn.role == "user" for turn in selected.safe_history)
    assert selected.transformation_recommendations == ()
    assert selected.transformation_source_findings == ()


@pytest.mark.parametrize(
    "scenario",
    [
        "missing",
        "unknown",
        "hash_tampered",
        "newer_without_view",
        "file",
        "non_relative",
        "explicit_attachment",
        "explicit_resource",
        "explicit_unbound_attachment",
    ],
)
def test_transformation_recommendations_keep_existing_history_and_source_boundaries(chat, scenario):
    from app.schemas.events import AgentFilesEvent

    prepared, _ = _recommendation_target(
        chat,
        query="Separate question" if scenario == "non_relative" else "把上面的行动建议整理成清单",
    )
    previous = prepared.history_messages[-1]
    metadata = dict(previous.structured_result)
    if scenario == "missing":
        metadata.pop("answer_view_model")
    elif scenario == "unknown":
        metadata["answer_view_model"] = {"schema_version": "future-view.v9"}
    elif scenario == "hash_tampered":
        metadata["answer_view_model"]["content_hash"] = "0" * 64
    elif scenario == "file":
        metadata["agent_files"] = AgentFilesEvent(
            run_id="existing",
            session_id=prepared.request.session_id,
            files=[
                dict(
                    artifact_id="analysis",
                    filename="analysis.xlsx",
                    sha256="a" * 64,
                    url="/api/chat/agent-runs/existing/files/analysis",
                )
            ],
        ).model_dump(mode="json")
    prepared = replace(
        prepared,
        history_messages=(
            *prepared.history_messages[:-1],
            replace(previous, structured_result=metadata),
        ),
    )
    if scenario == "newer_without_view":
        newer = replace(
            previous,
            message_id="newer-answer",
            ordinal=previous.ordinal + 1,
            structured_result={NETWORK_MESSAGE_SOURCES_KEY: metadata[NETWORK_MESSAGE_SOURCES_KEY]},
        )
        prepared = replace(prepared, history_messages=(*prepared.history_messages, newer))
    if scenario == "explicit_resource":
        prepared = replace(
            prepared, request=prepared.request.model_copy(update={"resource_ids": ["new-document"]})
        )
    elif scenario == "explicit_unbound_attachment":
        prepared = replace(
            prepared,
            request=prepared.request.model_copy(update={"attachment_refs": ["new-attachment"]}),
        )
    attachments = ()
    if scenario == "explicit_attachment":
        attachments = chat.attachments.resolve(
            actor_id=chat.actor.actor_id,
            session_id=chat.context.conversation_session_id,
            attachment_refs=("att-1",),
        ).manifest_bindings
    selected = collector(chat, prepared, attachments=attachments)
    assert selected.transformation_recommendations == ()
    assert selected.transformation_source_findings == ()
    assert bool(selected.safe_history) == (scenario != "explicit_attachment")


@pytest.mark.parametrize("changed", ["actor", "recipient", "content_hash"])
def test_transformation_recommendations_never_restore_excluded_or_unowned_history(chat, changed):
    prepared, _ = _recommendation_target(chat)
    previous = prepared.history_messages[-1]
    metadata = dict(previous.structured_result)
    saved = metadata[NETWORK_MESSAGE_SOURCES_KEY]
    if changed == "actor":
        saved["context"]["actor_id"] = "other-actor"
    elif changed == "recipient":
        saved["context"]["recipient_set_hash"] = "a" * 64
    else:
        saved["content_hash"] = "b" * 64
    prepared = replace(
        prepared,
        history_messages=(
            *prepared.history_messages[:-1],
            replace(previous, structured_result=metadata),
        ),
    )
    if changed == "recipient":
        selected = collector(chat, prepared)
        assert selected.safe_history == [] and selected.transformation_recommendations == ()
        assert selected.transformation_source_findings == ()
    else:
        with pytest.raises(NetworkPolicyError):
            collector(chat, prepared)


def test_transformation_recommendations_accepts_hash_checked_v2_view(chat):
    from app.domain.agent_run.answer_view_model import KeyFindingsBlockV1, FindingItemV1
    from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
    from app.domain.query_routing.hashing import canonical_sha256
    from app.tests.test_answer_view_model_contract_v2 import _answer

    prepared, body = _recommendation_target(chat)
    view = _answer()[-1]
    citation = view.citations[0]
    binding = view.blocks[0].binding.model_copy(update={"evidence_ids": (citation.evidence_id,)})
    block = KeyFindingsBlockV1(
        block_id="v2-rec",
        order=0,
        binding=binding,
        citation_ids=(citation.citation_id,),
        items=(
            FindingItemV1(
                finding_id="v2-finding",
                text=body,
                statement_kind="recommendation",
                claim_id=binding.claim_ids[0],
                citation_ids=(citation.citation_id,),
                evidence_ids=(citation.evidence_id,),
            ),
            FindingItemV1(
                finding_id="v2-source-finding",
                text="原文事实。",
                statement_kind="fact",
                claim_id=binding.claim_ids[0],
                citation_ids=(citation.citation_id,),
                evidence_ids=(citation.evidence_id,),
            ),
        ),
    )
    payload = view.model_copy(update={"blocks": (block,)}).model_dump(
        mode="json", exclude={"content_hash", "schema_version"}
    )
    view = AnswerViewModelV2.model_validate(
        {
            **payload,
            "schema_version": "answer-view-model.v2",
            "content_hash": canonical_sha256(payload),
        }
    )
    previous = prepared.history_messages[-1]
    prepared = replace(
        prepared,
        history_messages=(
            *prepared.history_messages[:-1],
            replace(
                previous,
                structured_result={
                    **previous.structured_result,
                    "answer_view_model": view.model_dump(mode="json"),
                },
            ),
        ),
    )
    selected = collector(chat, prepared)
    assert selected.transformation_recommendations == (body,)
    assert selected.transformation_source_findings == ("原文事实。",)


def attachment_evidence(h, count=1, *, changed_last_manifest=False):
    resolved = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.context.conversation_session_id,
        attachment_refs=("att-1",),
    )
    binding = resolved.manifest_bindings[0]
    payload = AttachmentChunkFactsPayloadV1(
        excerpts=tuple(
            AttachmentChunkFactV1(
                chunk_id=f"chunk-attachment-{index}",
                segment_id=f"segment-{index}",
                attachment_ref="att-1",
                file_name="att-1.txt",
                text=f"Synthetic attachment paragraph {index}",
                content_hash="f" * 64,
                source_content_hash=binding.content_hash,
                manifest_hash=(
                    "e" * 64
                    if changed_last_manifest and index == count - 1
                    else binding.manifest_hash
                ),
                manifest_schema_version="attachment-analysis-manifest.v1",
                chunk_manifest_hash="d" * 64,
                parser_name="synthetic",
                parser_version="v1",
                chunker_version="attachment-structural-chunker.v1",
                chunk_target_tokens=2000,
                token_estimate=12,
            )
            for index in range(count)
        ),
        manifest_set_hash=resolved.manifest_set_hash,
        chunk_manifest_hashes=("d" * 64,),
        total_chunks=count,
        processed_chunks=count,
    )
    envelope = ingress.result(
        payload=payload,
        tool_call_id="attachment-call",
        node_id="attachment-node",
        capability_id="attachment_full_text_analysis.v1",
        source_kind="temporary_attachment",
        source_id="temporary-chat-attachment-store-v1",
        requirement_id="attachment-requirement",
        evidence_kind="temporary_attachment",
        subject_refs=("att-1",),
    )
    value = envelope.model_dump()
    value["provenance"][0]["source_version"] = resolved.manifest_set_hash
    value["provenance"][0]["snapshot_id"] = None
    value["provenance"] = (
        *value["provenance"],
        value["provenance"][0] | {"source_version": payload.excerpts[0].chunker_version},
    )
    value["freshness"] = Freshness(
        status="not_applicable", reason_code="ATTACHMENT_CONTENT_FRESHNESS_NOT_APPLICABLE"
    ).model_dump()
    envelope = ToolResultEnvelope.model_validate(value)
    bundle = assembler().assemble_bundle(
        admit(envelope),
        (
            EvidenceRequirementSpec(
                requirement_id="attachment-requirement",
                evidence_kind="temporary_attachment",
                subject_refs=("att-1",),
                minimum_distinct_items=1,
            ),
        ),
        built_at=ingress.NOW,
    )
    assert len(bundle.items) == count
    return binding, bundle


@pytest.mark.parametrize("count", [1, 32, 33, 61])
def test_attachment_evidence_resolves_exact_manifest_and_never_uses_chunk_hash(chat, count):
    h = chat
    binding, bundle = attachment_evidence(h, count)
    model_sources = collector(h, attachments=(binding,))
    with model_evidence_observer(model_sources.observe_bundle), model_evidence_scope(bundle):
        selected = model_sources.for_model("attachment_analysis", None)
    assert selected.attachment_bindings == (binding,)
    assert len(selected.input_sources) == 2  # Current question and one attachment, not its chunks.
    assert len(bundle.items) == count  # Deduplicating source identity never removes evidence.
    saved = StoredModelSourcesV1.model_validate(model_sources.completed_sources("Synthetic result"))
    assert saved.sources.attachment_bindings == (binding,)
    with model_evidence_scope(bundle):
        with pytest.raises(NetworkPolicyError, match="source_lineage_unresolved"):
            collector(h).for_model("attachment_analysis", None)
    source = next(item for item in selected.input_sources if item.kind == "attachment")
    assert source.content_hash == binding.content_hash and source.content_hash != "f" * 64
    assert source.version == binding.manifest_hash


def test_repeated_attachment_evidence_still_checks_the_last_chunk_manifest(chat):
    binding, bundle = attachment_evidence(chat, 61, changed_last_manifest=True)
    selected = collector(chat, attachments=(binding,))
    with pytest.raises(NetworkPolicyError, match="source_lineage_unresolved"):
        with model_evidence_observer(selected.observe_bundle), model_evidence_scope(bundle):
            selected.for_model("attachment_analysis", None)


def test_distinct_attachment_binding_limit_is_not_relaxed(chat):
    from pydantic import ValidationError
    from app.application.model_access.model_request_runtime import ModelCallSources

    binding, _ = attachment_evidence(chat)
    bindings = tuple(
        binding.model_copy(update={"attachment_ref": f"att-{index}"}) for index in range(33)
    )
    with pytest.raises(ValidationError, match="at most 32"):
        ModelCallSources(input_sources=(collector(chat).user_source,), attachment_bindings=bindings)


def test_stored_assistant_keeps_document_parents_in_the_next_owned_turn(chat):
    h = chat
    first = collector(h)
    first.for_model("answer", document_pack(h))
    next_prepared = complete(h, first)
    next_context = ResolvedNetworkContextV1.model_validate(
        h.context.model_dump() | {"request_id": "next-request"}
    )
    second = collector(h, next_prepared, next_context)
    selected = second.for_model("answer", None)
    assistant = next(
        message for message in next_prepared.history_messages if message.role == "assistant"
    )
    fact = next(
        item for item in selected.conversation_sources if item.source == message_source(assistant)
    )
    assert h.document_source in fact.parents
    assert message_source(h.prepared.user_message) in fact.parents
    assert h.document_source in selected.input_sources
    assert selected.document_lineages == (h.lineage,)
    h.readable = False
    with pytest.raises(NetworkPolicyError):
        h.sources.source_authorizations(
            _call(h, next_context, second.user_source),
            document_lineages=selected.document_lineages,
            conversation_sources=selected.conversation_sources,
        )


@pytest.mark.parametrize(
    "query",
    [
        "你好，你是谁啊？",
        "解释牛顿第一定律",
        "公司的报销流程是什么？",
        "介绍公司制度并查询订单 RD1234567890",
    ],
)
def test_independent_input_excludes_old_text_and_revoked_sources_together(chat, query):
    h = chat
    first = collector(h)
    first.for_model("answer", document_pack(h))
    prepared = complete(h, first, text=query)
    second = collector(h, prepared)
    h.readable = False
    prompts = []

    def generate(prompt, evidence, **kwargs):
        prompts.append(prompt)
        selected = second.for_model("query_rewrite", evidence)
        assert selected.input_sources == (second.user_source,)
        assert selected.document_lineages == ()
        assert "A grounded synthetic answer" not in prompt
        assert "Initial question" not in prompt
        assert kwargs["max_tokens"] == 128
        return '{"needs_history":false,"confidence":0.99}'

    assert second.select_history(LlmQueryRewriter(SimpleNamespace(generate=generate))) == []
    assert len(prompts) == 1
    assert second.for_model("answer", None).input_sources == (second.user_source,)
    saved = StoredModelSourcesV1.model_validate(second.completed_sources("New answer"))
    assert saved.sources.document_lineages == ()


@pytest.mark.parametrize(
    "query",
    [
        "Follow up",
        "把刚才的结果解释一下",
        "刚才的数字正确吗？",
        "不要读取文件，只解释上面回答的方法。",
        "先不要查询，只改写前面的回答。",
    ],
)
def test_dependent_input_keeps_revoked_history_denied(chat, query):
    h = chat
    first = collector(h)
    first.for_model("answer", document_pack(h))
    second = collector(h, complete(h, first, text=query))
    original = second.base
    h.readable = False
    raw = '{"needs_history":true,"confidence":0.99}'
    assert second.select_history(LlmQueryRewriter(SimpleNamespace(generate=lambda *_, **kw: raw)))
    assert second.base == original
    selected = second.for_model("answer", None)
    with pytest.raises(NetworkPolicyError):
        h.sources.source_authorizations(
            _call(h, h.context, second.user_source),
            document_lineages=selected.document_lineages,
            conversation_sources=selected.conversation_sources,
        )


@pytest.mark.parametrize("chat", ["看看2025年7月销售额"], indirect=True)
@pytest.mark.parametrize(
    "query",
    [
        "改成2024年，月份不变",
        "不要查询，只告诉我你理解的需求",
        "先不要读取文件，不生成文件，也不要查询数据；只解释接下来怎样核对表格内容，简短说明即可。",
        "无需检索，只说明处理方案。",
        "暂时别执行，仅告诉我核对的方法。",
    ],
)
def test_user_condition_edits_exclude_answer_text_and_provenance_together(chat, query):
    h = chat
    first = collector(h)
    first.for_model("answer", document_pack(h))
    prepared = complete(h, first, text=query)
    second = collector(h, prepared)
    h.readable = False
    history = second.select_history(SimpleNamespace(requires_history=lambda _: True))
    assert [(turn.role, turn.content) for turn in history] == [("user", "看看2025年7月销售额")]
    selected = second.for_model("query_rewrite", None)
    assert selected.input_sources == (message_source(h.prepared.user_message), second.user_source)
    assert not selected.document_lineages and h.document_source not in selected.input_sources
    assert all(not fact.parents for fact in selected.conversation_sources)
    saved = StoredModelSourcesV1.model_validate(second.completed_sources("需求解释"))
    assert not saved.sources.document_lineages


@pytest.mark.parametrize(
    "chat", ["查2024年第二季度订单数，按月，只在聊天中展示表格，不生成文件。"], indirect=True
)
def test_chat_history_stream_passes_the_owned_edit_to_routing_without_model_preflight(chat, caplog):
    from app.application.model_access.model_runtime_stream import chat_history_stream
    from app.schemas.events import DoneEvent
    import asyncio

    first = collector(chat)
    prepared = complete(chat, first, text="改成 2025 年。")
    selected = collector(chat, prepared)
    caplog.set_level("INFO", logger="app.application.model_access.chat_model_sources")

    async def downstream(request, *, query_plan_override):
        assert request.message == "改成 2025 年。"
        assert [turn.role for turn in request.history] == ["user"]
        assert query_plan_override.raw_query == request.message
        assert (
            query_plan_override.effective_query
            == "查2025 年第二季度订单数，按月，只在聊天中展示表格，不生成文件。"
        )
        yield DoneEvent(request_id="context-retest", latency_ms=0)

    async def run():
        return [
            e
            async for e in chat_history_stream(
                prepared.request,
                downstream,
                sources=selected,
                query_rewriter=SimpleNamespace(
                    requires_history=lambda _: pytest.fail("known edit needs no model preflight")
                ),
            )
        ]

    assert len(asyncio.run(run())) == 1
    assert f"session_revision={prepared.user_revision} outcome=rewrite" in caplog.text
    assert "订单数" not in caplog.text and "改成 2025 年" not in caplog.text


@pytest.mark.parametrize("chat", ["查询2025年每个月的销售订单数，完整展示。"], indirect=True)
def test_year_edit_after_export_keeps_owned_query_and_file_requirement(chat):
    import asyncio
    from datetime import date

    from app.application.model_access.model_runtime_stream import chat_history_stream
    from app.domain.agent_run.understanding import requested_export_formats
    from app.domain.analytics.time_model import resolve_time_expression
    from app.domain.context.query_plan import EXPLICIT_CONDITION_EDIT
    from app.schemas.events import DoneEvent

    chat.prepared = complete(chat, collector(chat), text="请把刚才的全部月份导出成 Excel。")
    # Complete the owned export turn without reusing its answer as a query source.
    prepared = complete(
        chat, collector(chat), text="改成2024年，其余不变。", correlation="correlation-3"
    )
    selected = collector(chat, prepared)

    async def downstream(request, *, query_plan_override):
        plan = query_plan_override
        assert plan.rule_hit == EXPLICIT_CONDITION_EDIT and plan.raw_query == request.message
        assert [turn.role for turn in request.history] == ["user", "user"]
        query = plan.effective_query
        assert "2025" not in query and "每个月的销售订单数，完整展示" in query
        assert requested_export_formats(query) == ("xlsx",)
        interval = resolve_time_expression(query, reference_date=date(2026, 11, 11)).time_range
        assert (interval.start.isoformat(), interval.end.isoformat()) == (
            "2024-01-01",
            "2024-12-31",
        )
        yield DoneEvent(request_id="context-retest", latency_ms=0)

    async def run():
        return [
            e
            async for e in chat_history_stream(
                prepared.request,
                downstream,
                sources=selected,
                query_rewriter=SimpleNamespace(
                    requires_history=lambda _: pytest.fail("known edit needs no model preflight")
                ),
            )
        ]

    assert len(asyncio.run(run())) == 1


@pytest.mark.parametrize("chat", ["新创碳谷生产什么型号"], indirect=True)
def test_format_followup_keeps_user_topic_without_model_preflight(chat):
    import asyncio

    from app.application.model_access.model_runtime_stream import chat_history_stream
    from app.schemas.events import DoneEvent

    original = chat.prepared.request.message
    chat.prepared = complete(chat, collector(chat), text="再简短一点，只用文字。")
    raw = "改成表格，保留型号、规格和引用。"
    prepared = complete(chat, collector(chat), text=raw, correlation="correlation-3")

    async def downstream(request, *, query_plan_override):
        plan = query_plan_override
        assert plan.raw_query == raw and plan.action == "rewrite"
        assert plan.effective_query == original + "，" + raw
        assert [turn.role for turn in request.history] == ["user", "user"]
        yield DoneEvent(request_id="format-followup", latency_ms=0)

    async def run():
        return [
            e
            async for e in chat_history_stream(
                prepared.request,
                downstream,
                sources=collector(chat, prepared),
                query_rewriter=SimpleNamespace(
                    requires_history=lambda _: pytest.fail("known edit needs no preflight")
                ),
            )
        ]

    assert len(asyncio.run(run())) == 1


@pytest.mark.parametrize("chat", ["查询订单数，同时总结差旅制度。"], indirect=True)
@pytest.mark.parametrize("followup", ["那个", "那个。"])
def test_unresolved_reference_after_two_goals_selects_clarification(chat, followup):
    first = collector(chat)
    selected = collector(chat, complete(chat, first, text=followup))
    selected.select_history(
        SimpleNamespace(
            requires_history=lambda _: pytest.fail(
                "bare ambiguous reference requires clarification"
            )
        )
    )
    assert selected.query_plan_override.action == "clarify"
    assert selected.query_plan_override.effective_query is None


def test_previous_answer_reference_keeps_the_exact_owned_answer(chat):
    earlier, _ = _recommendation_target(chat, query="请另外回答一个问题。")
    second = collector(chat, earlier)
    content = "A grounded synthetic answer"
    chat.messages.complete_turn(
        chat.context.conversation_session_id,
        correlation_id=earlier.correlation_id,
        content=content,
        citations=None,
        request_id=chat.context.request_id,
        expected_revision=earlier.user_revision,
        structured_result={NETWORK_MESSAGE_SOURCES_KEY: second.completed_sources(content)},
    )
    prepared = prepare(chat, "把上一条回答整理成表格。", "correlation-3")
    selected = collector(chat, prepared)
    history = selected.select_history(
        SimpleNamespace(requires_history=lambda _: pytest.fail("known output reference"))
    )
    assert selected.transformation_target_turn is history[-1]
    assert history[-1].content == content


@pytest.mark.parametrize("pending", [True, False])
def test_subject_preflight_only_sees_current_source_and_other_topics_keep_history_policy(
    chat, pending
):
    from app.domain.context.query_plan import QueryPlan

    first = collector(chat)
    first.for_model("answer", document_pack(chat))
    second = collector(chat, complete(chat, first))
    original = second.base
    chat.readable = False

    def prepare():
        selected = second.for_model("query_rewrite", None)
        assert selected.input_sources == (second.user_source,)
        assert selected.document_lineages == ()
        return (
            QueryPlan(
                raw_query="补充主体",
                action="clarify",
                history_scope="none",
                relation_type="ambiguous",
                router_required=False,
                execution_mode="clarification",
            )
            if pending
            else None
        )

    calls = []

    def requires_history(query):
        calls.append(query)
        return True

    history = second.select_history(SimpleNamespace(requires_history=requires_history), prepare)
    if pending:
        assert not history and not calls
        assert second.query_plan_override.conversation_action == "clarify"
        assert second.for_model("answer", None).document_lineages == ()
    else:
        assert history and len(calls) == 1
        assert second.base == original
        selected = second.for_model("answer", None)
        with pytest.raises(NetworkPolicyError):
            chat.sources.source_authorizations(
                _call(chat, chat.context, second.user_source),
                document_lineages=selected.document_lineages,
                conversation_sources=selected.conversation_sources,
            )


@pytest.mark.parametrize(
    "kind,enabled",
    [
        ("record", True),
        ("analysis", True),
        ("identifier", True),
        ("record", False),
        ("semantic", True),
    ],
)
def test_valid_slot_continuation_precedes_a_failing_history_classifier(
    chat, tmp_path, kind, enabled
):
    from app.domain.query_routing.pending_state import PendingRouteResume

    if kind == "semantic":
        from app.tests.test_semantic_task_context import runtime, decision

        service, model, store, sessions, envelope, packet = runtime(
            "查询牌号 Y40 的销售记录，输出数量。", replies=[decision()]
        )
    elif kind in {"record", "identifier"}:
        from app.tests.test_route_clarification_diagnostics import _runtime

        query = (
            "查询牌号 Y40 的销售记录，输出数量。" if kind == "record" else "查询订单，输出交期。"
        )
        service, model, store, sessions, envelope, packet = _runtime(query)
    else:
        from app.tests.test_multi_goal_slot_continuation import _runtime

        service, _, model, store, _, envelope, packet = _runtime(tmp_path)
    service._goal_routing._record_range_lookup_enabled = True
    envelope = envelope.model_copy(
        update={
            "actor_context": envelope.actor_context.model_copy(
                update={"actor_id": chat.context.actor_id}
            ),
            "conversation_context": envelope.conversation_context.model_copy(
                update={"conversation_session_id": chat.context.conversation_session_id}
            ),
        }
    )
    packet = packet.model_copy(
        update={
            "envelope": packet.envelope.model_copy(
                update={"session_id": chat.context.conversation_session_id}
            )
        }
    )
    if kind == "identifier":
        from app.infrastructure.persistence.sqlite_goal_continuation_store import (
            SqliteGoalContinuationStore,
        )
        from app.tests.test_multi_goal_original_context_store import _Secrets

        service._goal_continuation_references = SqliteGoalContinuationStore(
            sessions, _Secrets(), enabled=True
        )
        service._multi_goal_execution_enabled = True
    first_plan = service.plan(envelope=envelope, packet=packet)
    assert first_plan.status == "clarify"
    resume = PendingRouteResume(
        pending_route_state_id=first_plan.clarification.pending_route_state_ref,
        resume_token=first_plan.clarification.resume_token,
    )
    text = {
        "record": "7月份",
        "semantic": "7月份",
        "analysis": "2025年",
        "identifier": "RD12345678",
    }[kind]
    current = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"request_id": "request:follow", "trace_id": "request:follow"}
            ),
            "query_input": envelope.query_input.model_copy(update={"raw_query": text}),
        }
    )
    first = collector(chat)
    first.for_model("answer", document_pack(chat))
    second = collector(chat, complete(chat, first, text=text))
    chat.readable = False
    calls = []

    def generate(*args, **kwargs):
        calls.append(1)
        return "invalid dependency verdict"

    rewriter = LlmQueryRewriter(SimpleNamespace(generate=generate))
    service._goal_routing._record_range_lookup_enabled = enabled

    def prepare_reply():
        return service.prepare_subject_reply(
            envelope=current, continuation=resume, query_rewriter=rewriter
        )

    if not enabled:
        with pytest.raises(HistorySelectionUnavailable):
            second.select_history(rewriter, prepare_reply)
        assert calls == [1]
        return
    assert second.select_history(rewriter, prepare_reply) == []
    assert calls == []
    override = second.query_plan_override
    assert override.rule_hit == "validated_slot_reply"
    assert override.history_scope == "none" and override.effective_query == text
    assert second.for_model("query_rewrite", None).input_sources == (second.user_source,)
    assert second.for_model("answer", None).document_lineages == ()
    assert store.find_open(
        actor_id=current.actor_context.actor_id,
        session_id=current.conversation_context.conversation_session_id,
        now=service._clock(),
    ).token_matches(resume.resume_token)
    from app.domain.context.tool import ConversationContextTool

    def forbidden_replan(*args):
        raise AssertionError("a validated slot reply must not reinterpret chat history")

    follow_packet = ConversationContextTool(
        query_agent=SimpleNamespace(plan=forbidden_replan)
    ).build_packet(
        envelope=packet.envelope.model_copy(
            update={"request_id": "request:follow", "raw_query": text}
        ),
        full_history=second.safe_history,
        query_plan=override,
    )
    result = service.plan(envelope=current, packet=follow_packet, continuation=resume)
    if kind == "identifier":
        assert result.status == "planned", result.reason_codes
        resolved = result.multi_goal_handoff.resolved
        assert len(resolved.candidate.goal_candidates) == 1
        goal = resolved.candidate.goal_candidates[0]
        assert goal.goal_type == "business.order.lookup"
        assert goal.standalone_query.startswith(query) and "RD12345678" in goal.standalone_query
        assert resolved.goal_resolutions[0].missing_requirements == ()
    else:
        assert result.status == "clarify", result.reason_codes
        if kind in {"record", "semantic"}:
            assert "还需要确认年份" in result.clarification.safe_question
        else:
            assert result.clarification.safe_question.startswith("第 2 项")
    assert len(model.calls) == (2 if kind == "semantic" else 1)


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        '{"needs_history":false,"confidence":0.7}',
        # Raw synthetic audit response 09948e39-6daf-4402-84a7-9e93a4225a66; keep the 0.9 gate.
        '```json\n{"needs_history": true, "confidence": 0.8}\n```',
        '{"needs_history":"false","confidence":0.99}',
        '{"needs_history":false,"confidence":true}',
        '{"needs_history":false,"confidence":NaN}',
        '{"needs_history":false,"confidence":0.99,"router_required":false}',
    ],
)
def test_unusable_dependency_verdict_stops_before_reusing_old_sources(chat, raw):
    first = collector(chat)
    first.for_model("answer", document_pack(chat))
    second = collector(chat, complete(chat, first))
    previous = second.base
    calls = []

    def generate(*args, **kwargs):
        calls.append(1)
        return raw

    with pytest.raises(HistorySelectionUnavailable):
        second.select_history(LlmQueryRewriter(SimpleNamespace(generate=generate)))
    assert second.base == second.observed == previous and calls == [1]


def test_selection_policy_denial_restores_sources_and_never_retries(chat):
    first = collector(chat)
    first.for_model("answer", document_pack(chat))
    second = collector(chat, complete(chat, first))
    original = second.base

    def denied(*_, **kwargs):
        raise NetworkPolicyError("egress_destination_denied")

    with pytest.raises(NetworkPolicyError, match="egress_destination_denied"):
        second.select_history(LlmQueryRewriter(SimpleNamespace(generate=denied)))
    assert second.base == second.observed == original


@pytest.mark.parametrize("wrapper", ["{}", "```json\n{}\n```", "```\r\n{}\r\n```"])
@pytest.mark.parametrize("needs_history", [True, False])
def test_dependency_verdict_accepts_one_json_object_with_optional_code_fence(
    wrapper, needs_history
):
    raw = wrapper.format('{"needs_history":' + str(needs_history).lower() + ',"confidence":0.99}')
    model = SimpleNamespace(generate=lambda *_, **kw: raw)
    assert (
        LlmQueryRewriter(model).requires_history("A self-contained synthetic question")
        is needs_history
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("workspace_id", "other"),
        ("conversation_session_id", "other"),
        ("data_profile_version", "other"),
    ],
)
def test_saved_assistant_context_cannot_be_replayed_across_bindings(chat, field, value):
    h = chat
    first = collector(h)
    saved = first.completed_sources("A grounded synthetic answer")
    saved["context"][field] = value
    saved = StoredModelSourcesV1.model_validate(saved).model_dump(mode="json")
    prepared = complete(h, first, metadata=saved)
    with pytest.raises(NetworkPolicyError, match="network_context_changed"):
        collector(h, prepared)


@pytest.mark.parametrize("metadata", [{}, {"schema_version": "unknown"}])
def test_missing_or_invalid_assistant_provenance_is_isolated_not_guessed(chat, metadata):
    first = collector(chat)
    selected = collector(chat, complete(chat, first, metadata=metadata))
    assert selected.safe_history == []
    assert selected.base.input_sources == (selected.user_source,)


def test_refused_completed_turn_does_not_reuse_its_text_or_document_lineage(chat):
    first = collector(chat)
    first.for_model("answer", document_pack(chat))
    saved = first.completed_sources("A governed refusal")
    chat.messages.complete_turn(
        chat.context.conversation_session_id,
        correlation_id=chat.prepared.correlation_id,
        content="A governed refusal",
        citations=None,
        request_id=chat.context.request_id,
        expected_revision=chat.prepared.user_revision,
        structured_result={
            NETWORK_MESSAGE_SOURCES_KEY: saved,
            CONVERSATION_OUTCOME_KEY: stored_conversation_outcome(
                "refused", reason_codes=("SOURCE_ACCESS_DENIED",)
            ),
        },
    )

    prepared = prepare(chat, "Independent next question", "correlation-refused-next")
    selected = collector(chat, prepared)

    assert [item.role for item in prepared.history_messages] == ["user"]
    assert [item.role for item in selected.safe_history] == ["user"]
    assert selected.base.input_sources == (
        message_source(prepared.history_messages[0]),
        selected.user_source,
    )
    assert selected.base.document_lineages == ()


@pytest.mark.parametrize(
    "field,value",
    [("recipient_set_hash", "b" * 64), ("network_binding_revision", 2)],
)
def test_previous_network_binding_history_is_isolated(chat, field, value):
    first = collector(chat)
    saved = first.completed_sources("A grounded synthetic answer")
    saved["context"][field] = value
    metadata = StoredModelSourcesV1.model_validate(saved).model_dump(mode="json")
    selected = collector(chat, complete(chat, first, metadata=metadata))
    assert selected.safe_history == []
    assert selected.base.input_sources == (selected.user_source,)


def test_changed_assistant_text_hash_is_rejected(chat):
    first = collector(chat)
    saved = first.completed_sources("different content")
    prepared = complete(chat, first, metadata=saved)
    with pytest.raises(NetworkPolicyError, match="network_context_changed"):
        collector(chat, prepared)


@pytest.mark.parametrize(
    "change",
    [
        {"role": "assistant"},
        {"delivery_status": "complete"},
        {"ordinal": 99},
        {"content": "other"},
        {"idempotency_key": "turn:old:user"},
    ],
)
def test_current_user_source_must_be_the_actual_pending_server_turn(chat, change):
    prepared = replace(chat.prepared, user_message=replace(chat.prepared.user_message, **change))
    with pytest.raises(NetworkPolicyError, match="network_context_required"):
        collector(chat, prepared)


@pytest.mark.parametrize(
    "field,value",
    [
        ("request_id", "other"),
        ("actor_id", "other"),
        ("release_id", "other"),
        ("data_profile_version", "other"),
        ("source_binding_version", "other"),
    ],
)
def test_governed_bundle_must_match_request_actor_and_runtime_versions(chat, field, value):
    bundle = metrics()
    context = ResolvedNetworkContextV1.model_validate(chat.context.model_dump() | {field: value})
    # Actor mismatch is rejected before Evidence projection by owned history.
    with pytest.raises(NetworkPolicyError):
        selected = collector(chat, context=context)
        with model_evidence_scope(bundle):
            selected.for_model("answer", None)


def test_typed_metric_evidence_and_multiple_tables_retain_distinct_database_roots(chat):
    selected = collector(chat)
    bundle = metrics()
    with model_evidence_observer(selected.observe_bundle), model_evidence_scope(bundle):
        assert current_model_evidence() is bundle
        actual = selected.for_model("answer", None)
        assert any(source.kind == "database_record" for source in actual.input_sources)
    assert current_model_evidence() is None
    from app.schemas.events import TableSourceMeta

    source = TableSourceMeta(
        source_kind="database", source_profile="smoke", source_id="database-fixture"
    )
    selected.observe_event(TableEvent(columns=["count"], rows=[[1]], source=source))
    selected.observe_event(TableEvent(columns=["count"], rows=[[2]], source=source))
    saved = StoredModelSourcesV1.model_validate(selected.completed_sources("Tables"))
    roots = [source for source in saved.sources.input_sources if source.kind == "database_record"]
    assert len(roots) == 3 and len({source.source_id for source in roots}) == 3


def test_table_without_source_does_not_become_admitted_user_input(chat):
    selected = collector(chat)
    selected.observe_event(TableEvent(columns=["count"], rows=[[1]]))
    saved = StoredModelSourcesV1.model_validate(selected.completed_sources("Unknown table"))
    roots = set(saved.sources.input_sources) - set(selected.base.input_sources)
    assert len(roots) == 1
    source = roots.pop()
    assert source.kind == "conversation_turn"
    fact = next(item for item in saved.sources.conversation_sources if item.source == source)
    assert fact.lineage_resolved is False


def test_same_request_id_foreign_actor_bundle_is_rejected(chat, monkeypatch):
    original_refs = ingress.refs

    def foreign_refs():
        request, plan, grant, runtime = original_refs()
        return (
            type(request).model_validate(request.model_dump() | {"actor_id": "foreign-actor"}),
            plan,
            grant,
            runtime,
        )

    monkeypatch.setattr(ingress, "refs", foreign_refs)
    bundle = metrics()
    selected = collector(chat)
    with model_evidence_scope(bundle), pytest.raises(NetworkPolicyError):
        selected.for_model("answer", None)


@pytest.mark.parametrize(
    "purpose", ["knowledge_base_rerank", "knowledge_base_profile", "document_topics"]
)
def test_profile_purposes_remain_explicitly_unavailable_without_profile_lineage(chat, purpose):
    with pytest.raises(NetworkPolicyError, match="source_lineage_unresolved"):
        collector(chat).for_model(purpose, None)
    with (
        model_evidence_scope(metrics()),
        pytest.raises(NetworkPolicyError, match="source_lineage_unresolved"),
    ):
        collector(chat).for_model(purpose, None)


def test_request_bound_summary_is_not_replayed_as_next_turn_model_input(chat):
    from app.domain.network_policy.contracts import SourceVersionRefV1, SourceAuthorizationV1
    from app.application.model_access.model_request_runtime import ModelCallSources

    h = chat
    first = collector(h)
    summary = SourceVersionRefV1(
        kind="analytics_summary", source_id="summary", version="a" * 64, content_hash="b" * 64
    )
    first.observed = ModelCallSources(
        input_sources=(*first.observed.input_sources, summary),
        conversation_sources=(
            *first.observed.conversation_sources,
            SourceAuthorizationV1(
                source=summary,
                in_request_scope=True,
                currently_readable=True,
                lineage_resolved=True,
            ),
        ),
    )
    next_prepared = complete(h, first)
    next_context = ResolvedNetworkContextV1.model_validate(
        h.context.model_dump() | {"request_id": "next-summary-request"}
    )
    second = collector(h, next_prepared, next_context)
    assert any(item.role == "user" for item in second.safe_history)
    assert not any(item.role == "assistant" for item in second.safe_history)
    assert not any(
        item.kind == "analytics_summary" for item in second.for_model("answer", None).input_sources
    )
