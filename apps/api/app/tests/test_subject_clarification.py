"""Subject intent is resumable; its selection never supplies answer evidence."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.domain.agent_run.understanding import SubjectMentionV1
from app.domain.evidence.subject_clarification import SubjectClarificationEvidenceV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.pending_state import PendingRouteResume
from app.domain.query_routing.query_envelope import RequestedResources
from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_slot_continuation import _reply
from app.tests import test_multi_goal_route_entry_v1 as fixtures
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.decisions import default_admission_policy
from app.application.evidence.subject_clarification_evidence import (
    build_subject_clarification_evidence,
)
from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime, _Retrieval


def _choose(service, envelope, packet, clarification, option_id, request_id):
    current = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"request_id": request_id, "trace_id": request_id}
            ),
            "query_input": envelope.query_input.model_copy(
                update={"raw_query": "客户端显示文字不作为主体依据"}
            ),
        }
    )
    packet = packet.model_copy(
        update={
            "envelope": packet.envelope.model_copy(
                update={"request_id": request_id, "raw_query": current.query_input.raw_query}
            )
        }
    )
    return service.plan(
        envelope=current,
        packet=packet,
        continuation=PendingRouteResume(
            pending_route_state_id=clarification.pending_route_state_ref,
            resume_token=clarification.resume_token,
            selected_option_id=option_id,
        ),
    )


def _govern(handoff, outcome, assessed_at=NOW + timedelta(seconds=4)):
    assembler = EvidenceAssembler(default_normalizer_registry())
    context = outcome.admission_context
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=assessed_at,
        admission_context=context,
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=context.runtime_ref.policy_snapshot_version
        )
    ).admit_goal_documents(
        processing,
        admission_context=context,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=assessed_at,
    )
    governance = assembler.assemble_goal_governance(processing, admission, context, handoff.route)
    return processing, admission, governance


def _setup(tmp_path, monkeypatch, query="查询样本企业的负责人"):
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixtures

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(fixtures, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixtures, "_GOAL_REGISTRY", registry)

    def case():
        candidate, envelope, packet = _query_context(((query, "knowledge.question_answer"),))
        goal = candidate.goal_candidates[0].model_copy(
            update={
                "subject_mentions": (
                    SubjectMentionV1(
                        subject_id="company", label="样本企业", needs_identity_confirmation=True
                    ),
                )
            }
        )
        candidate = candidate.model_copy(update={"goal_candidates": (goal,)})
        envelope = envelope.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped", knowledge_base_ids=("kb-a",)
                )
            }
        )
        return candidate, envelope, packet

    monkeypatch.setattr(fixtures, "_case", case)
    _, service, model, store, envelope, packet = fixtures._runtime(tmp_path, enabled=True)
    service._multi_goal_execution_enabled = True
    service._subject_clarification_v1 = True
    service._clock = lambda: NOW + timedelta(seconds=3)
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "planned", first.reason_codes
    handoff = first.multi_goal_handoff
    goal = handoff.route.goals[0]
    proof = SubjectClarificationEvidenceV1.build(
        request_id=handoff.grant.request_id,
        actor_id=handoff.grant.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        goal_id=goal.goal_id,
        requirement_id=goal.requirement_id,
        subject_id="company",
        route_hash=canonical_sha256(handoff.route),
        grant_hash=handoff.grant.grant_hash,
        governance_hash="a" * 64,
        release_id=handoff.grant.release_id,
        reason="unresolved_subject",
        expires_at=handoff.grant.expires_at,
    )
    return service, model, store, envelope, packet, handoff, proof


def test_manual_subject_resumes_original_goal_and_consumes_once(tmp_path, monkeypatch):
    service, model, store, envelope, packet, handoff, proof = _setup(tmp_path, monkeypatch)
    packet = packet.model_copy(
        update={
            "query_plan": packet.query_plan.model_copy(
                update={"conversation_action": "continue_topic"}
            )
        }
    )
    clarification = service.open_subject_clarification(
        handoff=handoff, proof=proof, now=NOW + timedelta(seconds=2)
    )
    assert clarification.subject_choice.options == ()
    result = SimpleNamespace(clarification=clarification)
    resumed = _reply(
        service,
        envelope,
        packet,
        result,
        request_id="request:subject-reply",
        text="样本科技有限公司",
    )
    assert resumed.status == "planned", resumed.reason_codes
    current = resumed.multi_goal_handoff
    assert current.route.goals[0].subjects[0].display_label == "样本科技有限公司"
    assert current.route.goals[0].requirement_id == handoff.route.goals[0].requirement_id
    assert "负责人" in current.route.goals[0].standalone_query
    assert len(model.calls) == 1
    duplicate = _reply(
        service, envelope, packet, result, request_id="request:duplicate", text="样本科技有限公司"
    )
    assert duplicate.status == "failed"


def test_flag_off_and_foreign_session_cannot_use_pending(tmp_path, monkeypatch):
    service, _, store, envelope, packet, handoff, proof = _setup(tmp_path, monkeypatch)
    service._subject_clarification_v1 = False
    assert service.open_subject_clarification(handoff=handoff, proof=proof, now=NOW) is None
    service._subject_clarification_v1 = True
    clarification = service.open_subject_clarification(
        handoff=handoff, proof=proof, now=NOW + timedelta(seconds=2)
    )
    other = envelope.model_copy(
        update={
            "conversation_context": envelope.conversation_context.model_copy(
                update={"conversation_session_id": "session:other"}
            )
        }
    )
    result = _reply(
        service,
        other,
        packet,
        SimpleNamespace(clarification=clarification),
        request_id="request:foreign",
        text="样本科技有限公司",
    )
    assert result.status == "failed"


@pytest.mark.anyio
async def test_pending_reply_precedes_history_and_restores_goal_after_incomplete_reply(
    tmp_path, monkeypatch
):
    from app.application.model_access.model_runtime_stream import chat_history_stream
    from app.domain.context.rewriter import LlmQueryRewriter
    from app.schemas.chat import ChatRequest

    service, model, store, envelope, packet, handoff, proof = _setup(tmp_path, monkeypatch)
    question = service.open_subject_clarification(
        handoff=handoff, proof=proof, now=NOW + timedelta(seconds=2)
    )
    results = []
    for index, (text, kind) in enumerate(
        (("材料公司的负责人", '{"kind":"incomplete"}'), ("样本科技有限公司", '{"kind":"subject"}'))
    ):
        request_id = f"request:reply-{index}"
        current = envelope.model_copy(
            update={
                "request_context": envelope.request_context.model_copy(
                    update={"request_id": request_id, "trace_id": request_id}
                ),
                "query_input": envelope.query_input.model_copy(update={"raw_query": text}),
            }
        )
        resume = PendingRouteResume(
            pending_route_state_id=question.pending_route_state_ref,
            resume_token=question.resume_token,
        )

        def generate(prompt, evidence, **kwargs):
            assert "Initial question" not in prompt
            assert (
                "查询样本企业的负责人" not in prompt
            )  # No original or retrieved text in this classifier.
            assert text in prompt
            return kind

        rewriter = LlmQueryRewriter(SimpleNamespace(generate=generate))

        async def events(request, *, query_plan_override):
            assert request.history == []
            actual_packet = packet.model_copy(
                update={
                    "query_plan": query_plan_override,
                    "envelope": packet.envelope.model_copy(
                        update={"request_id": request_id, "raw_query": text}
                    ),
                }
            )
            results.append(
                service.plan(envelope=current, packet=actual_packet, continuation=resume)
            )
            if False:
                yield

        request = ChatRequest(
            message=text,
            session_id=current.conversation_context.conversation_session_id,
            history=[{"role": "user", "content": "unrelated old attachment"}],
            clarification_resume=resume,
        )
        async for _ in chat_history_stream(
            request,
            events,
            sources=None,
            query_rewriter=rewriter,
            prepare_subject_reply=lambda: service.prepare_subject_reply(
                envelope=current, continuation=resume, query_rewriter=rewriter
            ),
        ):
            pass
        if index == 0:
            assert results[-1].status == "clarify"
            question = results[-1].clarification
    assert results[-1].status == "planned", results[-1].reason_codes
    goal = results[-1].multi_goal_handoff.route.goals[0]
    assert "负责人" in goal.standalone_query
    assert goal.subjects[0].display_label == "样本科技有限公司"
    assert goal.requirement_id == handoff.route.goals[0].requirement_id
    assert len(model.calls) == 1


@pytest.mark.parametrize("raw", ['"other"', '"incomplete"', "not json"])
def test_pending_reply_preserves_new_topic_and_uncertain_boundary(tmp_path, monkeypatch, raw):
    from app.domain.context.rewriter import LlmQueryRewriter

    service, _, store, envelope, packet, handoff, proof = _setup(tmp_path, monkeypatch)
    question = service.open_subject_clarification(
        handoff=handoff, proof=proof, now=NOW + timedelta(seconds=2)
    )
    resume = PendingRouteResume(
        pending_route_state_id=question.pending_route_state_ref, resume_token=question.resume_token
    )
    current = envelope.model_copy(
        update={
            "query_input": envelope.query_input.model_copy(
                update={"raw_query": "介绍另一家科技有限公司"}
            )
        }
    )

    def prepare():
        return service.prepare_subject_reply(
            envelope=current,
            continuation=resume,
            query_rewriter=LlmQueryRewriter(SimpleNamespace(generate=lambda *args, **kwargs: raw)),
        )

    if raw == "not json":
        from app.domain.context.query_plan import HistorySelectionUnavailable

        with pytest.raises(HistorySelectionUnavailable):
            prepare()
    else:
        plan = prepare()
        assert plan is None if raw == '"other"' else plan.conversation_action == "clarify"
    # Preflight never consumes or rotates a pending token.
    assert store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW + timedelta(seconds=3),
    ).token_matches(resume.resume_token)


@pytest.mark.parametrize("kind", ["subject", "incomplete", "other"])
@pytest.mark.parametrize(
    "shape", ['{{"kind":"{}"}}', '"{}"', "{}", '```json\r\n{{"kind":"{}"}}\r\n```']
)
def test_subject_reply_accepts_only_complete_enum_formats(kind, shape):
    from app.domain.context.rewriter import LlmQueryRewriter

    def generate(prompt, evidence, **kwargs):
        assert '{"kind":"subject"}' in prompt
        assert "只有 kind 字段" in prompt
        return shape.format(kind)

    assert (
        LlmQueryRewriter(SimpleNamespace(generate=generate)).subject_reply_kind("样本科技有限公司")
        == kind
    )


@pytest.mark.parametrize(
    "raw,truncated",
    [
        ('{"kind":"subject","extra":true}', False),
        ('{"kind":true}', False),
        ('["subject"]', False),
        ("subject because...", False),
        ("", False),
        ('{"kind":"subject"}', True),
        ('{"kind":"unknown"}', False),
    ],
)
def test_invalid_subject_reply_does_not_invent_a_selection(raw, truncated):
    from app.domain.context.rewriter import LlmQueryRewriter
    from app.domain.context.query_plan import SubjectReplySelectionUnavailable

    def generate(*args, **kwargs):
        kwargs["usage_sink"]["finish_reason"] = "length" if truncated else "stop"
        return raw

    with pytest.raises(SubjectReplySelectionUnavailable):
        LlmQueryRewriter(SimpleNamespace(generate=generate)).subject_reply_kind("样本科技有限公司")


@pytest.mark.anyio
async def test_subject_classifier_failure_is_distinct_and_terminal():
    from app.application.model_access.model_runtime_stream import model_runtime_stream
    from app.domain.context.query_plan import SubjectReplySelectionUnavailable
    from app.schemas.events import ErrorEvent, DoneEvent

    async def failed():
        raise SubjectReplySelectionUnavailable()
        yield

    events = [
        event
        async for event in model_runtime_stream(
            failed(), runtime=None, request_id="request:invalid-subject-output"
        )
    ]
    assert (
        len(events) == 2 and isinstance(events[0], ErrorEvent) and isinstance(events[1], DoneEvent)
    )
    assert events[0].code == "QUERY_SUBJECT_REPLY_SELECTION_UNAVAILABLE"
    assert "历史依赖" not in events[0].message


@pytest.mark.parametrize(
    "change", ["expired", "actor", "release", "authorization", "disabled", "forged"]
)
def test_subject_resume_rejects_stale_or_changed_authority(tmp_path, monkeypatch, change):
    service, _, _, envelope, packet, handoff, proof = _setup(tmp_path, monkeypatch)
    clarification = service.open_subject_clarification(
        handoff=handoff, proof=proof, now=NOW + timedelta(seconds=2)
    )
    if change == "expired":
        service._clock = lambda: clarification.expires_at + timedelta(seconds=1)
    elif change == "disabled":
        service._subject_clarification_v1 = False
    elif change in {"actor", "authorization"}:
        field = "actor_id" if change == "actor" else "authorization_revision"
        envelope = envelope.model_copy(
            update={"actor_context": envelope.actor_context.model_copy(update={field: "changed"})}
        )
    elif change == "release":
        envelope = envelope.model_copy(
            update={
                "runtime_snapshot": envelope.runtime_snapshot.model_copy(
                    update={"release_id": "changed"}
                )
            }
        )
    elif change == "forged":
        clarification = clarification.model_copy(update={"resume_token": "f" * 32})

    def forbidden_classifier(_):
        raise AssertionError("invalid pending state must not invoke a model")

    service.prepare_subject_reply(
        envelope=envelope,
        continuation=PendingRouteResume(
            pending_route_state_id=clarification.pending_route_state_ref,
            resume_token=clarification.resume_token,
        ),
        query_rewriter=SimpleNamespace(subject_reply_kind=forbidden_classifier),
    )
    result = _reply(
        service,
        envelope,
        packet,
        SimpleNamespace(clarification=clarification),
        request_id="request:invalid",
        text="样本科技有限公司",
    )
    assert result.status == "failed"
    assert result.multi_goal_handoff is None


def test_unclear_reply_rotates_token_and_new_topic_closes_pending(tmp_path, monkeypatch):
    service, model, store, envelope, packet, handoff, proof = _setup(tmp_path, monkeypatch)
    clarification = service.open_subject_clarification(
        handoff=handoff, proof=proof, now=NOW + timedelta(seconds=2)
    )
    unclear = packet.model_copy(
        update={
            "query_plan": packet.query_plan.model_copy(update={"conversation_action": "clarify"})
        }
    )
    result = _reply(
        service,
        envelope,
        unclear,
        SimpleNamespace(clarification=clarification),
        request_id="request:unclear",
        text="不确定",
    )
    assert result.status == "clarify", result.reason_codes
    assert result.clarification.resume_token != clarification.resume_token
    assert result.clarification.expires_at == clarification.expires_at
    assert result.clarification.attempt == 2
    old = _reply(
        service,
        envelope,
        packet,
        SimpleNamespace(clarification=clarification),
        request_id="request:old",
        text="样本科技有限公司",
    )
    assert old.status == "failed"
    # A standalone topic uses the ordinary interpreter and closes the old intent.
    _reply(
        service,
        envelope,
        packet,
        result,
        request_id="request:new-topic",
        text="介绍另一家科技有限公司",
    )
    assert len(model.calls) == 2
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=NOW + timedelta(seconds=3),
        )
        is None
    )


@pytest.mark.anyio
@pytest.mark.parametrize("all_subjects", [False, True])
async def test_authorized_options_all_and_manual_use_fresh_evidence(
    tmp_path, monkeypatch, all_subjects
):
    service, _, pending_store, envelope, packet, _, _ = _setup(tmp_path, monkeypatch)
    original_retrieve = _Retrieval.retrieve_raw

    def retrieve(self, *args, **kwargs):
        result = original_retrieve(self, *args, **kwargs)
        result.pack.items[
            0
        ].text = (
            "公司名称：样本科技有限公司；负责人：甲。\n公司名称：样本材料有限公司；负责人：乙。"
        )
        return result

    monkeypatch.setattr(_Retrieval, "retrieve_raw", retrieve)
    handoff, runtime, retrieval, tool = _handoff_runtime(tmp_path)
    source = tool._snapshots._source
    source.read_authorized_release_records = lambda ids: tuple(
        record for record in source.records if record.knowledge_base.kb_id in ids
    )
    runtime._knowledge_undated_content_v1 = True
    runtime._knowledge_content_topic_match_v1 = True
    runtime._subject_clarification_v1 = True
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )
    from app.tests.test_multi_goal_original_context_store import _Secrets

    runtime._goal_continuations = SqliteGoalContinuationStore(
        pending_store._sessions, _Secrets(), enabled=True
    )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=3, max_elapsed_ms=20000)
    processing, admission, governance = _govern(handoff, outcome)
    proof = build_subject_clarification_evidence(
        handoff,
        outcome,
        processing=processing,
        admission=admission,
        governance=governance,
        assessed_at=NOW + timedelta(seconds=4),
    )
    assert proof is not None
    assert [s.option.label for s in proof.sources] == ["样本科技有限公司", "样本材料有限公司"]
    selected_goals = []
    for click in (True, False):
        question = service.open_subject_clarification(
            handoff=handoff, proof=proof, now=NOW + timedelta(seconds=4)
        )
        service._clock = lambda: NOW + timedelta(seconds=5)
        if click:
            forged = _choose(
                service, envelope, packet, question, "invented", "request:forged-option"
            )
            assert forged.status == "failed"
            picked = _choose(
                service,
                envelope,
                packet,
                question,
                proof.sources[0].option.option_id,
                "request:click",
            )
        else:
            picked = _reply(
                service,
                envelope,
                packet,
                SimpleNamespace(clarification=question),
                request_id="request:manual",
                text=proof.sources[0].option.label,
            )
        assert picked.status == "planned", picked.reason_codes
        selected_goals.append(picked.multi_goal_handoff.route.goals)
    assert selected_goals[0] == selected_goals[1]
    clarification = service.open_subject_clarification(
        handoff=handoff, proof=proof, now=NOW + timedelta(seconds=4)
    )
    service._clock = lambda: NOW + timedelta(seconds=5)
    result = _reply(
        service,
        envelope,
        packet,
        SimpleNamespace(clarification=clarification),
        request_id="request:all",
        text="都看一下" if all_subjects else proof.sources[0].option.label,
    )
    assert result.status == "planned", result.reason_codes
    resumed = result.multi_goal_handoff
    expected_sources = proof.sources if all_subjects else proof.sources[:1]
    assert [s.display_label for s in resumed.route.goals[0].subjects] == [
        s.option.label for s in expected_sources
    ]
    runtime._clock = lambda: NOW + timedelta(seconds=6)
    runtime._executor._clock = lambda: NOW + timedelta(seconds=6)
    runtime._goal_compiler._resolver._clock = lambda: NOW + timedelta(seconds=6)
    tool._clock = lambda: NOW + timedelta(seconds=6)
    tool._tool._clock = lambda: NOW + timedelta(seconds=6)
    tool._snapshots._clock = lambda: NOW + timedelta(seconds=6)
    again = await runtime.execute_goal_handoff(resumed, max_calls=3, max_elapsed_ms=20000)
    assert again.admission_context.schema_version == "goal-document-admission-context.v6"
    assert len(again.admission_context.content_subject_matches) == len(expected_sources)
    processing, admission, governance = _govern(resumed, again, NOW + timedelta(seconds=6))
    assert governance.sufficiency == "sufficient"
    assembler = EvidenceAssembler(default_normalizer_registry())
    view = assembler.build_goal_document_evidence_view(
        processing,
        admission,
        again.admission_context,
        resumed.route,
        governance,
        resumed.grant,
        built_at=NOW + timedelta(seconds=6),
    )
    from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
    from app.application.analysis.goal_analysis_handoff import build_goal_analysis_request
    from app.application.analysis.goal_document_analysis import analyze_goal_documents
    from app.application.analysis.knowledge_semantic_analysis import (
        KnowledgeQuestionAnswerStrategy,
        KnowledgeSemanticEntailmentVerifier,
    )
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.tests.test_knowledge_semantic_analysis import Completion
    import json

    status = build_goal_evidence_status_batch(
        resumed.route,
        again.compilation,
        again.batch,
        resumed.grant,
        assessed_at=NOW + timedelta(seconds=6),
        processing=processing,
        admission=admission,
        admission_context=again.admission_context,
        governance=governance,
        view=view,
        scopes=again.knowledge_scopes,
    )
    request = build_goal_analysis_request(
        resumed.route,
        resumed.grant,
        status,
        view,
        AnalysisBudget(
            max_claims=8, max_comparison_cells=8, max_output_tokens=2048, max_duration_ms=5000
        ),
        handoff_at=NOW + timedelta(seconds=6),
    )

    def answer(_):
        return json.dumps(
            {
                "answer_kind": "direct_answer",
                "missing_conditions": [],
                "claims": [
                    {
                        "text": f"资料记载，{s.display_label}的负责人为{name}。",
                        "subject_id": s.subject_id,
                        "evidence_ids": [
                            item.evidence_id
                            for item in view.items
                            if s.subject_id in item.subject_refs
                        ],
                        "risk_level": "high",
                    }
                    for s, name in zip(
                        resumed.route.goals[0].subjects,
                        ("甲", "乙")[: len(expected_sources)],
                        strict=True,
                    )
                ],
            },
            ensure_ascii=False,
        )

    def verify(call):
        payload = json.loads(call.prompt.split("\n", 1)[1])
        assert payload["REQUESTED_SUBJECTS"] == [
            {"subject_id": f"model-subject-{i}", "label": s.display_label}
            for i, s in enumerate(resumed.route.goals[0].subjects, 1)
        ]
        assert all(len(c["subject_refs"]) == 1 for c in payload["CLAIMS"])
        return json.dumps(
            {
                "decisions": [
                    {
                        "claim_id": c["claim_id"],
                        "outcome": "supported",
                        **({"checks": ["supported"] * len(c["parts"])} if "parts" in c else {}),
                        "relevance": "answers_question",
                        "evidence_ids": c["evidence_ids"],
                    }
                    for c in payload["CLAIMS"]
                ]
            }
        )

    completion = Completion(answer, verify)
    analyzed = analyze_goal_documents(
        request,
        KnowledgeQuestionAnswerStrategy(completion, subject_clarification_v1=True),
        KnowledgeSemanticEntailmentVerifier(completion, subject_clarification_v1=True),
        subject_clarification_v1=True,
    )
    from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED

    assert analyzed.outcome == "partial", [
        (e.reason_codes, e.rejected_claims) for e in analyzed.entries
    ]
    assert all(entry.outcome == "verified" for entry in analyzed.entries)
    assert all(
        entry.limitation_codes == (DOCUMENT_CONTENT_DATE_UNREVIEWED,) for entry in analyzed.entries
    )
    claims = analyzed.entries[0].verified_claims
    assert [c.scope.subject_refs for c in claims] == [
        (s.subject_id,) for s in resumed.route.goals[0].subjects
    ]
    from app.application.delivery.goal_delivery_projection import (
        build_goal_delivery_request,
        project_goal_delivery,
        render_goal_delivery_text,
    )

    delivery = project_goal_delivery(
        build_goal_delivery_request(
            request, analyzed, resumed.grant, requested_at=NOW + timedelta(seconds=7)
        )
    )
    assert delivery.outcome == "partial"
    text = render_goal_delivery_text(delivery)
    assert "业务日期未审核" in text
    assert "样本科技有限公司的负责人为甲" in text
    assert ("样本材料有限公司的负责人为乙" in text) is all_subjects
    # Confirmation cannot create a fact: missing or foreign subject bindings fail closed.
    for bad in ("missing", "foreign", "wrong_company", "missing_subject_id"):
        value = json.loads(answer(None))
        if bad == "missing":
            value["claims"].pop()
        elif bad == "foreign":
            value["claims"][0]["subject_id"] = "unselected-subject"
        elif bad == "wrong_company":
            value["claims"][0]["text"] = "样本材料有限公司的负责人为乙。"
        else:
            del value["claims"][0]["subject_id"]
        proposed = KnowledgeQuestionAnswerStrategy(
            Completion(json.dumps(value)), subject_clarification_v1=True
        ).propose_goal(request, request.entries[0].goal.requirement_id, budget=request.budget)
        assert proposed.outcome == "unsupported"
        assert proposed.claims == ()
    # The independent verifier must also reject another company's fact, even
    # when its document contains the selected company and the model would agree.
    candidates = KnowledgeQuestionAnswerStrategy(
        Completion(answer(None)), subject_clarification_v1=True
    ).propose_goal(request, request.entries[0].goal.requirement_id, budget=request.budget)
    wrong_claim = candidates.claims[0].model_copy(update={"text": "样本材料有限公司的负责人为乙。"})
    wrong_candidates = candidates.model_copy(update={"claims": (wrong_claim,)})
    verifier_completion = Completion(verify)
    decisions = KnowledgeSemanticEntailmentVerifier(
        verifier_completion, subject_clarification_v1=True
    ).verify_goal_many(
        wrong_candidates, request, request.entries[0].goal.requirement_id, budget=request.budget
    )
    assert decisions[0].outcome == "unsupported"
    assert decisions[0].reason_code == "KNOWLEDGE_SUBJECT_CLAIM_SCOPE_MISMATCH"
    assert not verifier_completion.requests
    # A selected name cannot manufacture a missing fact or restart clarification.
    completion = Completion(
        json.dumps({"answer_kind": "insufficient", "missing_conditions": [], "claims": []})
    )
    unavailable = analyze_goal_documents(
        request,
        KnowledgeQuestionAnswerStrategy(completion, subject_clarification_v1=True),
        KnowledgeSemanticEntailmentVerifier(completion, subject_clarification_v1=True),
        subject_clarification_v1=True,
    )
    refused = project_goal_delivery(
        build_goal_delivery_request(
            request, unavailable, resumed.grant, requested_at=NOW + timedelta(seconds=7)
        )
    )
    from app.application.delivery.goal_delivery_projection import render_goal_delivery_entry

    assert refused.outcome == "refused"
    assert refused.citation_catalog == ()
    message = render_goal_delivery_entry(refused.entries[0], {})
    assert "不足以证明所问主体的该项事实" in message
    assert "负责人为" not in message

    # Approved partial fact contract uses the same actor/scope/Evidence handoff.
    from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV2, GoalAnalysisBatchV3
    from app.domain.agent_run.goal_delivery import GoalDeliveryRequestV3, GoalDeliveryProjectionV3

    original_subjects = resumed.route.goals[0].subjects
    for mode in (
        "all",
        "missing_first",
        "missing_all",
        "foreign",
        "not_entailed",
        "malformed",
        "conflict",
        "time",
    ):

        def subject_answer(call):
            payload = json.loads(call.prompt.split("\n", 1)[1])
            targets = payload["REQUESTED_SUBJECTS"]
            assert len(targets) == 1
            sid = targets[0]["subject_id"]
            subject = next(s for s in original_subjects if s.display_label == targets[0]["label"])
            if mode == "malformed":
                return "not json"
            if (
                mode in {"missing_all", "conflict", "time"}
                or mode == "missing_first"
                and subject == original_subjects[0]
            ):
                return json.dumps(
                    {
                        "answer_kind": "insufficient",
                        "missing_conditions": [],
                        "claims": [],
                        "insufficient_reason": {
                            "conflict": "conflicting_evidence",
                            "time": "time_unverified",
                        }.get(mode, "missing_fact"),
                    }
                )
            value = json.loads(answer(None))
            value["claims"] = [
                dict(c, subject_id=sid)
                for c in value["claims"]
                if c["subject_id"] == subject.subject_id
            ]
            if mode == "foreign":
                value["claims"][0]["subject_id"] = "foreign"
            return json.dumps(value, ensure_ascii=False)

        def subject_verify(call):
            value = json.loads(verify(call))
            if mode == "not_entailed":
                for item in value["decisions"]:
                    item.update(outcome="unsupported", relevance="off_topic", evidence_ids=[])
                    if "checks" in item:
                        item["checks"] = ["unsupported"] * len(item["checks"])
            return json.dumps(value)

        completion = Completion(
            *[
                lambda call: (
                    subject_answer(call)
                    if call.operation == "knowledge_answer"
                    else subject_verify(call)
                )
            ]
            * (2 * len(original_subjects))
        )
        batch = analyze_goal_documents(
            request,
            KnowledgeQuestionAnswerStrategy(completion, subject_clarification_v1=True),
            KnowledgeSemanticEntailmentVerifier(completion, subject_clarification_v1=True),
            subject_clarification_v1=True,
            fact_partial_delivery_v1=True,
        )
        assert type(batch) is GoalAnalysisBatchV3
        wire = build_goal_delivery_request(
            request, batch, resumed.grant, requested_at=NOW + timedelta(seconds=7)
        )
        assert type(wire) is GoalDeliveryRequestV3
        result = project_goal_delivery(wire)
        assert GoalDeliveryProjectionV3.model_validate_json(result.model_dump_json()) == result
        with pytest.raises(ValueError):
            GoalAnalysisBatchV2.model_validate(batch.model_dump())
        if mode in {"foreign", "not_entailed", "malformed", "conflict", "time"}:
            assert result.outcome in {"refused", "failed"}
            assert not result.citation_catalog and not any(e.claims for e in result.entries)
            continue
        expected = (
            "partial"
            if mode == "all" or mode == "missing_first" and all_subjects
            else "insufficient"
        )
        assert result.outcome == expected
        if mode == "all":
            assert batch.outcome == "partial"
            assert all(
                subject.outcome == "verified"
                for entry in result.entries
                for subject in entry.subject_results
            )
            assert all(
                DOCUMENT_CONTENT_DATE_UNREVIEWED in entry.limitation_codes
                for entry in result.entries
            )
        rendered = render_goal_delivery_text(result)
        assert result.entries[0].standalone_query == resumed.route.goals[0].standalone_query
        if all_subjects:
            assert all(line in rendered for line in result.entries[0].standalone_query.splitlines())
            if mode == "all":
                assert "| 查询主体 | 核验结果 |\n| --- | --- |" in rendered
                assert rendered.count("业务日期未审核") == 1
                assert rendered.index("业务日期未审核") < rendered.index("| 查询主体 |")
            else:
                assert "| 查询主体 | 核验结果 | 资料与时间限制 |" in rendered
                assert rendered.count("| --- | --- | --- |") == len(result.entries)
        else:
            assert "| --- |" not in rendered
            assert "> " in rendered
        if result.citation_catalog:
            assert "〔1〕" in rendered
        for subject in original_subjects:
            assert subject.display_label in rendered
        if mode != "all":
            assert "资料不足以证明" in rendered
            assert "负责人为甲" not in rendered
        if mode == "missing_first" and all_subjects:
            assert "部分完成" in rendered and "负责人为乙" in rendered
            assert len(result.citation_catalog) == 1
            # Tampering with the subject label or Claim correspondence is rejected.
            changed = batch.model_dump()
            changed["entries"][0]["subject_results"][0]["display_label"] = "未授权名称"
            changed.pop("content_hash")
            forged = GoalAnalysisBatchV3.build(**changed)
            with pytest.raises(ValueError, match="LABEL_MISMATCH"):
                build_goal_delivery_request(
                    request, forged, resumed.grant, requested_at=NOW + timedelta(seconds=7)
                )


def test_configuration_default_off_and_mirrors(monkeypatch):
    from pathlib import Path
    import yaml
    from app.core.config import FeatureFlags
    from app.tests._configuration_surface_fixtures import local_environment_text

    monkeypatch.delenv("FF_V2_SUBJECT_CLARIFICATION_V1", raising=False)
    assert not FeatureFlags(_env_file=None).subject_clarification_v1
    with pytest.raises(ValueError, match="requires"):
        FeatureFlags(_env_file=None, subject_clarification_v1=True)
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_SUBJECT_CLARIFICATION_V1=true" in local_environment_text(root)
    assert "FF_V2_SUBJECT_CLARIFICATION_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    for name, expected in (("local", True), ("example", False)):
        mirror = yaml.safe_load(
            configuration_surface_path(root, f"apps/api/config/application.{name}.yaml").read_text(
                encoding="utf-8"
            )
        )
        assert mirror["feature_flags"]["subject_clarification_v1"] is expected
    for name, key in (
        (".env.example", "FF_V2_SUBJECT_CLARIFICATION_V1="),
        ("apps/api/config/application.local.yaml", "subject_clarification_v1:"),
        ("apps/api/config/application.example.yaml", "subject_clarification_v1:"),
    ):
        lines = configuration_surface_path(root, name).read_text(encoding="utf-8").splitlines()
        comment = lines[next(i for i, line in enumerate(lines) if key in line) - 1]
        assert "依赖" in comment and "关闭" in comment and "????" not in comment


@pytest.mark.parametrize("progress", [False, True])
def test_chat_emits_resumable_clarification_instead_of_failure(tmp_path, monkeypatch, progress):
    import app.application.conversation.chat_service as chat_service
    from app.tests.test_route_plan_cutover import _collect, _enable_shared_context, _answer_text
    from app.tests.test_multi_goal_runtime_handoff import _ForbiddenTool
    from app.application.query_routing.route_plan_service import RoutePlanningResult
    from app.schemas.chat import ChatRequest
    from app.schemas.events import RouteEvent, DoneEvent, ErrorEvent

    service, _, _, _, _, _, _ = _setup(tmp_path, monkeypatch)
    _enable_shared_context(monkeypatch)
    handoff, runtime, _, tool = _handoff_runtime(tmp_path)
    source = tool._snapshots._source
    source.read_authorized_release_records = lambda ids: tuple(
        record for record in source.records if record.knowledge_base.kb_id in ids
    )
    runtime._knowledge_undated_content_v1 = True
    runtime._knowledge_content_topic_match_v1 = True
    runtime._subject_clarification_v1 = True
    # No reliable names: preserve original intent and request a full name, not fake options.
    monkeypatch.setattr(
        service,
        "plan",
        lambda **_: RoutePlanningResult(
            status="planned", authorization_outcome="full", multi_goal_handoff=handoff
        ),
    )

    class FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", FixtureDateTime)
    monkeypatch.setattr(chat_service.get_settings().flags, "execution_progress_sse_v1", progress)
    events = _collect(
        ChatRequest(
            message=handoff.envelope.query_input.raw_query,
            kb_id="kb-a",
            execution_progress_version="execution-task-progress.v2" if progress else None,
        ),
        query_envelope=handoff.envelope,
        route_plan_service=service,
        goal_orchestration_runtime=runtime,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "SUBJECT_CLARIFICATION_REQUIRED"
    if progress:
        statuses = [e.progress.status for e in events if e.type == "task_progress"]
        assert statuses[-1] == "limited" and "failed" not in statuses
    assert route.clarification.subject_choice.options == ()
    assert route.clarification.resume_token
    assert "完整公司或主体名称" in _answer_text(events)
    assert any(isinstance(event, DoneEvent) for event in events)
    assert not any(isinstance(event, ErrorEvent) for event in events)


def test_fact_partial_configuration(monkeypatch):
    from pathlib import Path
    import yaml
    from app.core.config import FeatureFlags
    from app.tests._configuration_surface_fixtures import local_environment_text

    monkeypatch.delenv("FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1", raising=False)
    assert not FeatureFlags(_env_file=None).goal_fact_partial_delivery_v1
    with pytest.raises(ValueError, match="requires"):
        FeatureFlags(_env_file=None, goal_fact_partial_delivery_v1=True)
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1=true" in local_environment_text(root)
    assert "FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    for name, expected in (("local", True), ("example", False)):
        mirror = yaml.safe_load(
            configuration_surface_path(root, f"apps/api/config/application.{name}.yaml").read_text(
                encoding="utf-8"
            )
        )
        assert mirror["feature_flags"]["goal_fact_partial_delivery_v1"] is expected


@pytest.mark.anyio
@pytest.mark.parametrize("blocked, multiline", [(False, False), (True, False), (False, True)])
async def test_fact_partial_multiple_goals_share_admission_and_fail_closed(
    tmp_path, monkeypatch, blocked, multiline
):
    import json
    from app.application.analysis.goal_analysis_handoff import build_goal_analysis_request
    from app.application.analysis.goal_document_analysis import analyze_goal_documents
    from app.application.delivery.goal_delivery_projection import build_goal_delivery_request
    from app.application.delivery.goal_composite_delivery_projection import (
        GoalCompositeDeliveryProjectionV2,
        project_goal_composite_answer_view,
        render_goal_composite_delivery_text,
    )
    from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
    from app.application.analysis.knowledge_semantic_analysis import (
        KnowledgeQuestionAnswerStrategy,
        KnowledgeSemanticEntailmentVerifier,
    )
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.tests.test_knowledge_semantic_analysis import Completion

    _setup(tmp_path, monkeypatch)
    labels = ("样本科技有限公司", "样本材料有限公司")

    def case():
        candidate, envelope, packet = _query_context(
            tuple((f"查询{name}的负责人", "knowledge.question_answer") for name in labels)
        )
        candidate = candidate.model_copy(
            update={
                "goal_candidates": tuple(
                    goal.model_copy(
                        update={
                            "subject_mentions": (
                                SubjectMentionV1(subject_id=f"company-{index}", label=label),
                            )
                        }
                    )
                    for index, (goal, label) in enumerate(
                        zip(candidate.goal_candidates, labels, strict=True)
                    )
                )
            }
        )
        envelope = envelope.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped", knowledge_base_ids=("kb-a",)
                )
            }
        )
        return candidate, envelope, packet

    monkeypatch.setattr(fixtures, "_case", case)
    retrieve_original = _Retrieval.retrieve_raw

    def retrieve(self, *args, **kwargs):
        result = retrieve_original(self, *args, **kwargs)
        result.pack.items[
            0
        ].text = "公司名称：样本科技有限公司。公司名称：样本材料有限公司；负责人：乙。"
        return result

    monkeypatch.setattr(_Retrieval, "retrieve_raw", retrieve)
    handoff, runtime, _, tool = _handoff_runtime(tmp_path)
    source = tool._snapshots._source
    source.read_authorized_release_records = lambda ids: tuple(
        r for r in source.records if r.knowledge_base.kb_id in ids
    )
    runtime._knowledge_undated_content_v1 = runtime._knowledge_content_topic_match_v1 = (
        runtime._subject_clarification_v1
    ) = True
    execution = await runtime.execute_goal_handoff(handoff, max_calls=3, max_elapsed_ms=20000)
    processing, admission, governance = _govern(handoff, execution)
    assembler = EvidenceAssembler(default_normalizer_registry())
    view = assembler.build_goal_document_evidence_view(
        processing,
        admission,
        execution.admission_context,
        handoff.route,
        governance,
        handoff.grant,
        built_at=NOW + timedelta(seconds=4),
    )
    status = build_goal_evidence_status_batch(
        handoff.route,
        execution.compilation,
        execution.batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=4),
        processing=processing,
        admission=admission,
        admission_context=execution.admission_context,
        governance=governance,
        view=view,
        scopes=execution.knowledge_scopes,
    )
    request = build_goal_analysis_request(
        handoff.route,
        handoff.grant,
        status,
        view,
        AnalysisBudget(
            max_claims=8, max_comparison_cells=8, max_output_tokens=4096, max_duration_ms=10000
        ),
        handoff_at=NOW + timedelta(seconds=4),
    )

    def complete(call):
        payload = json.loads(call.prompt.split("\n", 1)[1])
        if call.operation == "knowledge_answer":
            subject = payload["REQUESTED_SUBJECTS"][0]
            if subject["label"] == labels[0]:
                return json.dumps(
                    {
                        "answer_kind": "insufficient",
                        "missing_conditions": [],
                        "claims": [],
                        "insufficient_reason": "missing_fact",
                    }
                )
            return json.dumps(
                {
                    "answer_kind": "direct_answer",
                    "missing_conditions": [],
                    "claims": [
                        {
                            "subject_id": subject["subject_id"],
                            "text": ("### 负责人\n" if multiline else "")
                            + labels[1]
                            + "的负责人为乙。",
                            "risk_level": "high",
                            "evidence_ids": [payload["EVIDENCE"][0]["evidence_id"]],
                        }
                    ],
                }
            )
        return json.dumps(
            {
                "decisions": [
                    {
                        "claim_id": c["claim_id"],
                        "outcome": "unsupported" if blocked else "supported",
                        **(
                            {
                                "checks": ["unsupported" if blocked else "supported"]
                                * len(c["parts"])
                            }
                            if "parts" in c
                            else {}
                        ),
                        "relevance": "off_topic" if blocked else "answers_question",
                        "evidence_ids": [] if blocked else c["evidence_ids"],
                    }
                    for c in payload["CLAIMS"]
                ]
            }
        )

    completion = Completion(*([complete] * 4))
    batch = analyze_goal_documents(
        request,
        KnowledgeQuestionAnswerStrategy(completion, subject_clarification_v1=True),
        KnowledgeSemanticEntailmentVerifier(completion, subject_clarification_v1=True),
        subject_clarification_v1=True,
        fact_partial_delivery_v1=True,
    )
    wire = build_goal_delivery_request(
        request, batch, handoff.grant, requested_at=NOW + timedelta(seconds=5)
    )
    projection = GoalCompositeDeliveryProjectionV2.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        knowledge_request=wire,
        projected_at=NOW + timedelta(seconds=5),
    )
    assert projection.outcome == ("refused" if blocked else "partial")
    assert ("负责人为乙" in projection.text) is not blocked
    assert bool(projection.citation_catalog) is not blocked
    if not blocked:
        assert (
            "部分完成" in projection.text
            and labels[0] in projection.text
            and "资料不足" in projection.text
        )
        assert projection.text.count("| --- | --- | --- |") == 1
        assert "| 查询事项 | 核验结果 | 资料与时间限制 |" in projection.text
        signed = projection.model_dump_json()
        restored = GoalCompositeDeliveryProjectionV2.model_validate_json(signed)
        displayed = render_goal_composite_delivery_text(restored)
        answer_view = project_goal_composite_answer_view(
            restored, locale="zh-CN", timezone="Asia/Shanghai"
        )
        assert restored.model_dump_json() == signed
        assert answer_view.blocks[0].body == displayed
        assert ("| 查询事项 |" not in displayed) is multiline
        if multiline:
            assert "### 负责人\n" in displayed and "〔1〕" in displayed
            assert "资料不足" in displayed and "部分完成" in displayed
        assert all(
            line in projection.text
            for entry in wire.analysis_batch.entries
            for line in entry.standalone_query.splitlines()
        )
    # A fresh authorization failure cannot be disguised by a successful Analysis batch.
    denied = status.model_copy(update={"outcome": "refused"})
    with pytest.raises(ValueError):
        GoalCompositeDeliveryProjectionV2.build(
            route_plan=handoff.route,
            grant=handoff.grant,
            status=denied,
            knowledge_request=wire,
            projected_at=NOW + timedelta(seconds=5),
        )

    # Public transport keeps the frozen events and exposes only verified citations.
    import app.application.conversation.chat_service as chat_service
    from app.tests.test_route_plan_cutover import (
        _enable_shared_context,
        _FixedRoutePlanService,
        _answer_text,
        _CaptureSink,
    )
    from app.application.query_routing.route_plan_service import RoutePlanningResult
    from app.schemas.chat import ChatRequest
    from app.schemas.events import CitationsEvent, ErrorEvent, DoneEvent

    _enable_shared_context(monkeypatch)

    class Clock(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=5)

    monkeypatch.setattr(chat_service, "datetime", Clock)
    routing = _FixedRoutePlanService(
        RoutePlanningResult(
            status="planned", authorization_outcome="full", multi_goal_handoff=handoff
        )
    )
    routing.subject_clarification_enabled = True

    async def execute(*args, **kwargs):
        return execution

    for enabled in (False, True):
        completion = Completion(*([complete] * 4))
        sink = _CaptureSink()
        events = [
            event
            async for event in chat_service.run_chat_stream(
                ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
                query_envelope=handoff.envelope,
                route_plan_service=routing,
                goal_orchestration_runtime=SimpleNamespace(
                    execute_goal_handoff=execute, release=lambda _: None
                ),
                goal_evidence_assembler=assembler,
                goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(
                    completion, subject_clarification_v1=True
                ),
                goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(
                    completion, subject_clarification_v1=True
                ),
                goal_analysis_budget=request.budget,
                goal_fact_partial_delivery_enabled=enabled,
                observability_sink=sink,
            )
        ]
        assert isinstance(events[-1], DoneEvent)
        has_answer = enabled and not blocked
        assert ("负责人为乙" in _answer_text(events)) == has_answer
        assert any(e.items for e in events if isinstance(e, CitationsEvent)) == has_answer
        if has_answer:
            assert "部分完成" in _answer_text(events)
            assert _answer_text(events) == displayed
            assert not any(isinstance(e, ErrorEvent) for e in events)
            assert sink.queries[-1].reason_codes == ["GOAL_DELIVERY_PARTIAL"]
