"""Main-agent candidates through real Goal execution, Evidence, verification and Delivery."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.orchestration.knowledge_agent_exchange import (
    KnowledgeAgentExchange,
    validate_proposals,
)
from app.tests.test_goal_feedback_knowledge_runtime import _setup, _chat, _Completion, NOW
from app.tests.test_route_plan_cutover import _answer_text
from app.schemas.chat import ChatRequest


@pytest.fixture
def anyio_backend():
    return "asyncio"


def prepare(
    tmp_path,
    monkeypatch,
    *,
    source="样本设备公司的主营业务是制造计量设备。",
    persistent=False,
    network=False,
):
    import app.application.orchestration.knowledge_agent_exchange as exchange_module

    if network:
        import app.tests.test_goal_feedback_knowledge_runtime as fixtures
        from app.domain.network_policy.contracts import ResolvedNetworkContextV1
        from app.domain.query_routing.query_envelope import QueryEnvelopeV3

        original = fixtures._query_context

        def query_context(*args, **kwargs):
            candidate, base, packet = original(*args, **kwargs)
            context = ResolvedNetworkContextV1(
                schema_version="resolved-network-context.v1",
                request_id=base.request_context.request_id,
                trace_id=base.request_context.trace_id,
                actor_id=base.actor_context.actor_id,
                auth_session_id=base.actor_context.auth_session_id,
                authorization_revision=base.actor_context.authorization_revision,
                workspace_id="workspace",
                conversation_session_id=base.conversation_context.conversation_session_id,
                network_binding_revision=1,
                answer_method="intranet",
                recipient_set_hash="a" * 64,
                release_id=base.runtime_snapshot.release_id,
                data_profile_version=base.runtime_snapshot.data_profile_version,
                source_binding_version=base.runtime_snapshot.source_binding_version,
                model_access_release_id="model-release",
                network_policy_revision=1,
            )
            return (
                candidate,
                QueryEnvelopeV3(
                    **base.model_dump(exclude={"schema_version"}), network_context=context
                ),
                packet,
            )

        monkeypatch.setattr(fixtures, "_query_context", query_context)
    handoff, runtime, retrieval = _setup(
        tmp_path, monkeypatch, "介绍样本设备公司", source, persistent=persistent
    )

    class Clock(exchange_module.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=5)

    monkeypatch.setattr(exchange_module, "datetime", Clock)
    request = ChatRequest(
        message=handoff.envelope.query_input.raw_query,
        client_correlation_id="knowledge-test",
        expected_session_revision=0,
        session_id=handoff.envelope.conversation_context.conversation_session_id,
    )
    return handoff, runtime, retrieval, request, _Completion(source)


def proposals(snapshot, *, text=None):
    def item(task):
        return next(
            e
            for e in snapshot["material"]["evidence"]
            if e["requirement_id"] == task["requirement_id"]
            and (task["subject_id"] is None or task["subject_id"] in e["subject_refs"])
        )

    return [
        dict(
            requirement_id=t["requirement_id"],
            subject_id=t["subject_id"],
            answer=dict(
                answer_kind="direct_answer",
                missing_conditions=[],
                claims=[
                    dict(
                        text=text or item(t)["text"],
                        subject_id=t["subject_id"],
                        evidence_ids=[item(t)["evidence_id"]],
                        risk_level="low",
                    )
                ],
            ),
        )
        for t in snapshot["material"]["tasks"]
    ]


@pytest.mark.parametrize(
    "label,text,filename,accepted",
    [
        ("样本公司", "该公司生产设备。", "手册.docx", False),
        ("样本公司", "另一家公司生产设备。", "手册.docx", False),
        ("样本公司", "样本公司生产设备。", "手册.docx", True),
        ("手册.docx", "该公司生产设备。", "手册.docx", True),
    ],
)
def test_submission_checks_subject_wording_before_analysis(label, text, filename, accepted):
    snapshot = {
        "material": {
            "tasks": [
                {
                    "requirement_id": "r1",
                    "subject_id": "s1",
                    "subjects": [{"subject_id": "s1", "display_label": label}],
                }
            ],
            "evidence": [
                {
                    "evidence_id": "e1",
                    "requirement_id": "r1",
                    "subject_refs": ["s1"],
                    "file_name": filename,
                    "text": "样本公司生产设备。",
                }
            ],
        }
    }
    draft = proposals(snapshot, text=text)
    if accepted:
        assert validate_proposals(snapshot, draft)[0].answer.claims[0].text == text
    else:
        with pytest.raises(ValueError, match="must explicitly name") as error:
            validate_proposals(snapshot, draft)
        assert label in str(error.value) and "Claim 0" in str(error.value)


@pytest.mark.parametrize("subject_id", ["s1", None])
def test_visible_material_and_submission_share_task_scope(subject_id):
    from copy import deepcopy
    from app.application.orchestration.knowledge_agent_exchange import material_observation

    snapshot = {
        "content_hash": "a" * 64,
        "material": {
            "tasks": [
                {
                    "requirement_id": "r1",
                    "subject_id": subject_id,
                    "subjects": [],
                    "question": "What is its business?",
                }
            ],
            "evidence": [
                dict(
                    evidence_id=eid,
                    requirement_id=req,
                    subject_refs=refs,
                    text="A company makes equipment.",
                    file_name="manual",
                )
                for eid, req, refs in [
                    ("bound", "r1", ["s1"]),
                    ("unbound", "r1", []),
                    ("other", "r1", ["s2"]),
                    ("foreign", "r2", ["s1"]),
                ]
            ],
        },
    }
    before = deepcopy(snapshot)
    visible = material_observation(snapshot)
    expected = ["bound"] if subject_id else ["bound", "unbound", "other"]
    assert [item["evidence_id"] for item in visible["evidence"]] == expected
    finalized = material_observation({**snapshot, "finalization": {"content_hash": "b" * 64}})
    assert finalized["status"] == "delivery_ready" and finalized["evidence"] == visible["evidence"]
    assert snapshot == before
    for eid in ["bound", "unbound", "other", "foreign", "invented"]:
        draft = proposals(snapshot)
        draft[0]["answer"]["claims"][0]["evidence_ids"] = [eid]
        if eid in expected:
            assert validate_proposals(snapshot, draft)
        else:
            with pytest.raises(ValueError, match="EVIDENCE_OUT_OF_SCOPE") as error:
                validate_proposals(snapshot, draft)
            assert eid in str(error.value) and "claim 0" in str(error.value)


def test_two_source_field_tasks_use_one_scoped_instruction_without_changing_evidence():
    from copy import deepcopy
    from app.application.orchestration.knowledge_agent_exchange import material_observation
    from app.domain.agent_run.knowledge_answer_draft import (
        KNOWLEDGE_READING_GUIDANCE,
        PAIRED_FIELDS_GUIDANCE,
    )
    from app.domain.tokens.estimator import estimate_tokens

    question = "根据《建设公告》和《投入使用记录》，分别给出东站与西站的启用日期。"
    subjects = [
        {"subject_id": key, "display_label": name}
        for key, name in [("a", "建设公告.pdf"), ("b", "投入使用记录.docx")]
    ]
    tasks = [
        dict(requirement_id="req", subject_id=s["subject_id"], subjects=subjects, question=question)
        for s in subjects
    ]
    snapshot = {"content_hash": "a" * 64, "material": {"tasks": tasks, "evidence": []}}
    original = deepcopy(snapshot)
    observed = material_observation(snapshot)
    assert snapshot == original and observed["tasks"] == tasks
    assert observed["next_action"].endswith(PAIRED_FIELDS_GUIDANCE)
    assert estimate_tokens(PAIRED_FIELDS_GUIDANCE) <= estimate_tokens(KNOWLEDGE_READING_GUIDANCE)
    for task in tasks:
        task["question"] = "比较《建设公告》和《投入使用记录》全文异同。"
    assert material_observation(snapshot)["next_action"].endswith(KNOWLEDGE_READING_GUIDANCE)


def test_main_agent_gets_existing_overview_guidance_without_mutating_material():
    from app.application.orchestration.knowledge_agent_exchange import material_observation
    from app.domain.agent_run.knowledge_answer_draft import KNOWLEDGE_OVERVIEW_GUIDANCE

    task = {"requirement_id": "r1", "subject_id": "s1", "question": "介绍一下样本公司"}
    snapshot = {"content_hash": "a" * 64, "material": {"tasks": [task], "evidence": []}}
    observation = material_observation(snapshot)
    assert observation["tasks"][0]["answer_guidance"] == KNOWLEDGE_OVERVIEW_GUIDANCE
    assert "answer_guidance" not in task
    assert observation["material_ref"] == snapshot["content_hash"]


@pytest.mark.parametrize("run", [1, 2])
def test_main_agent_reads_ranked_sources_with_current_request_ids_without_changing_checkpoint(run):
    from copy import deepcopy
    from app.application.orchestration.knowledge_agent_exchange import material_observation

    rows, admitted = [], []
    for name, score in [("unscored", None), ("b", 0.75), ("a", 0.75), ("first", 0.9)]:
        eid = f"evidence-{run}-{len(rows)}"
        content = {"file_id": name, "text": name}
        rows.append({"evidence_id": eid, "requirement_id": "r1", "subject_refs": [], **content})
        admitted.append({"evidence_id": eid, "content": {**content, "retrieval_score": score}})
    snapshot = {
        "content_hash": "a" * 64,
        "material": {
            "tasks": [{"question": "Explain", "requirement_id": "r1", "subject_id": None}],
            "evidence": rows if run == 1 else rows[::-1],
        },
        "analysis_request": {"evidence_view": {"items": admitted[::-1]}},
    }
    before = deepcopy(snapshot)
    observed = material_observation(snapshot)["evidence"]
    assert [row["file_id"] for row in observed] == ["first", "a", "b", "unscored"]
    assert [row["evidence_id"] for row in observed] == [
        rows[index]["evidence_id"] for index in (3, 2, 1, 0)
    ]
    assert snapshot == before


@pytest.mark.parametrize("network", [False, True])
@pytest.mark.parametrize("assessment_delay", [0, 2])
def test_native_material_resume_does_not_route_retrieve_or_generate_twice(
    tmp_path, monkeypatch, network, assessment_delay
):
    handoff, runtime, retrieval, request, completion = prepare(
        tmp_path, monkeypatch, network=network
    )
    capture = KnowledgeAgentExchange()
    first = _chat(handoff, runtime, completion, request=request, knowledge_agent_exchange=capture)
    assert capture.snapshot is not None, [e.model_dump() for e in first]
    assert not completion.operations and not _answer_text(first)
    reads = list(retrieval.calls)
    # JSON roundtrip exercises the actual run checkpoint's representation.
    snapshot = json.loads(json.dumps(capture.snapshot))
    if network:
        assert snapshot["planning"]["multi_goal_handoff"]["envelope"][
            "network_context"
        ] == handoff.envelope.network_context.model_dump(mode="json")
    resume = KnowledgeAgentExchange(
        snapshot=snapshot, proposals=validate_proposals(snapshot, proposals(snapshot))
    )
    import app.application.conversation.chat_service as chat

    class Later(chat.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4 + assessment_delay)

    monkeypatch.setattr(chat, "datetime", Later)
    final = _chat(handoff, runtime, completion, request=request, knowledge_agent_exchange=resume)
    assert "制造计量设备" in _answer_text(final), [e.model_dump() for e in final]
    assert retrieval.calls == reads
    assert completion.operations == ["knowledge_verify"]
    assert resume.analysis_request.content_hash == snapshot["analysis_request"]["content_hash"]
    citation_ids = {
        item.citation_id for event in final if event.type == "citations" for item in event.items
    }
    assert citation_ids and citation_ids <= {item["citation_id"] for item in snapshot["citations"]}


def test_material_v2_persists_and_restores_parent_analysis_request(tmp_path, monkeypatch):
    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    capture = KnowledgeAgentExchange()
    _chat(handoff, runtime, completion, request=request, knowledge_agent_exchange=capture)

    snapshot = json.loads(json.dumps(capture.snapshot))
    assert snapshot["schema_version"] == "knowledge-agent-material.v2"
    assert snapshot["analysis_request"]["content_hash"] == capture.analysis_request.content_hash

    restored = KnowledgeAgentExchange(snapshot=snapshot)
    restored.restore(handoff.envelope, request)
    assert restored.analysis_request == capture.analysis_request
    assert retrieval.calls


def test_readmission_rejects_changed_analysis_budget(tmp_path, monkeypatch):
    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    capture = KnowledgeAgentExchange()
    _chat(handoff, runtime, completion, request=request, knowledge_agent_exchange=capture)
    analysis_request = capture.analysis_request
    request_fields = dict(analysis_request)
    request_fields.pop("content_hash")
    request_fields.pop("schema_version")
    request_fields["budget"] = analysis_request.budget.model_copy(update={"max_claims": 7})
    changed_request = type(analysis_request).build(**request_fields)
    snapshot = capture.snapshot
    resume = KnowledgeAgentExchange(snapshot=snapshot, proposals=proposals(snapshot))
    resume.restore(handoff.envelope, request)
    with pytest.raises(PermissionError, match="KNOWLEDGE_MATERIAL_ANALYSIS_CHANGED"):
        resume.admit(resume.planning, resume.outcome, changed_request, fact_partial=False)
    assert not completion.operations


@pytest.mark.parametrize(
    "field",
    [
        "evidence_id",
        "text",
        "source_revision",
        "subject_refs",
        "freshness",
        "temporal_scope",
        "page",
        "source_span",
    ],
)
def test_readmission_still_rejects_changed_evidence_dependencies(tmp_path, monkeypatch, field):
    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)

    class Capture(KnowledgeAgentExchange):
        def admit(self, *args, **kwargs):
            self.admission_args, self.admission_kwargs = args, kwargs
            return super().admit(*args, **kwargs)

    capture = Capture()
    _chat(handoff, runtime, completion, request=request, knowledge_agent_exchange=capture)
    snapshot = json.loads(json.dumps(capture.snapshot))
    drafts = validate_proposals(snapshot, proposals(snapshot))
    snapshot["material"]["evidence"][0][field] = "different dependency"
    resume = KnowledgeAgentExchange(snapshot=snapshot, proposals=drafts)
    with pytest.raises(PermissionError, match="KNOWLEDGE_MATERIAL_DEPENDENCIES_CHANGED"):
        resume.admit(*capture.admission_args, **capture.admission_kwargs)
    assert not completion.operations


@pytest.mark.anyio
@pytest.mark.parametrize(
    "rejected_tool",
    [
        None,
        "fixed_monthly_query",
        "existing_runtime",
        "resume",
        "free_text",
        "repeated_free_text",
        "unsupported_number",
        "semantic_rejection",
        "repeated_semantic_rejection",
        "semantic_resume",
        "invalid_arguments",
    ],
)
async def test_real_agent_graph_owns_candidate_and_reuses_native_results(
    tmp_path, monkeypatch, rejected_tool, entry_tool="search_enterprise_knowledge"
):
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.tests.test_bounded_chat_agent import Adapter, setup
    from app.application.conversation.chat_service import run_chat_stream

    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    if rejected_tool in {"semantic_rejection", "repeated_semantic_rejection", "semantic_resume"}:
        original_complete = completion.complete

        def reject_first(req):
            if not completion.operations or rejected_tool == "repeated_semantic_rejection":
                completion.operations.append(req.operation)
                payload = json.loads(req.prompt.rsplit("\n", 1)[-1])
                return json.dumps(
                    {
                        "decisions": [
                            dict(
                                claim_id=claim["claim_id"],
                                outcome="unsupported",
                                relevance="answers_question",
                                evidence_ids=[],
                            )
                            for claim in payload["CLAIMS"]
                        ]
                    }
                )
            return original_complete(req)

        completion.complete = reject_first
    store, run = setup(tmp_path, request)
    calls = []

    async def legacy(candidate, **kwargs):
        calls.append(kwargs.get("knowledge_agent_exchange"))
        async for event in _chat(
            handoff,
            runtime,
            completion,
            request=candidate,
            entry=run_chat_stream,
            knowledge_agent_exchange=kwargs.get("knowledge_agent_exchange"),
            delivery_view_consumer=kwargs.get("delivery_view_consumer"),
        ):
            yield event

    def turns():
        yield entry_tool, {}
        snapshot = store.read(run)["knowledge_material"]
        if rejected_tool == "resume":
            yield None, RuntimeError("synthetic interrupted model request")
        elif rejected_tool == "invalid_arguments":
            from app.tests.test_bounded_chat_agent import syntax_failure

            yield "submit_knowledge_answer", syntax_failure("submit_knowledge_answer")
        elif rejected_tool == "unsupported_number":
            yield (
                "submit_knowledge_answer",
                {
                    "material_ref": snapshot["content_hash"],
                    "drafts": proposals(snapshot, text="该公司有97家分部。"),
                },
            )
        elif rejected_tool in {
            "semantic_rejection",
            "repeated_semantic_rejection",
            "semantic_resume",
        }:
            yield (
                "submit_knowledge_answer",
                {
                    "material_ref": snapshot["content_hash"],
                    "drafts": proposals(snapshot, text="样本设备公司制造计量设备和通信设备。"),
                },
            )
            if rejected_tool == "semantic_resume":
                yield None, RuntimeError("synthetic interrupted revision")
        elif rejected_tool in {"free_text", "repeated_free_text"}:
            yield None, {"content": "这仍是未核验候选，不能直接交付。"}
            if rejected_tool == "repeated_free_text":
                yield None, {"content": "仍未提交规定的候选。"}
        elif rejected_tool:
            yield (
                rejected_tool,
                (
                    {"rule_id": "sales_order_count"}
                    if rejected_tool == "fixed_monthly_query"
                    else {}
                ),
            )
        yield (
            "submit_knowledge_answer",
            {"material_ref": snapshot["content_hash"], "drafts": proposals(snapshot)},
        )

    adapter = Adapter(turns())
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )
    events = [
        e
        async for e in agent.stream(
            request,
            runtime=SimpleNamespace(resolve=lambda *a: adapter),
            sources=None,
            legacy=legacy,
            query_envelope=handoff.envelope,
            request_id_override="req-1",
        )
    ]
    if rejected_tool in {"resume", "semantic_resume"}:
        assert any(e.type == "error" for e in events)
        store.update(
            run,
            resume=True,
            status="recovering",
            error=None,
            attempt=store.read(run)["attempt"] + 1,
        )
        events = [
            e
            async for e in agent.stream(
                request,
                runtime=SimpleNamespace(resolve=lambda *a: adapter),
                sources=None,
                legacy=legacy,
                query_envelope=handoff.envelope,
                request_id_override="req-1",
            )
        ]
    if rejected_tool == "repeated_free_text":
        assert len(adapter.inputs) == 3 and len(calls) == 1 and retrieval.attempts == 1
        assert not completion.operations and not store.read(run).get("knowledge_drafts")
        assert any(e.type == "error" for e in events)
        assert "这仍是未核验候选" not in _answer_text(events)
        return
    semantic = rejected_tool in {
        "semantic_rejection",
        "repeated_semantic_rejection",
        "semantic_resume",
    }
    assert len(adapter.inputs) == (
        4 if rejected_tool == "semantic_resume" else 3 if rejected_tool else 2
    ) and len(calls) == (3 if semantic else 2)
    assert retrieval.attempts == 1 and completion.operations == ["knowledge_verify"] * (
        2 if semantic else 1
    )
    if rejected_tool == "invalid_arguments":
        messages = adapter.inputs[-1]["messages"]
        assert any(
            "malformed-call" in str(m.get("content")) for m in messages if m["role"] == "assistant"
        )
        assert not any(m.get("tool_call_id") == "malformed-call" for m in messages)
    if semantic:
        assert "claim_index" in str(adapter.inputs[2]["messages"])
        assert "通信设备" in str(adapter.inputs[2]["messages"])
        assert "通信设备" not in _answer_text(events)
    if rejected_tool == "repeated_semantic_rejection":
        assert any(
            e.type == "task_progress" and e.progress.status in {"failed", "refused"} for e in events
        )
        assert not any(
            e.type == "task_progress"
            and e.progress.phase == "delivery"
            and e.progress.status == "completed"
            for e in events
        )
        assert "制造计量设备" not in _answer_text(events)
        return
    assert "制造计量设备" in _answer_text(events), [(e.type, e.model_dump()) for e in events]
    assert events[-1].type == "done" and not any(e.type == "error" for e in events)
    assert store.read(run)["knowledge_drafts"][0]["answer"]["claims"][0]["text"] == completion.text
    assert any("制造计量设备" in str(m) for m in adapter.inputs[1]["messages"])
    if rejected_tool == "unsupported_number":
        assert "unsupported_numbers" in str(adapter.inputs[2]["messages"])
        assert "97" in str(adapter.inputs[2]["messages"])
    operations = store.read(run)["execution_progress"]["operations"]
    assert any(
        t["name"] == entry_tool and t["outcome"] == "evidence_ready"
        for t in store.read(run)["tool_calls"]
    )
    assert any(o["kind"] == "verify" and o["status"] == "completed" for o in operations)


@pytest.mark.parametrize(
    "mutation", ["hash", "version", "session", "request", "evidence", "missing", "duplicate"]
)
def test_checkpoint_and_candidate_binding_fail_closed(tmp_path, monkeypatch, mutation):
    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    capture = KnowledgeAgentExchange()
    _chat(handoff, runtime, completion, request=request, knowledge_agent_exchange=capture)
    snapshot = capture.snapshot
    drafts = proposals(snapshot)
    if mutation in {"evidence", "missing", "duplicate"}:
        if mutation == "evidence":
            drafts[0]["answer"]["claims"][0]["evidence_ids"] = ["other-evidence"]
        if mutation == "missing":
            drafts = []
        if mutation == "duplicate":
            drafts *= 2
        with pytest.raises(ValueError):
            validate_proposals(snapshot, drafts)
    else:
        if mutation == "hash":
            snapshot["material"]["evidence"][0]["text"] = "changed"
        if mutation == "version":
            snapshot["schema_version"] = "unknown-version"
        if mutation == "session":
            request = request.model_copy(update={"session_id": "other-session"})
        if mutation == "request":
            request = request.model_copy(update={"message": "different request"})
        with pytest.raises((ValueError, PermissionError)):
            KnowledgeAgentExchange(snapshot=snapshot, proposals=drafts).restore(
                handoff.envelope, request
            )
    assert completion.operations == []


@pytest.mark.parametrize("outcome", ["unsupported", "unknown", "cancelled", "changed"])
def test_material_cannot_become_success_without_current_approved_answer(
    tmp_path, monkeypatch, outcome
):
    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    capture = KnowledgeAgentExchange()
    _chat(handoff, runtime, completion, request=request, knowledge_agent_exchange=capture)
    snapshot = capture.snapshot
    drafts = proposals(snapshot)
    if outcome == "unknown":
        drafts[0]["answer"] = dict(
            answer_kind="insufficient",
            claims=[],
            missing_conditions=[],
            insufficient_reason="missing_fact",
        )
    if outcome == "unsupported":

        def reject(req):
            completion.operations.append(req.operation)
            assert req.operation == "knowledge_verify"
            payload = json.loads(req.prompt.rsplit("\n", 1)[-1])
            return json.dumps(
                {
                    "decisions": [
                        dict(
                            claim_id=claim["claim_id"],
                            outcome="unsupported",
                            relevance="off_topic",
                            evidence_ids=[],
                        )
                        for claim in payload["CLAIMS"]
                    ]
                }
            )

        completion.complete = reject

    def check():
        if outcome == "cancelled":
            raise RuntimeError("AGENT_CANCELLED")

    resume = KnowledgeAgentExchange(
        snapshot=snapshot, proposals=validate_proposals(snapshot, drafts), check=check
    )
    if outcome == "cancelled":
        with pytest.raises(RuntimeError, match="AGENT_CANCELLED"):
            resume.restore(handoff.envelope, request)
    else:
        if outcome == "changed":
            # A tampered persisted reference is refused before execution or a verifier call.
            snapshot["material"]["evidence"][0]["source_revision"]["document_revision_id"] = (
                "other-version"
            )
            with pytest.raises(ValueError, match="KNOWLEDGE_MATERIAL_CHANGED"):
                resume.restore(handoff.envelope, request)
        else:
            events = _chat(
                handoff, runtime, completion, request=request, knowledge_agent_exchange=resume
            )
            assert "制造计量设备" not in _answer_text(events)
            assert any(e.type == "done" for e in events)
    assert retrieval.attempts == 1


@pytest.mark.anyio
@pytest.mark.parametrize("technical_failure", [False, True])
async def test_no_material_terminal_result_is_replayed_without_second_execution(
    tmp_path, monkeypatch, technical_failure, entry_tool="search_enterprise_knowledge"
):
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.tests.test_bounded_chat_agent import Adapter, setup
    from app.application.conversation.chat_service import run_chat_stream

    handoff, runtime, retrieval, request, completion = prepare(
        tmp_path, monkeypatch, source="", persistent=technical_failure
    )
    calls = []

    async def legacy(candidate, **kwargs):
        calls.append(True)
        async for event in _chat(
            handoff,
            runtime,
            completion,
            request=candidate,
            entry=run_chat_stream,
            knowledge_agent_exchange=kwargs.get("knowledge_agent_exchange"),
        ):
            yield event

    store, run = setup(tmp_path, request)
    adapter = Adapter([(entry_tool, {})])
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )
    events = [
        e
        async for e in agent.stream(
            request,
            runtime=SimpleNamespace(resolve=lambda *a: adapter),
            sources=None,
            legacy=legacy,
            query_envelope=handoff.envelope,
            request_id_override="req-1",
        )
    ]
    assert len(calls) == 1 and not completion.operations
    assert ("知识检索超时" if technical_failure else "未检索到证据") in _answer_text(events)
    assert not store.read(run).get("knowledge_material")


@pytest.mark.parametrize("partial", [False, True])
def test_native_multiple_requirements_keep_independent_outcomes_and_citations(
    tmp_path, monkeypatch, partial
):
    from app.tests import test_multi_goal_runtime_handoff as fixture
    from app.application.orchestration import knowledge_agent_exchange as exchange_module

    class Clock(exchange_module.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=5)

    monkeypatch.setattr(exchange_module, "datetime", Clock)
    original_collect = fixture._collect
    captures = []

    def collect(request, **kwargs):
        request = request.model_copy(
            update={
                "session_id": kwargs["query_envelope"].conversation_context.conversation_session_id
            }
        )
        capture = KnowledgeAgentExchange()
        original_collect(request, **kwargs, knowledge_agent_exchange=capture)
        assert capture.snapshot is not None
        snapshot = json.loads(json.dumps(capture.snapshot))
        captures.append(snapshot)
        # No downstream answer generator is allowed to run during the resumed phase.
        completion = kwargs["goal_knowledge_strategy"]._completion.completion
        complete = completion.complete

        def verify_only(req):
            assert req.operation != "knowledge_answer"
            return complete(req)

        completion.complete = verify_only
        return original_collect(
            request,
            **kwargs,
            knowledge_agent_exchange=KnowledgeAgentExchange(
                snapshot=snapshot, proposals=validate_proposals(snapshot, proposals(snapshot))
            ),
        )

    monkeypatch.setattr(fixture, "_collect", collect)
    if partial:
        fixture.test_chat_partially_delivers_only_independent_verified_goal(
            tmp_path, monkeypatch, True
        )
    else:
        # The Agent publishes the first phase as its tool progress; this helper checks the resumed result only.
        fixture.test_chat_delivers_only_verified_goal_claims_with_original_citations(
            tmp_path, monkeypatch, False
        )
    assert len(captures) == 1
    assert len(captures[0]["material"]["tasks"]) == (1 if partial else 2)


def test_subject_specific_material_keeps_subject_binding_and_existing_verifier(
    tmp_path, monkeypatch
):
    import app.application.conversation.chat_service as chat
    from app.application.analysis.knowledge_semantic_analysis import KnowledgeQuestionAnswerStrategy
    from app.application.orchestration import knowledge_agent_exchange as exchange_module
    from app.tests.test_route_plan_cutover import _FixedRoutePlanService, _collect
    from app.tests.test_semantic_task_context import proposal

    query = "介绍合成青栖设备集团"
    source = "合成青栖设备集团的主营业务是计量设备制造。"
    candidate = proposal(query, "knowledge.question_answer", output="answer")
    candidate["requirements"][0]["subjects"] = [
        {"subject_id": "company", "label": "合成青栖设备集团", "needs_identity_confirmation": False}
    ]
    handoff, runtime, retrieval = _setup(
        tmp_path, monkeypatch, query, source, compact_candidates=[candidate], workspace="auto"
    )
    runtime._business_date_reader = SimpleNamespace(active_date_for=lambda _: NOW.date())
    runtime._knowledge_content_topic_match_v1 = True

    class Clock(exchange_module.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=5)

    monkeypatch.setattr(exchange_module, "datetime", Clock)
    monkeypatch.setattr(_FixedRoutePlanService, "subject_clarification_enabled", True)
    request = ChatRequest(
        message=query, session_id=handoff.envelope.conversation_context.conversation_session_id
    )
    settings = chat.get_settings()
    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(update={"goal_analysis_quality_v1": True})
        ),
    )

    class Completion(_Completion):
        def complete(self, request):
            if "ANSWER_COVERAGE" in request.prompt:
                self.operations.append(request.operation)
                payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
                assert payload["USER_QUESTION"] == query
                ids = [c["claim_id"] for c in payload["CLAIMS"]]
                return json.dumps(
                    {
                        "outcome": "complete",
                        "claim_ids": ids,
                        "overview_support": {point: ids for point in payload["OVERVIEW_POINTS"]},
                    }
                )
            return super().complete(request)

    completion = Completion(source)

    def invoke(request, **kwargs):
        kwargs["goal_knowledge_strategy"] = KnowledgeQuestionAnswerStrategy(
            completion, subject_clarification_v1=True
        )
        return _collect(request, **kwargs, goal_fact_partial_delivery_enabled=True)

    capture = KnowledgeAgentExchange()
    _chat(
        handoff,
        runtime,
        completion,
        request=request,
        entry=invoke,
        knowledge_agent_exchange=capture,
    )
    assert capture.snapshot is not None and not completion.operations
    assert all(t["subject_id"] for t in capture.snapshot["material"]["tasks"])
    drafts = proposals(capture.snapshot)
    events = _chat(
        handoff,
        runtime,
        completion,
        request=request,
        entry=invoke,
        knowledge_agent_exchange=KnowledgeAgentExchange(
            snapshot=capture.snapshot, proposals=validate_proposals(capture.snapshot, drafts)
        ),
    )
    assert source in _answer_text(events), [e.model_dump() for e in events]
    assert retrieval.attempts == 1 and completion.operations == [
        "knowledge_verify",
        "knowledge_verify",
    ]
    drafts[0]["answer"]["claims"][0]["subject_id"] = "another-subject"
    with pytest.raises(ValueError, match="SUBJECT_MISMATCH"):
        validate_proposals(capture.snapshot, drafts)


@pytest.mark.anyio
@pytest.mark.parametrize("selection_enabled", [False, True])
async def test_prior_query_file_is_preserved_with_new_factory_and_compatibility_selection(
    tmp_path, monkeypatch, selection_enabled
):
    from functools import partial
    from io import BytesIO
    from openpyxl import load_workbook
    from app.tests import test_bounded_chat_agent as graph
    from app.tests import test_bounded_query_delivery as query_fixture

    monkeypatch.setattr(
        graph,
        "BoundedChatAgent",
        partial(graph.BoundedChatAgent, knowledge_exchange_factory=KnowledgeAgentExchange),
    )
    if selection_enabled:
        await query_fixture.test_query_then_knowledge_keeps_exact_excel_and_preceding_result(
            tmp_path, monkeypatch, False
        )
        return
    state, _, events, agent = await graph.run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", query_fixture.args(excel=True)),
            ("search_enterprise_knowledge", {}),
            (None, {"content": "不得重放已执行的请求。"}),
        ],
        query=query_fixture.old_query,
        chat_request=query_fixture.question(
            "查询2025年前两个月订单数，生成Excel，再结合企业制度解释。"
        ),
    )
    assert state["completion_limited"] and len(state["files"]) == 1
    assert not state.get("knowledge_material")
    artifact = state["files"][0]
    data = (agent.store.path(agent.run_id) / (artifact["artifact_id"] + ".xlsx")).read_bytes()
    workbook = load_workbook(BytesIO(data), read_only=True)
    try:
        assert list(workbook["月度数据"].values) == [
            ("month", "count"),
            ("2025-01", 10),
            ("2025-02", 20),
        ]
    finally:
        workbook.close()
    assert artifact["url"] in _answer_text(events)
    assert state["execution_progress"]["status"] == "limited"


@pytest.mark.anyio
async def test_complex_runtime_entry_returns_knowledge_to_the_same_agent(tmp_path, monkeypatch):
    await test_real_agent_graph_owns_candidate_and_reuses_native_results(
        tmp_path, monkeypatch, None, "existing_runtime"
    )


@pytest.mark.anyio
@pytest.mark.parametrize("technical_failure", [False, True])
async def test_complex_runtime_terminal_keeps_no_evidence_distinct_from_failure(
    tmp_path, monkeypatch, technical_failure
):
    await test_no_material_terminal_result_is_replayed_without_second_execution(
        tmp_path, monkeypatch, technical_failure, "existing_runtime"
    )
