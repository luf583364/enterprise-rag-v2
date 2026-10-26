"""Owned SQLite history and typed Evidence source projection, without live models."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.application.chat_model_sources import (
    ChatModelSources,
    NETWORK_MESSAGE_SOURCES_KEY,
    StoredModelSourcesV1,
    message_source,
)
from app.application.model_evidence_scope import (
    current_model_evidence,
    model_evidence_observer,
    model_evidence_scope,
)
from app.application.network_policy_service import NetworkPolicyError
from app.application.server_memory_service import PreparedServerMemory
from app.application.session_message_service import SessionMessageService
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


def collector(h, prepared=None, context=None, attachments=()):
    return ChatModelSources(
        context or h.context,
        prepared or h.prepared,
        h.sources,
        require_owned=h.owned,
        attachments=attachments,
    )


def complete(h, first, *, metadata=None, text="Follow up"):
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
    return prepare(h, text, "correlation-2")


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
    from app.application.model_request_runtime import ModelCallSources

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


@pytest.mark.parametrize("query", ["Follow up", "把刚才的结果解释一下", "刚才的数字正确吗？"])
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
@pytest.mark.parametrize("query", ["改成2024年，月份不变", "不要查询，只告诉我你理解的需求"])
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

    assert prepared.history_messages == ()
    assert selected.safe_history == []
    assert selected.base.input_sources == (selected.user_source,)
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


@pytest.mark.parametrize("purpose", ["knowledge_base_rerank", "knowledge_base_profile"])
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
    from app.application.model_request_runtime import ModelCallSources

    h = chat
    first = collector(h)
    summary = SourceVersionRefV1(kind="analytics_summary", source_id="summary", version="a" * 64, content_hash="b" * 64)
    first.observed = ModelCallSources(
        input_sources=(*first.observed.input_sources, summary),
        conversation_sources=(*first.observed.conversation_sources, SourceAuthorizationV1(
            source=summary, in_request_scope=True, currently_readable=True, lineage_resolved=True,
        )),
    )
    next_prepared = complete(h, first)
    next_context = ResolvedNetworkContextV1.model_validate(h.context.model_dump() | {"request_id": "next-summary-request"})
    second = collector(h, next_prepared, next_context)
    assert any(item.role == "user" for item in second.safe_history)
    assert not any(item.role == "assistant" for item in second.safe_history)
    assert not any(item.kind == "analytics_summary" for item in second.for_model("answer", None).input_sources)
