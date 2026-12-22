"""Separate, source-bound document fields must not turn into a full comparison."""

import json
from types import SimpleNamespace

import pytest

from app.application.analysis import goal_document_analysis as analysis
from app.application.delivery.goal_delivery_projection import _subject_limitation
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.claims import ClaimScopeV2, EvidenceReferenceV2, VerifiedClaimV2
from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED
from app.domain.query_routing.intent_taxonomy import document_field_lookup, historical_market_lookup


HISTORICAL = "2022年全球纺织材料市场报告中，运动器械和运输设备两个市场相较2021年分别怎样变化？"


def test_length_preserves_object_and_exact_source_clauses():
    from app.tests.test_document_lookup import document_lookup, evidence, request_for

    query = "《简报》和《目录》分别说涂布生产线有多长？能否直接认定一个数为最终实测值？"
    left = "建成国内单线最长（240米）、速度最快的涂布生产线"
    right = "建成全国单线最长（310米）、运行速度最快（17米/分钟）的涂布生产线"
    first = evidence(f"本地项目，{left}，预计下一年度投产。", name="简报.pdf")
    second = evidence(f"厂区已建成。{right}。", name="目录.docx")
    second.subject_refs = ("t",)
    second.content.file_id = "other"
    request = request_for(query, [second, first], "简报.pdf")
    request.entries[0].goal.subjects += (
        SimpleNamespace(subject_id="t", display_label="目录.docx"),
    )
    assert document_lookup(request) == ((first, left), (second, right))
    for text in (
        "同一厂区另有一条长310米的其他生产线。",
        "涂布生产线长310米/分钟。",
        "涂布生产线长度为310米至350米。",
        "计划建设，" + right,
        "更正，" + right,
        "并未" + right,
        right + "。涂布生产线长度为320米。",
        "涂布生产线速度为17米/分钟。",
    ):
        second.content.text = text
        assert not document_lookup(request)
    second.content.text = "涂布生产线长度为300米。"
    assert document_lookup(request)[1] == (second, "涂布生产线长度为300米")
    second.content.file_id = first.content.file_id
    assert not document_lookup(request)


def test_each_length_claim_is_verified_against_its_own_source(monkeypatch):
    from app.application.analysis import goal_analysis_handoff
    from app.domain.agent_run.execution_result import Freshness, TemporalScope
    from app.tests.test_document_lookup import evidence, request_for

    query = "《行业简报》和《生产目录》分别说输送带有多长？能否直接认定一个数为最终实测值？"
    first = evidence("输送带全长43米。", name="行业简报.pdf")
    second = evidence("输送带长度为47米。", name="生产目录.pdf")
    second.subject_refs = ("t",)
    second.content.file_id = "second"
    for i, item in enumerate((first, second)):
        item.evidence_id = f"ev{i}"
        item.evidence_hash = str(i) * 64
        item.entity_refs = ()
        item.freshness = Freshness(status="unknown", reason_code=DOCUMENT_CONTENT_DATE_UNREVIEWED)
        item.temporal_scope = TemporalScope()
    request = request_for(query, [second, first], "行业简报.pdf")
    entry = request.entries[0]
    entry.goal.ordinal = 1
    entry.goal.subjects += (SimpleNamespace(subject_id="t", display_label="生产目录.pdf"),)
    status = SimpleNamespace(goal_id="g", evidence_ids=("ev0", "ev1"), citation_ids=("c0", "c1"))
    request = request.model_copy(update={"status_batch": SimpleNamespace(entries=(status,))})
    # The fixture replaces the sealed handoff only. Run the real excerpt and scope verifier.
    monkeypatch.setattr(goal_analysis_handoff, "require_goal_analysis_request", lambda r: r)
    result = analysis._analyze_subjects(
        request,
        entry,
        AnalysisBudget(
            max_claims=2, max_comparison_cells=2, max_output_tokens=1024, max_duration_ms=1000
        ),
        None,
        None,
        monotonic_clock_ns=lambda: 0,
        paired_fields=document_field_lookup(query),
    )
    assert result.outcome == "verified" and result.limitation_codes == (
        DOCUMENT_CONTENT_DATE_UNREVIEWED,
    )
    assert [
        (c.text, c.scope.subject_refs, c.evidence_refs[0].evidence_id)
        for c in result.verified_claims
    ] == [
        ("输送带全长43米", ("s",), "ev0"),
        ("输送带长度为47米", ("t",), "ev1"),
    ]
    assert "不能直接认定" in _subject_limitation(result, result.subject_results[1])


@pytest.mark.parametrize(
    "query",
    [
        HISTORICAL.replace("2021", "2020"),
        HISTORICAL.replace("2021", "2023"),
        HISTORICAL.replace("运动器械", "当前运动器械"),
        HISTORICAL.replace("运动器械", "运输设备"),
        HISTORICAL.replace("运输设备", "船舶和运输设备"),
        HISTORICAL.replace("运输设备", "运输设备预测"),
        HISTORICAL.replace("运输设备", "运输设备2021年"),
        HISTORICAL.replace("运输设备", "运输设备第一季度"),
        HISTORICAL + "并判断最新市场走势。",
        "不要依据" + HISTORICAL,
    ],
)
def test_historical_lookup_rejects_extra_conditions_and_ambiguous_markets(query):
    assert historical_market_lookup(query, reference_year=2025) is None


def test_historical_lookup_only_reads_completed_years():
    assert historical_market_lookup(HISTORICAL, reference_year=2022) is None
    assert historical_market_lookup(HISTORICAL, reference_year=2023) == (
        "2022年全球纺织材料市场报告",
        2022,
        2021,
        ("运动器械", "运输设备"),
    )


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("version", "内部版"),
        ("time", "当前"),
        ("time", "2018年"),
        ("comparison_basis", "近三年同比"),
        ("business_identifier", "A100"),
    ],
)
def test_historical_lookup_cannot_discard_other_conditions(kind, value):
    from app.domain.agent_run.understanding import (
        MultiGoalUnderstandingError,
        parse_understanding_candidate_v2,
    )
    from app.tests.test_multi_goal_route_entry_v1 import _quoted_source_case

    candidate, _, _ = _quoted_source_case(HISTORICAL, "运动器械", "comparison")
    response = candidate.model_dump(mode="json")
    response["goal_candidates"][0]["per_goal_constraints"] = [
        {"kind": kind, "value_candidate": value}
    ]
    with pytest.raises(MultiGoalUnderstandingError, match="SEMANTIC_UNCERTAIN"):
        parse_understanding_candidate_v2(json.dumps(response), effective_query=HISTORICAL)


@pytest.mark.parametrize(
    "query",
    [
        "全文对比《甲》和《乙》，分别列出产品长度。",
        "对照《甲》和《乙》，分别总结全文和成立时间。",
        "《甲》和《乙》分别说长度相差多少？",
        "《甲》和《乙》分别列出最新产能。",
        "《甲》和《乙》分别说输送带有多长？哪份更可信？",
        "《甲》和《甲》分别列出生产线长度。",
        "不要对照《甲》和《乙》，分别给出生产日期。",
        "《甲》和《乙》和《丙》分别给出生产日期。",
        "《甲》和《乙》分别介绍产品。",
    ],
)
def test_no_excerpt_shortcut_for_comparisons_or_ambiguous_requests(query):
    assert document_field_lookup(query) is None


@pytest.fixture
def case():
    subjects = tuple(SimpleNamespace(subject_id=s, display_label=s + ".pdf") for s in ("a", "b"))
    goal = SimpleNamespace(
        ordinal=1,
        goal_id="g",
        requirement_id="req",
        subjects=subjects,
        output_intent="answer",
        standalone_query="《a》和《b》分别说产线有多长？",
        depends_on_goal_ids=(),
    )
    items = tuple(
        SimpleNamespace(
            goal_id="g",
            subject_refs=(s.subject_id,),
            content=SimpleNamespace(file_name=s.display_label, file_id=s.subject_id),
        )
        for s in subjects
    )
    status = SimpleNamespace(goal_id="g", evidence_ids=("ea", "eb"), citation_ids=("ca", "cb"))
    req = SimpleNamespace(
        evidence_view=SimpleNamespace(items=items), status_batch=SimpleNamespace(entries=(status,))
    )
    return req, SimpleNamespace(goal=goal)


@pytest.mark.parametrize(
    "reply,reason",
    [
        ({"first": True, "second": True, "outcome": "complete"}, None),
        ({"first": False, "second": True, "outcome": "complete"}, "INCOMPLETE"),
        ({"first": True, "second": True, "outcome": "incomplete"}, "INCOMPLETE"),
        ({"first": True, "second": True, "outcome": "conflicting"}, "CONFLICT"),
        ({"first": True, "second": True, "outcome": "complete", "extra": 1}, "COVERAGE_INVALID"),
        ({"first": True, "second": "true", "outcome": "complete"}, "COVERAGE_INVALID"),
        ({"outcome": "complete"}, "COVERAGE_INVALID"),
    ],
)
def test_joint_fields_coverage_keeps_disjoint_provenance(case, reply, reason):
    from app.application.analysis.knowledge_semantic_analysis import (
        KnowledgeSemanticEntailmentVerifier,
    )
    from app.tests.test_knowledge_semantic_analysis import Completion

    request, entry = case
    request.request_id = "request-1"
    request.budget = AnalysisBudget(
        max_claims=4, max_comparison_cells=2, max_output_tokens=2048, max_duration_ms=1000
    )
    entry.directive = SimpleNamespace(
        resolved_query="《a》和《b》分别写的厂区和投运年份是什么？",
        dimension_requirements=(),
        dimension_ids=(),
    )
    groups = []
    for item, text in zip(
        request.evidence_view.items, ("厂区在北岸", "投运年份为2012年"), strict=True
    ):
        (sid,) = item.subject_refs
        item.requirement_id = "req"
        item.evidence_id = "e" + sid
        item.evidence_hash = sid * 64
        groups.append(
            (
                VerifiedClaimV2(
                    claim_id="private-" + sid,
                    statement_kind="fact",
                    text=text,
                    scope=ClaimScopeV2(subject_refs=(sid,)),
                    evidence_refs=(
                        EvidenceReferenceV2(
                            evidence_id=item.evidence_id,
                            requirement_id="req",
                            evidence_hash=item.evidence_hash,
                        ),
                    ),
                ),
            )
        )
    completion = Completion(json.dumps(reply))
    verifier = KnowledgeSemanticEntailmentVerifier(completion)
    mismatch = "KNOWLEDGE_ANSWER_COVERAGE_SCOPE_MISMATCH"
    assert verifier.assess_paired_coverage(request, entry, *reversed(groups)) == mismatch
    assert verifier.assess_paired_coverage(request, entry, groups[0], ()) == mismatch
    request.evidence_view.items[1].evidence_hash = "c" * 64
    assert verifier.assess_paired_coverage(request, entry, *groups) == mismatch
    request.evidence_view.items[1].evidence_hash = "b" * 64
    assert not completion.requests
    assert verifier.assess_paired_coverage(request, entry, *groups) == (
        "KNOWLEDGE_ANSWER_" + reason if reason else None
    )
    (call,) = completion.requests
    assert all(value in call.prompt for value in ("北岸", "2012年", "a.pdf", "b.pdf"))
    assert "private-" not in call.prompt


def test_distinct_subject_evidence_must_match_names_and_ids(case):
    request, entry = case
    first, second = request.evidence_view.items
    assert analysis._has_distinct_field_sources(request, entry.goal)
    request.evidence_view.items = (first,)
    assert not analysis._has_distinct_field_sources(request, entry.goal)
    request.evidence_view.items = (first, second)
    second.content.file_id = "a"
    assert not analysis._has_distinct_field_sources(request, entry.goal)
    second.content.file_id = "b"
    second.subject_refs = ("a", "b")
    assert not analysis._has_distinct_field_sources(request, entry.goal)
    second.subject_refs = ("b",)
    second.content.file_name = "other.pdf"
    assert not analysis._has_distinct_field_sources(request, entry.goal)


@pytest.mark.parametrize(
    "mode, outcome, reason",
    [
        ("complete", "verified", "GOAL_SUBJECT_FACTS_ASSESSED"),
        ("short_checks", "failed", "KNOWLEDGE_SEMANTIC_RESPONSE_INVALID"),
        ("unsupported", "refused", "KNOWLEDGE_SEMANTIC_NOT_ENTAILED"),
        ("conflict", "refused", "KNOWLEDGE_ANSWER_CONFLICT"),
        ("swap", "refused", "KNOWLEDGE_SEMANTIC_VERIFIER_SCOPE_MISMATCH"),
    ],
)
def test_paired_verifier_keeps_other_source_for_conflicts_only(
    case, monkeypatch, mode, outcome, reason
):
    from dataclasses import replace

    from app.application.analysis import knowledge_semantic_analysis as semantic
    from app.tests.test_knowledge_semantic_analysis import Completion, knowledge_input

    request, entry = case
    facts = ["北园区，产线已投用。产线全长32米。", "南园区，产线已投用。产线全长51米。"]
    context = semantic._legacy_knowledge_context(
        knowledge_input(*facts, query=entry.goal.standalone_query),
        None,
        allow_business_records=False,
    )
    items = []
    for item, bound in zip(context.items, request.evidence_view.items, strict=True):
        (sid,) = bound.subject_refs
        bound.requirement_id = "req"
        bound.evidence_id = "e" + sid
        bound.evidence_hash = sid * 64
        content = item.candidate.content.model_copy(
            update={"file_name": bound.content.file_name, "file_id": sid}
        )
        bound.freshness = item.candidate.freshness
        bound.temporal_scope = item.candidate.temporal_scope
        candidate = replace(item.candidate, content=content, subject_refs=(sid,))
        items.append(replace(item, evidence_id=bound.evidence_id, candidate=candidate))
    budget = AnalysisBudget(
        max_claims=6, max_comparison_cells=4, max_output_tokens=8192, max_duration_ms=5000
    )
    request.entries, request.request_id, request.budget = (entry,), context.request_id, budget
    entry.directive = context.directive
    # Replace only the sealed input fixture. Run both real subject checks and joint coverage.
    monkeypatch.setattr(
        semantic,
        "_goal_knowledge_context",
        lambda *args, budget: replace(context, items=tuple(items), budget=budget),
    )
    monkeypatch.setattr(analysis, "document_lookup", lambda _: ())
    assert analysis._has_distinct_field_sources(request, entry.goal)

    def draft(call):
        data = json.loads(call.prompt.split("\n", 1)[1])
        (ev,) = data["EVIDENCE"]
        texts = [part + "。" for part in ev["text"].split("。") if part]
        return json.dumps(
            dict(
                answer_kind="direct_answer",
                missing_conditions=[],
                claims=[
                    dict(
                        text=text,
                        subject_id=ev["subject_refs"][0],
                        evidence_ids=[ev["evidence_id"]],
                    )
                    for text in texts
                ],
            )
        )

    def review(call):
        data = json.loads(call.prompt.split("\n", 1)[1])
        claims = data["CLAIMS"]
        decisions = [
            dict(
                claim_id=c["claim_id"],
                outcome="supported",
                relevance="answers_question",
                evidence_ids=c["evidence_ids"],
            )
            for c in claims
        ]
        decisions[0]["checks"] = ["supported"] * (1 if mode == "short_checks" else 2)
        if mode in {"conflict", "unsupported"}:
            decisions[1].update(outcome=mode, evidence_ids=[])
        if mode == "swap":
            decisions[1]["evidence_ids"] = [
                next(
                    e["evidence_id"]
                    for e in data["EVIDENCE"]
                    if e["evidence_id"] not in claims[1]["evidence_ids"]
                )
            ]
        return json.dumps(dict(decisions=decisions))

    completion = Completion(
        draft, review, draft, review, '{"first":true,"second":true,"outcome":"complete"}'
    )
    result = analysis._analyze_subjects(
        request,
        entry,
        budget,
        semantic.KnowledgeQuestionAnswerStrategy(completion, subject_clarification_v1=True),
        semantic.KnowledgeSemanticEntailmentVerifier(completion, subject_clarification_v1=True),
        monotonic_clock_ns=lambda: 0,
        quality_v1=True,
        paired_fields="fields",
    )
    assert result.outcome == outcome and reason in result.reason_codes, result.reason_codes
    if mode != "complete":
        assert len(completion.requests) == 2 and not result.verified_claims
        assert "GOAL_ANALYSIS_VERIFIED" not in result.reason_codes
        return
    assert len(completion.requests) == 5 and len(result.verified_claims) == 4
    for call, label in zip(completion.requests[1:4:2], ("a.pdf", "b.pdf"), strict=True):
        payload = json.loads(call.prompt.split("\n", 1)[1])
        (target,) = payload["REQUESTED_SUBJECTS"]
        assert target["label"] == label
        assert all(c["subject_refs"] == [target["subject_id"]] for c in payload["CLAIMS"])
        assert {e["text"] for e in payload["EVIDENCE"]} == set(facts)


@pytest.mark.parametrize("mode", ["fields", "measurement", "missing", "incomplete"])
def test_both_documents_must_have_complete_verified_fields(case, monkeypatch, mode):
    request, entry = case
    budget = AnalysisBudget(
        max_claims=4, max_comparison_cells=2, max_output_tokens=2048, max_duration_ms=1000
    )
    if mode == "measurement":
        entry.goal.standalone_query += "能否直接认定其中任一数值为最终实测值？"

    def assess(request, entry, budget, strategy, verifier, *, subject_id, quality_v1, **kwargs):
        assert quality_v1
        if mode == "missing" and subject_id == "b":
            return analysis._terminal_entry(
                request,
                entry,
                budget,
                "a" * 64,
                outcome="refused",
                reason_codes=("KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",),
                elapsed_ms=0,
            )
        claim = VerifiedClaimV2(
            claim_id=subject_id,
            statement_kind="fact",
            text=subject_id + "的产线长度为10米。",
            scope=ClaimScopeV2(subject_refs=(subject_id,)),
            evidence_refs=(
                EvidenceReferenceV2(
                    evidence_id="e" + subject_id,
                    requirement_id="req",
                    evidence_hash="b" * 64,
                ),
            ),
        )
        limitations = (DOCUMENT_CONTENT_DATE_UNREVIEWED,)
        if mode == "incomplete" and subject_id == "b":
            limitations += ("KNOWLEDGE_ANSWER_INCOMPLETE",)
        return analysis._result_entry(
            request,
            entry,
            budget,
            "b" * 64,
            outcome="verified",
            verified_claims=(claim,),
            reason_codes=("GOAL_ANALYSIS_VERIFIED",),
            limitation_codes=limitations,
            elapsed_ms=0,
        )

    monkeypatch.setattr(analysis, "_analyze_goal_entry", assess)
    result = analysis._analyze_subjects(
        request,
        entry,
        budget,
        None,
        None,
        monotonic_clock_ns=lambda: 0,
        quality_v1=True,
        paired_fields=document_field_lookup(entry.goal.standalone_query),
    )
    if mode in {"missing", "incomplete"}:
        assert result.outcome == "refused" and not result.verified_claims
        return
    assert result.outcome == "verified"
    assert [c.evidence_refs[0].evidence_id for c in result.verified_claims] == ["ea", "eb"]
    for subject in result.subject_results:
        notice = _subject_limitation(result, subject)
        assert "未作全文比较" in notice and "业务日期未审核" in notice
        assert ("实测值" in notice) == (mode == "measurement")


@pytest.mark.parametrize("verb", ["说明", "给出", "列出", "提到", "写明", "标注", "说", ""])
@pytest.mark.parametrize("target", ["高架桥", "排水管道"])
def test_field_request_keeps_the_same_object_through_extraction(verb, target):
    from app.tests.test_document_lookup import document_lookup, evidence, request_for

    query = f"请对照《东段记录》与《西段记录》，请各自{verb}{target}有多长？"
    assert document_field_lookup(query) == "fields"
    east = evidence(f"{target}全长12米。", name="东段记录.pdf")
    west = evidence(f"{target}长度为9米。", name="西段记录.pdf")
    west.subject_refs = ("w",)
    west.content.file_id = "west"
    req = request_for(query, [west, east], "东段记录.pdf")
    req.entries[0].goal.subjects += (SimpleNamespace(subject_id="w", display_label="西段记录.pdf"),)
    assert document_lookup(req) == ((east, f"{target}全长12米"), (west, f"{target}长度为9米"))
    west.content.text = "另一设施全长9米。"
    assert not document_lookup(req)
