"""Default-off multi-goal QR entry cannot dispatch an old Execution plan."""

from __future__ import annotations

from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    GoalDocumentAuthorizationDecisionV2,
    MultiGoalAuthorizationUnavailable,
)
from app.application.query_routing.goal_routing_service import (
    GoalRoutingService,
    MultiGoalRoutingCandidateV1,
)
from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.application.query_routing.route_plan_service import RoutePlanService
from app.core.config import FeatureFlags
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.query_routing.pending_state import PendingRouteResume
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_goal_routing_service import _Model
from app.tests.test_multi_goal_document_authorization import (
    _case,
    _registry_for_documents,
    _same_goal_subject_case,
    _source,
)
from app.tests.test_multi_goal_document_clarification import _followup
from app.tests.test_multi_goal_original_context_store import _Secrets
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _query_context, _resolved
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_multi_goal_entry_defaults_off_and_local_enablement_has_safe_examples(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1", raising=False)
    assert FeatureFlags(_env_file=None).multi_goal_route_entry_v1 is False
    root = Path(__file__).resolve().parents[4]
    for filename, expected in ((".env", "true"), (".env.example", "false")):
        lines = (
            (configuration_surface_path(root, filename)).read_text(encoding="utf-8").splitlines()
        )
        entry = lines.index(f"FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1={expected}")
        assert lines[entry - 1].startswith("#")
        assert "关闭" in lines[entry - 1]
    for filename, expected in (
        ("application.local.yaml", True),
        ("application.example.yaml", False),
    ):
        config = yaml.safe_load(
            (configuration_surface_path(root, str(Path("apps/api/config") / filename))).read_text(
                encoding="utf-8"
            )
        )
        assert config["feature_flags"]["multi_goal_route_entry_v1"] is expected
    with pytest.raises(ValueError, match="FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1 requires"):
        FeatureFlags(_env_file=None, multi_goal_route_entry_v1=True)
    enabled = FeatureFlags(
        _env_file=None,
        multi_goal_route_entry_v1=True,
        query_envelope_v1=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
        route_plan_v1=True,
        pending_route_state=True,
        knowledge_base_snapshot_pinning=True,
    )
    assert enabled.multi_goal_route_entry_v1 is True


def test_runtime_resource_authorization_denial_stops_before_document_catalog(tmp_path) -> None:
    _, envelope, packet = _case()

    class _DenyRuntime:
        def decorate(self, *, envelope, grant, issued_at):
            assert envelope.request_context.request_id == grant.request_id
            return SimpleNamespace(
                grant=grant.model_copy(
                    update={
                        "scope_outcome": "denied",
                        "authorized_goal_types": (),
                        "authorized_capability_ids": (),
                        "authorized_source_ids": (),
                        "knowledge_base_ids": (),
                        "document_ids": (),
                    }
                )
            )

    routing, _, _, _, _, _ = _runtime(tmp_path, enabled=True)
    routing._resource_authorization_runtime = _DenyRuntime()
    prepared = routing.route(packet=packet, envelope=envelope)
    source = _source()
    decision = prepared.authorization.authorize_goal_document_instances(
        envelope=envelope,
        packet=packet,
        resolved=prepared.resolved,
        goal_ids=prepared.goal_ids,
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:denied",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    assert decision.grant.scope_outcome == "denied"
    assert source.calls == []


def test_runtime_resource_authorization_cannot_broaden_upper_scope() -> None:
    candidate, envelope, packet = _case()
    source = _source()
    service = AuthorizedScopeService(
        _registry_for_documents(),
        upper_grant_decorator=lambda _envelope, grant, _now: grant.model_copy(
            update={
                "knowledge_base_ids": (*grant.knowledge_base_ids, "kb-not-authorized"),
            }
        ),
    )
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="AUTHORIZATION_SCOPE_CHANGED"):
        service.authorize_goal_document_instances(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:broaden",
            issued_at=NOW,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
        )
    assert source.calls == []


def _runtime(tmp_path, *, enabled: bool, second_name: str = "产品手册.pdf"):
    candidate, envelope, packet = _case()
    model = _Model(candidate.model_dump(mode="json"))
    routing = GoalRoutingService(
        goal_registry=_GOAL_REGISTRY,
        agent_registry=_registry_for_documents(),
        semantic_understanding=SemanticUnderstanding(model, contract_version="v2"),
        reference_date=NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        multi_goal_route_entry_enabled=enabled,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant:test",
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'route-entry.db').as_posix()}")
    init_db(engine)
    store = SqlitePendingRouteStore(
        make_session_factory(engine),
        original_context_secrets=_Secrets(),
    )
    clarification = RouteClarificationService(store)
    service = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(_GOAL_REGISTRY),
        clarification=clarification,
        pending_enabled=True,
        clock=lambda: NOW + timedelta(seconds=1),
        multi_goal_route_entry_enabled=enabled,
        knowledge_snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            _source(second_name=second_name),
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    return routing, service, model, store, envelope, packet


def test_disabled_v2_candidate_keeps_old_safe_rejection(tmp_path) -> None:
    routing, service, model, store, envelope, packet = _runtime(tmp_path, enabled=False)
    result = routing.route(packet=packet, envelope=envelope)
    assert result.reason_codes == ("MULTI_GOAL_ROUTE_PLAN_UNAVAILABLE",)
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "planned"
    assert planned.plan.disposition == "reject"
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=NOW,
        )
        is None
    )
    assert len(model.calls) == 2  # two explicit route calls, never a hidden extra call


def test_enabled_entry_rejects_unbound_request_level_attachments(tmp_path) -> None:
    routing, service, model, _, envelope, packet = _runtime(tmp_path, enabled=True)
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a",),
                attachment_refs=("attachment:1",),
            ),
        }
    )
    result = routing.route(packet=packet, envelope=envelope)
    assert result.reason_codes == ("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",)
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.plan.disposition == "reject"
    assert planned.plan.rejection.safe_message_key == "route.capability.not_available"
    assert planned.grant is None
    assert model.calls == []


def test_enabled_candidate_is_resolved_once_but_never_dispatched(tmp_path) -> None:
    _, service, model, store, envelope, packet = _runtime(tmp_path, enabled=True)
    result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "failed"
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert result.plan is None and result.grant is None
    assert len(model.calls) == 1
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=NOW,
        )
        is None
    )


def test_complete_multi_document_goal_uses_existing_v2_authorization(tmp_path) -> None:
    candidate, envelope, packet = _same_goal_subject_case()
    _, service, model, store, _, _ = _runtime(tmp_path, enabled=True)
    model.response = candidate.model_dump(mode="json")
    service._multi_goal_execution_enabled = True
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "planned", planned.reason_codes
    handoff = planned.multi_goal_handoff
    assert handoff is not None
    assert type(handoff.document_decision) is GoalDocumentAuthorizationDecisionV2
    assert len(handoff.document_decision.subject_bindings) == 2
    assert handoff.grant.goal_grants[0].document_ids == ("doc-a", "doc-b")
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=NOW,
        )
        is None
    )


def _ordinary_synthesis(tmp_path, intent, *, enabled=True, kb_wide=False):
    from app.application.query_routing.query_envelope_service import (
        _ordinary_chat_requested_resources,
    )
    from app.schemas.chat_ingress import ChatIngressRequest
    from app.tests.test_multi_goal_document_identity import _with_document_subjects

    names = ("差旅制度.pdf",) if intent == "summary" else ("差旅制度.pdf", "产品手册.pdf")
    candidate, envelope, packet = _query_context(
        (("归纳比较" + "和".join(f"《{name}》" for name in names), "knowledge.question_answer"),)
    )
    candidate = _with_document_subjects(candidate, packet.effective_query, names)
    goal = candidate.goal_candidates[0].model_copy(
        update={
            "output_intent": intent,
            "document_answer_purpose": "document_content",
        }
    )
    candidate = candidate.model_copy(update={"goal_candidates": (goal,)})
    ingress = ChatIngressRequest(
        contract_version="chat-ingress.v1",
        message=packet.effective_query,
        conversation_session_id=envelope.conversation_context.conversation_session_id,
        workspace_preference="auto",
        delivery_preference={"mode": "answer", "stream": True},
    )
    envelope = envelope.model_copy(
        update={"requested_resources": _ordinary_chat_requested_resources(ingress)}
    )
    routing, service, model, _, _, _ = _runtime(tmp_path, enabled=True)
    routing._document_full_text_goal_enabled = enabled
    if kb_wide:
        payload = routing._agent_registry.model_dump(mode="json")
        for source in payload["sources"]:
            source["document_ids"] = []
        routing._agent_registry = type(routing._agent_registry).model_validate(payload)
        routing._resource_authorization_runtime = SimpleNamespace(
            decorate=lambda **values: SimpleNamespace(
                grant=values["grant"].model_copy(
                    update={"knowledge_query_capability_granted": True}
                )
            )
        )
    service._multi_goal_execution_enabled = True
    model.response = candidate.model_dump(mode="json")
    return service, envelope, packet


@pytest.mark.parametrize("intent", ("summary", "comparison"))
@pytest.mark.parametrize("kb_wide", (False, True))
def test_ordinary_chat_synthesis_binds_only_named_authorized_documents(tmp_path, intent, kb_wide):
    service, envelope, packet = _ordinary_synthesis(tmp_path, intent, kb_wide=kb_wide)
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "planned", planned.reason_codes
    handoff = planned.multi_goal_handoff
    assert handoff is not None
    assert handoff.document_decision is not None
    assert handoff.grant.goal_grants[0].document_ids == (
        ("doc-a",) if intent == "summary" else ("doc-a", "doc-b")
    )
    assert handoff.envelope.requested_resources == envelope.requested_resources
    assert (handoff.grant.document_scope_derivation is not None) == kb_wide


@pytest.mark.parametrize("intent", ("summary", "comparison"))
@pytest.mark.parametrize("kb_wide", (False, True))
def test_ordinary_chat_synthesis_missing_document_clarifies_without_authority(
    tmp_path, intent, kb_wide
):
    service, envelope, packet = _ordinary_synthesis(tmp_path, intent, kb_wide=kb_wide)
    service._document_available = lambda _kb, _doc: False
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "clarify", planned.reason_codes
    assert planned.multi_goal_handoff is None
    assert planned.grant is None
    assert planned.clarification is not None
    question = planned.clarification.safe_question
    assert "从知识库复制它的完整文件名" in question
    assert "第 1 项" not in question
    assert ("第 1 份文件" in question) == (intent == "comparison")


@pytest.mark.parametrize("intent", ("summary", "comparison"))
def test_ordinary_chat_full_text_off_preserves_old_unbound_rejection(tmp_path, intent, monkeypatch):
    service, envelope, packet = _ordinary_synthesis(tmp_path, intent, enabled=False)
    for method in (
        "authorize_goal_document_subjects_v2",
        "authorize_goal_document_clarification_v2",
    ):
        monkeypatch.setattr(
            AuthorizedScopeService,
            method,
            lambda *_args, **_kwargs: pytest.fail("disabled document binding"),
        )
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "failed"
    assert planned.reason_codes == ("DOCUMENT_LINEAGE_MISMATCH",)
    assert planned.multi_goal_handoff is None


def test_ordinary_chat_named_answer_does_not_fall_back_to_kb_scope_with_full_text_off(tmp_path):
    service, envelope, packet = _ordinary_synthesis(
        tmp_path, "summary", enabled=False, kb_wide=True
    )
    model = service._goal_routing._understanding._understander
    model.response["goal_candidates"][0]["output_intent"] = "answer"
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "failed"
    assert planned.reason_codes == ("PER_GOAL_RESOURCE_BINDING_UNAVAILABLE",)
    assert planned.multi_goal_handoff is None


@pytest.mark.parametrize("kb_wide", (False, True))
def test_ordinary_chat_document_reply_preserves_original_summary(tmp_path, kb_wide):
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )

    service, envelope, packet = _ordinary_synthesis(tmp_path, "summary", kb_wide=kb_wide)
    service._goal_continuation_references = SqliteGoalContinuationStore(
        service._clarification._store._sessions, _Secrets(), enabled=True
    )
    service._document_available = lambda _kb, _doc: False
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify"
    service._document_available = lambda _kb, _doc: True
    followup = _followup(envelope)
    followup = followup.model_copy(
        update={
            "query_input": followup.query_input.model_copy(update={"raw_query": "差旅制度.pdf"})
        }
    )
    resumed = service.plan(
        packet=packet,
        envelope=followup,
        continuation=PendingRouteResume(
            pending_route_state_id=first.clarification.pending_route_state_ref,
            resume_token=first.clarification.resume_token,
        ),
    )
    assert resumed.status == "planned", resumed.reason_codes
    handoff = resumed.multi_goal_handoff
    assert handoff is not None
    assert handoff.grant.goal_grants[0].document_ids == ("doc-a",)
    assert handoff.route.goals[0].output_intent == "summary"
    assert handoff.route.goals[0].document_answer_purpose == "document_content"
    assert handoff.original_context.packet.effective_query == packet.effective_query
    assert (handoff.grant.document_scope_derivation is not None) == kb_wide


def _quoted_source_case(query, title, output="answer"):
    from app.tests.test_multi_goal_document_identity import _with_document_subjects

    candidate, envelope, packet = _query_context(((query, "knowledge.question_answer"),))
    candidate = _with_document_subjects(candidate, query, (title,))
    goal = candidate.goal_candidates[0].model_copy(
        update={"output_intent": output, "document_answer_purpose": "document_content"}
    )
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="all_authorized")}
    )
    return candidate.model_copy(update={"goal_candidates": (goal,)}), envelope, packet


@pytest.mark.parametrize("output", ["answer", "list"])
@pytest.mark.parametrize("label", ["《产品手册》", "产品手册"])
def test_single_explicit_source_requires_exact_name_before_a_scoped_reply(tmp_path, output, label):
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )

    candidate, envelope, packet = _quoted_source_case(
        "请按文件《产品手册》说明规格。", label, output
    )
    _, service, model, _, _, _ = _runtime(tmp_path, enabled=True)
    service._multi_goal_execution_enabled = True
    service._goal_continuation_references = SqliteGoalContinuationStore(
        service._clarification._store._sessions, _Secrets(), enabled=True
    )
    model.response = candidate.model_dump(mode="json")
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify", first.reason_codes
    assert first.multi_goal_handoff is None and first.grant is None
    assert "完整文件名" in first.clarification.safe_question
    followup = _followup(envelope)
    followup = followup.model_copy(
        update={
            "query_input": followup.query_input.model_copy(update={"raw_query": "产品手册.pdf"})
        }
    )
    resumed = service.plan(
        packet=packet,
        envelope=followup,
        continuation=PendingRouteResume(
            pending_route_state_id=first.clarification.pending_route_state_ref,
            resume_token=first.clarification.resume_token,
        ),
    )
    assert resumed.status == "planned", resumed.reason_codes
    handoff = resumed.multi_goal_handoff
    assert handoff.grant.goal_grants[0].document_ids == ("doc-b",)
    assert handoff.route.goals[0].output_intent == output
    assert handoff.route.goals[0].subjects[0].display_label == "产品手册.pdf"
    assert handoff.original_context.packet.effective_query == packet.effective_query


@pytest.mark.parametrize(
    ("query", "title", "required"),
    [
        ("按《差旅制度》解释交通补助。", "《差旅制度》", False),
        ("介绍《青山》里的主人公。", "《青山》", False),
        ("不要按文件《材料目录》回答。", "《材料目录》", False),
        ("根据《样本数据》华南工作表查询。", "《样本数据》", True),
        ("查询型号 SCF55，列出《材料对照》中的规格。", "《材料对照》", True),
        ("按《使用手册2021》介绍功能。", "《使用手册2021》", True),
        ("仅看《展会单页》说明产能。", "《展会单页》", True),
        ("仅看《展会单页》说明产能。", "展会单页", True),
        ("按文件《展会单页》说明产能。", "单页", False),
        ("不要按文件《展会单页》回答。", "展会单页", False),
    ],
)
def test_quoted_topics_require_explicit_file_use_for_confirmation(query, title, required):
    from app.application.access.authorized_scope_service import needs_goal_document_binding

    candidate, envelope, _ = _quoted_source_case(query, title)
    assert needs_goal_document_binding(envelope, _resolved(candidate, (None,))) is required


def _derived_title_service(tmp_path, response):
    routing, service, model, _, _, _ = _runtime(tmp_path, enabled=True)
    model.response = response
    service._multi_goal_execution_enabled = True
    routing._document_full_text_goal_enabled = True
    payload = routing._agent_registry.model_dump(mode="json")
    for source in payload["sources"]:
        source["document_ids"] = []
    routing._agent_registry = type(routing._agent_registry).model_validate(payload)
    routing._resource_authorization_runtime = SimpleNamespace(
        decorate=lambda **values: SimpleNamespace(
            grant=values["grant"].model_copy(update={"knowledge_query_capability_granted": True})
        )
    )
    return service


@pytest.mark.parametrize(
    ("query", "labels", "names", "intent"),
    [
        (
            "按《操作手册2022(3)》查阅参数。",
            ("操作手册2022(3)",),
            ("操作手册2022(3).docx",),
            "answer",
        ),
        (
            "文件名以20230507结尾的《行业周报》，首页写了什么？",
            ("文件名以20230507结尾的《行业周报》",),
            ("行业周报：测试20230507.pdf",),
            "answer",
        ),
        (
            "比较行业周报《主题一》和《主题二》，后者的达标率比前者高多少个百分点？",
            ("主题一", "主题二"),
            ("行业周报：主题一20230507.pdf", "行业周报：主题二20230514.pdf"),
            "comparison",
        ),
        (
            "《项目简报》和《宣传页》分别说输送带有多长？能否直接认定一个数为最终实测值？",
            ("项目简报", "宣传页"),
            ("项目简报.docx", "宣传页.pdf"),
            "comparison",
        ),
        (
            "对照《公司手册2023(1)》和《20250101简报》，分别给出甲集团与乙公司的成立时间及关系。",
            ("公司手册2023(1)", "20250101简报"),
            ("公司手册2023(1).docx", "20250101简报.pdf"),
            "comparison",
        ),
        (
            "根据《产品简章》与《测试手册》，分别列出产品高度。",
            ("产品简章", "测试手册"),
            ("产品简章.docx", "测试手册.pdf"),
            "answer",
        ),
    ],
)
def test_derived_titles_keep_original_spans_and_live_names(tmp_path, query, labels, names, intent):
    from app.tests.test_multi_goal_document_identity import (
        _record_with_documents,
        _with_document_subjects,
    )

    candidate, envelope, packet = _quoted_source_case(query, labels[0], intent)
    candidate = _with_document_subjects(candidate, query, labels)
    response = candidate.model_dump(mode="json")
    if query.startswith("文件名"):
        value = query.split("的")[0]
        response["goal_candidates"][0]["per_goal_constraints"] = [
            dict(kind="version", value_candidate=value, span=dict(start=0, end=len(value)))
        ]
    service = _derived_title_service(tmp_path, response)
    service._knowledge_snapshot_service._source.records = (
        _record_with_documents("kb-a", (("doc-a", names[0], True),)),
        _record_with_documents(
            "kb-b", (("doc-b", names[1] if len(names) == 2 else "其他资料.pdf", True),)
        ),
    )
    result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "planned" and result.multi_goal_handoff, result.reason_codes
    handoff = result.multi_goal_handoff
    (goal,) = handoff.route.goals
    assert goal.standalone_query == query and goal.output_intent == "answer"
    assert tuple(s.display_label for s in goal.subjects) == names
    assert handoff.grant.document_ids == ("doc-a", "doc-b")[: len(names)]
    for mention in handoff.resolved.candidate.goal_candidates[0].subject_mentions:
        assert query[mention.span.start : mention.span.end] == mention.label


@pytest.mark.parametrize(
    ("other", "active", "planned"),
    [
        ("其他文件.pdf", True, True),
        ("产品简介.docx", True, False),
        ("产品简介补充.pdf", False, False),
    ],
)
def test_separate_fields_require_unique_active_title_matches(tmp_path, other, active, planned):
    from app.tests.test_multi_goal_document_identity import _record_with_documents

    query = "对照《项目简报》和《产品简介》，分别列出产线长度。"
    candidate, envelope, packet = _quoted_source_case(query, "产线", "comparison")
    service = _derived_title_service(tmp_path, candidate.model_dump(mode="json"))
    service._knowledge_snapshot_service._source.records = (
        _record_with_documents(
            "kb-a", (("doc-a", "项目简报.pdf", True), ("doc-b", "产品简介.pdf", active))
        ),
        _record_with_documents("kb-b", (("doc-c", other, True),)),
    )
    result = service.plan(packet=packet, envelope=envelope)
    if planned:
        assert result.status == "planned" and result.multi_goal_handoff
        assert result.multi_goal_handoff.grant.document_ids == ("doc-a", "doc-b")
        assert result.multi_goal_handoff.route.goals[0].output_intent == "answer"
    else:
        assert (
            result.status == "clarify"
            and result.multi_goal_handoff is None
            and result.grant is None
        )


@pytest.mark.parametrize("review", ["approved", "unreviewed", "old_hash"])
def test_historical_market_fields_need_exact_reviewed_title(tmp_path, review):
    from app.domain.knowledge_base.business_date_review import (
        ReleaseDocumentReviewV4,
        ReviewedDocumentTitleV1,
    )
    from app.tests.test_multi_goal_document_identity import _record_with_documents

    title = "2022年全球纺织材料市场报告"
    query = f"{title}中，运动器械和运输设备两个市场相较2021年分别怎样变化？"
    candidate, envelope, packet = _quoted_source_case(query, "运动器械", "comparison")
    response = candidate.model_dump(mode="json")
    response["goal_candidates"][0]["per_goal_constraints"] = [
        {"kind": "time", "value_candidate": "2022年"},
        {"kind": "time", "value_candidate": "2021年"},
        {"kind": "comparison_basis", "value_candidate": "相较2021年"},
    ]
    service = _derived_title_service(tmp_path, response)
    snapshot = service._knowledge_snapshot_service
    snapshot._source.records = (
        _record_with_documents("kb-a", (("doc-a", "001年度报告.pdf", True),)),
        _record_with_documents("kb-b", (("doc-b", "其他资料.pdf", True),)),
    )

    def reviewed(kb, release, manifest, version, content):
        if kb != "kb-a" or review == "unreviewed":
            return None
        return ReleaseDocumentReviewV4(
            kb_id=kb,
            release_id=release,
            release_manifest_hash=manifest,
            content_version_id=version,
            content_manifest_hash=content,
            title_entries=(
                ReviewedDocumentTitleV1(
                    document_id="doc-a",
                    revision_id="revision-doc-a",
                    reviewed_at=NOW,
                    reviewed_by="reviewer",
                    alias=title,
                    content_hash=("a" if review == "approved" else "b") * 64,
                ),
            ),
        )

    snapshot._review_reader = reviewed
    result = service.plan(packet=packet, envelope=envelope)
    if review != "approved":
        assert (
            result.status == "clarify"
            and result.multi_goal_handoff is None
            and result.grant is None
        )
        return
    assert result.status == "planned" and result.multi_goal_handoff, result.reason_codes
    handoff = result.multi_goal_handoff
    assert handoff.grant.document_ids == ("doc-a",)
    (goal,) = handoff.route.goals
    assert goal.output_intent == "answer" and goal.standalone_query == query
    assert not goal.constraint_refs and all(
        req.time_scope is None for req in goal.evidence_requirements
    )
    assert [s.display_label for s in goal.subjects] == ["001年度报告.pdf"]


@pytest.mark.parametrize("output", ["answer", "list"])
def test_workbook_lookup_uses_file_subject_even_if_model_lists_sheet_as_second_subject(
    tmp_path, output
):
    from app.tests.test_multi_goal_document_identity import (
        _record_with_documents,
        _with_document_subjects,
    )
    from app.domain.context.requested_fields import bound_specification_lookup

    query = "仅查西厂型号 QP35，列出《材料表》中它的所有规格及各自强度。"
    candidate, envelope, packet = _quoted_source_case(query, "材料表", output)
    candidate = _with_document_subjects(candidate, query, ("材料表", "西厂"))
    response = candidate.model_dump(mode="json")
    response["goal_candidates"][0]["per_goal_constraints"] = [
        {"kind": "entity", "value_candidate": "西厂"},
        {"kind": "business_identifier", "value_candidate": "QP35"},
    ]
    service = _derived_title_service(tmp_path, response)
    service._knowledge_snapshot_service._source.records = (
        _record_with_documents("kb-a", (("doc-a", "材料表.xlsx", True),)),
        _record_with_documents("kb-b", (("doc-b", "其他资料.pdf", True),)),
    )
    result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "planned", result.reason_codes
    handoff = result.multi_goal_handoff
    assert handoff.grant.document_ids == ("doc-a",)
    (goal,) = handoff.route.goals
    assert bound_specification_lookup(goal).sheet == "西厂"


def test_unresolved_multi_document_goal_clarifies_without_execution(tmp_path) -> None:
    candidate, envelope, packet = _same_goal_subject_case()
    _, service, model, store, _, _ = _runtime(
        tmp_path,
        enabled=True,
        second_name="另一本手册.pdf",
    )
    model.response = candidate.model_dump(mode="json")
    service._multi_goal_execution_enabled = True
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "clarify"
    assert planned.reason_codes == ("PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED",)
    assert planned.multi_goal_handoff is None
    assert planned.clarification is not None
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW + timedelta(seconds=1),
    )
    assert state is not None and state.schema_version == "pending-route-state.v5"


def test_kb_wide_comparison_reply_reuses_confirmed_subject_and_original_goal(tmp_path):
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )

    service, envelope, packet = _ordinary_synthesis(tmp_path, "comparison", kb_wide=True)
    service._goal_continuation_references = SqliteGoalContinuationStore(
        service._clarification._store._sessions, _Secrets(), enabled=True
    )
    service._document_available = lambda kb, _doc: kb != "kb-b"
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify", first.reason_codes
    service._document_available = lambda _kb, _doc: True
    followup = _followup(envelope)
    followup = followup.model_copy(
        update={
            "query_input": followup.query_input.model_copy(update={"raw_query": "产品手册.pdf"})
        }
    )
    resumed = service.plan(
        packet=packet,
        envelope=followup,
        continuation=PendingRouteResume(
            pending_route_state_id=first.clarification.pending_route_state_ref,
            resume_token=first.clarification.resume_token,
        ),
    )
    assert resumed.status == "planned", resumed.reason_codes
    handoff = resumed.multi_goal_handoff
    assert handoff.route.goals[0].output_intent == "comparison"
    assert handoff.grant.goal_grants[0].document_ids == ("doc-a", "doc-b")
    assert (
        handoff.grant.document_scope_derivation.parent_grant.request_id
        == followup.request_context.request_id
    )
    assert len(handoff.grant.document_scope_derivation.pairs) == 2


def test_explicit_filename_is_not_replaced_by_model_content_topic(tmp_path):
    service, envelope, packet = _ordinary_synthesis(tmp_path, "summary", kb_wide=True)
    model = service._goal_routing._understanding._understander
    candidate = model.response
    subject = candidate["goal_candidates"][0]["subject_mentions"][0]
    subject["label"] = packet.effective_query[:4]
    subject["span"] = {
        "start": 0,
        "end": 4,
        "text_sha256": sha256(subject["label"].encode()).hexdigest(),
    }
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "planned", planned.reason_codes
    assert planned.multi_goal_handoff.route.goals[0].subjects[0].display_label == "差旅制度.pdf"
    assert planned.multi_goal_handoff.route.goals[0].output_intent == "summary"


@pytest.mark.parametrize("version", (4, 5))
@pytest.mark.parametrize("valid_token", (False, True))
def test_document_continuation_is_validated_before_general_history_without_consuming_token(
    tmp_path, version, valid_token
):
    if version == 4:
        _, service, _, _, envelope, packet = _runtime(
            tmp_path, enabled=True, second_name="其他手册.pdf"
        )
    else:
        service, envelope, packet = _ordinary_synthesis(tmp_path, "comparison", kb_wide=True)
        service._document_available = lambda kb, _doc: kb != "kb-b"
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify", first.reason_codes
    credential = PendingRouteResume(
        pending_route_state_id=first.clarification.pending_route_state_ref,
        resume_token=first.clarification.resume_token
        if valid_token
        else "wrong-token-with-24-characters",
    )
    followup = _followup(envelope)
    followup = followup.model_copy(
        update={
            "query_input": followup.query_input.model_copy(update={"raw_query": "产品手册.pdf"})
        }
    )
    # A valid pending reply must not depend on a generic history model call.
    before = service._clarification._store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW + timedelta(seconds=1),
    )
    plan = service.prepare_subject_reply(
        envelope=followup,
        continuation=credential,
        query_rewriter=SimpleNamespace(
            subject_reply_kind=lambda _reply: pytest.fail("unexpected history model")
        ),
    )
    assert plan is not None and plan.history_scope == "none"
    assert plan.rule_hit == (
        "validated_document_reply" if valid_token else "validated_subject_reply"
    )
    after = service._clarification._store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW + timedelta(seconds=1),
    )
    assert before.state_hash == after.state_hash


def test_multiple_theme_mentions_without_selected_documents_do_not_claim_v2_identity(
    tmp_path,
    monkeypatch,
) -> None:
    from app.tests.test_multi_goal_document_identity import _with_document_subjects

    candidate, envelope, packet = _query_context(
        (("介绍差旅报销和产品质保", "knowledge.question_answer"),)
    )
    candidate = _with_document_subjects(candidate, packet.effective_query, ("差旅报销", "产品质保"))
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a", "kb-b"),
            ),
        }
    )
    _, service, model, _, _, _ = _runtime(tmp_path, enabled=True)
    model.response = candidate.model_dump(mode="json")
    service._multi_goal_execution_enabled = True
    monkeypatch.setattr(
        AuthorizedScopeService,
        "authorize_goal_document_subjects_v2",
        lambda *_args, **_kwargs: pytest.fail(
            "unselected themes reached document identity binding"
        ),
    )
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status in {"planned", "failed", "clarify"}


def test_two_independent_goals_one_kb_use_instance_authorization(tmp_path) -> None:
    candidate, envelope, packet = _query_context(
        (
            ("介绍差旅报销", "knowledge.question_answer"),
            ("介绍费用审批", "knowledge.question_answer"),
        )
    )
    _, service, model, _, _, _ = _runtime(tmp_path, enabled=True)
    model.response = candidate.model_dump(mode="json")
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a",),
            ),
        }
    )
    result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "failed"
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(model.calls) == 1


@pytest.mark.parametrize("count", (8, 10))
def test_runtime_candidate_preserves_each_same_type_goal(count: int) -> None:
    candidate, envelope, packet = _query_context(
        tuple((f"介绍主题{i}", "knowledge.question_answer") for i in range(count))
    )
    if count == 10:
        last = candidate.goal_candidates[-1].model_copy(
            update={
                "depends_on_candidate_ids": ("g9",),
            }
        )
        candidate = candidate.model_copy(
            update={
                "goal_candidates": (*candidate.goal_candidates[:-1], last),
            }
        )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a",),
            ),
        }
    )
    model = _Model(candidate.model_dump(mode="json"))
    routing = GoalRoutingService(
        goal_registry=_GOAL_REGISTRY,
        agent_registry=_registry_for_documents(),
        semantic_understanding=SemanticUnderstanding(model, contract_version="v2"),
        reference_date=NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        multi_goal_route_entry_enabled=True,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant:many",
    )
    recorded = []
    prepared = routing.route(
        packet=packet,
        envelope=envelope,
        lineage=SimpleNamespace(record=lambda name, item: recorded.append((name, item))),
    )
    assert isinstance(prepared, MultiGoalRoutingCandidateV1)
    assert len(prepared.resolved.goal_resolutions) == count
    assert tuple(prepared.goal_ids) == tuple(f"g{i + 1}" for i in range(count))
    assert [(name, item.count) for name, item in recorded] == [
        ("understanding.candidate.created", count),
        ("slots.resolved", count),
    ]
    if count == 10:
        assert prepared.resolved.candidate.goal_candidates[-1].depends_on_candidate_ids == ("g9",)
    assert len(model.calls) == 1


@pytest.mark.parametrize("execution_enabled", [False, True])
def test_v4_document_clarification_uses_existing_chat_result_shape(
    tmp_path, execution_enabled
) -> None:
    routing, service, model, store, envelope, packet = _runtime(
        tmp_path,
        enabled=True,
        second_name="另一本手册.pdf",
    )
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )

    service._multi_goal_execution_enabled = execution_enabled
    service._goal_continuation_references = SqliteGoalContinuationStore(
        store._sessions, _Secrets(), enabled=True
    )
    candidate = routing.route(packet=packet, envelope=envelope)
    assert isinstance(candidate, MultiGoalRoutingCandidateV1)
    assert tuple(candidate.goal_ids) == ("g1", "g2")
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify"
    assert first.plan is None and first.grant is None
    assert first.clarification.safe_question == "请明确第 2 项所指的文档完整名称。"
    assert len(model.calls) == 2  # two explicit calls in this test
    pending = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW + timedelta(seconds=1),
    )
    assert pending.schema_version == "pending-route-state.v4"
    followup = _followup(envelope)
    followup = followup.model_copy(
        update={
            "query_input": followup.query_input.model_copy(
                update={
                    "raw_query": "另一本手册.pdf",
                }
            ),
        }
    )
    resumed = service.plan(
        packet=packet,
        envelope=followup,
        continuation=PendingRouteResume(
            pending_route_state_id=first.clarification.pending_route_state_ref,
            resume_token=first.clarification.resume_token,
        ),
    )
    if execution_enabled:
        assert resumed.status == "planned", resumed.reason_codes
        handoff = resumed.multi_goal_handoff
        assert handoff.route.schema_version == "route-plan.v4"
        assert handoff.grant.request_id == followup.request_context.request_id
        assert (
            handoff.original_context.query_envelope.request_context.request_id
            == envelope.request_context.request_id
        )
        from app.tests.test_multi_goal_execution_plan_compiler import _compiler

        compiled = _compiler(now=service._clock()).compile(
            route=handoff.route,
            grant=handoff.grant,
            envelope=handoff.envelope,
            packet=handoff.packet,
            resolved=handoff.resolved,
            goal_ids=handoff.goal_ids,
            document_decision=handoff.document_decision,
            original_context=handoff.original_context,
            previous_pending_state=handoff.previous_pending_state,
            max_calls=2,
            max_elapsed_ms=20_000,
        )
        assert len(compiled.plan.nodes) == 2
    else:
        assert resumed.status == "failed"
        assert resumed.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert resumed.plan is None and resumed.grant is None
    assert len(model.calls) == 2  # continuation reuses sealed semantics, not the model


def test_new_question_closes_v4_pending_for_flag_off_rollback(tmp_path) -> None:
    _, service, _, store, envelope, packet = _runtime(
        tmp_path,
        enabled=True,
        second_name="另一本手册.pdf",
    )
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify"
    assert (
        service._clarification.pending_for_packet(
            envelope=_followup(envelope),
            packet=packet,
            continuation=None,
            now=NOW + timedelta(seconds=2),
        )
        is None
    )
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=NOW + timedelta(seconds=2),
        )
        is None
    )
