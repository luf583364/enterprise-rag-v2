"""Document presentation reuses verified claims, dimensions and citation identities."""

from dataclasses import replace
import json

import pytest

from app.application.delivery.goal_delivery_projection import render_goal_delivery_entry
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    _legacy_knowledge_context,
)
from app.domain.agent_run.goal_delivery import GoalDeliveryClaimV1, GoalDeliveryEntryV2
from app.tests.test_knowledge_semantic_analysis import Completion, knowledge_input


def _entry(intent="summary", *, filename="产品说明.md", dimensions=True):
    texts = (
        "### 技术路线\n\n资料描述了连续生产工艺。",
        "### 产品定位\n\n产品面向工业应用。",
        "> 采用连续生产工艺。",
    )
    return GoalDeliveryEntryV2(
        ordinal=1,
        goal_id="goal:document",
        requirement_id="requirement:document",
        standalone_query=f"请归纳《{filename}》的技术路线和产品定位，并引用原文。",
        output_intent=intent,
        outcome="ready",
        reason_codes=("GOAL_DELIVERY_READY",),
        limitation_codes=("DOCUMENT_CONTENT_DATE_UNREVIEWED", "KNOWLEDGE_ANSWER_INCOMPLETE"),
        claims=tuple(
            GoalDeliveryClaimV1(
                claim_id=f"claim:{i}",
                text=text,
                dimension_id=("technology" if i != 2 else "positioning") if dimensions else None,
                evidence_ids=(f"evidence:{i}",),
                citation_ids=(f"citation:{i}",),
            )
            for i, text in enumerate(texts, 1)
        ),
    )


@pytest.mark.parametrize("incomplete", [False, True])
def test_date_only_delivery_does_not_invent_missing_content(incomplete):
    from datetime import UTC, datetime
    from app.application.delivery.goal_delivery_projection import (
        project_goal_delivery_answer_view,
        render_goal_delivery_text,
    )
    from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
    from app.domain.agent_run.goal_delivery import GoalDeliveryProjectionV2

    codes = ("DOCUMENT_CONTENT_DATE_UNREVIEWED",) + (
        ("KNOWLEDGE_ANSWER_INCOMPLETE",) if incomplete else ()
    )
    entry = _entry("answer").model_copy(update={"limitation_codes": codes})
    projection = GoalDeliveryProjectionV2.build(
        request_id="r1",
        trace_id="r1",
        actor_id="actor",
        release_id="release",
        delivery_request_hash="a" * 64,
        outcome="partial",
        entries=(entry,),
        citation_catalog=tuple(
            CitationCatalogItemV1(
                evidence_id=f"evidence:{i}", citation_id=f"citation:{i}", source_type="chunk"
            )
            for i in range(1, 4)
        ),
        projected_at=datetime.now(UTC),
        reason_codes=("GOAL_DELIVERY_PARTIAL",),
    )
    rendered = render_goal_delivery_text(projection)
    assert ("资料缺口" in rendered) is incomplete
    assert "业务日期未审核" in rendered
    assert all(claim.text in rendered for claim in entry.claims)
    assert rendered.count("〔") == 3
    assert all(
        rendered.index("业务日期未审核") < rendered.index(claim.text) for claim in entry.claims
    )
    assert "资料时效性限制见正文" not in rendered
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    assert view.status == "partial"
    assert ("GOAL_DELIVERY_DOCUMENT_DATE_ONLY" in view.reason_codes) is not incomplete
    assert view.blocks[0].body == rendered


@pytest.mark.parametrize("intent", ["summary", "comparison"])
@pytest.mark.parametrize("filename", ["材料手册.md", "合同说明2025.docx"])
def test_document_paragraphs_group_only_known_dimensions_and_keep_every_citation(intent, filename):
    entry = _entry(intent, filename=filename)
    before = entry.model_dump_json()
    numbers = {f"citation:{i}": i * 2 for i in range(1, 4)}
    text = render_goal_delivery_entry(entry, numbers, document_narrative=True)
    assert entry.standalone_query not in text
    assert ("文档归纳" if intent == "summary" else "文档比较") in text
    assert "部分回答" in text and "业务日期未审核" in text
    assert "technology" not in text and "positioning" not in text
    for i, claim in enumerate(entry.claims, 1):
        separator = "\n\n" if "\n" in claim.text else ""
        assert f"{claim.text}{separator}〔{i * 2}〕" in text
        assert f"- {claim.text}" not in text
    assert (
        text.index(entry.claims[0].text)
        < text.index(entry.claims[2].text)
        < text.index(entry.claims[1].text)
    )
    assert entry.model_dump_json() == before


def test_without_dimensions_delivery_keeps_the_verified_analysis_order():
    entry = _entry(dimensions=False)
    text = render_goal_delivery_entry(
        entry, {f"citation:{i}": i for i in range(1, 4)}, document_narrative=True
    )
    positions = [text.index(claim.text) for claim in entry.claims]
    assert positions == sorted(positions)


def test_single_answer_preserves_verified_markdown_and_order_with_dimension_metadata():
    entry = _entry("answer")
    texts = ("办理：按表申请。", "### 【例外】\n\n**仅限紧急情况**", "- 条件\n  - 说明")
    entry = entry.model_copy(
        update={
            "claims": tuple(
                c.model_copy(update={"text": t}) for c, t in zip(entry.claims, texts, strict=True)
            ),
            "limitation_codes": (),
        }
    )
    numbers = {f"citation:{i}": i for i in range(1, 4)}
    assert render_goal_delivery_entry(entry, numbers, include_heading=False) == (
        "办理：按表申请。〔1〕\n\n### 【例外】\n\n**仅限紧急情况**\n\n〔2〕\n\n- 条件\n  - 说明\n\n〔3〕"
    )


def test_legacy_and_non_document_answers_keep_their_existing_rendering():
    numbers = {f"citation:{i}": i for i in range(1, 4)}
    entry = _entry()
    legacy = render_goal_delivery_entry(entry, numbers)
    assert entry.standalone_query in legacy
    assert "\n\n### 技术路线\n\n资料描述了连续生产工艺。\n\n〔1〕" in legacy
    assert "- > 采用连续生产工艺。〔3〕" in legacy
    ordinary = entry.model_copy(update={"output_intent": "answer"})
    assert render_goal_delivery_entry(
        ordinary, numbers, document_narrative=True
    ) == render_goal_delivery_entry(ordinary, numbers)


def _comparison_entry():
    sections = (
        ("overview", "两份资料分别介绍产品工艺和设备维护要求。"),
        ("purpose", "### 文档用途\n\n产品说明介绍连续生产工艺；维护手册说明设备检查要求。"),
        ("focus", "### 关注重点\n\n产品说明关注生产流程，维护手册关注定期检查。"),
        ("quotation", "### 原文依据\n\n> 设备需要定期检查。"),
    )
    return _entry("comparison").model_copy(
        update={
            "claims": tuple(
                GoalDeliveryClaimV1(
                    claim_id=f"comparison:{i}",
                    text=text,
                    dimension_id=dimension,
                    evidence_ids=("evidence:a", "evidence:b"),
                    citation_ids=("citation:1", "citation:2"),
                )
                for i, (dimension, text) in enumerate(sections, 1)
            ),
        }
    )


def test_multi_document_comparison_retains_both_source_references_per_aspect():
    entry = _comparison_entry()
    text = render_goal_delivery_entry(
        entry, {"citation:1": 1, "citation:2": 2}, document_narrative=True
    )
    assert "产品说明" in text and "维护手册" in text
    assert text.count("〔1〕〔2〕") == len(entry.claims)
    assert "### 文档用途" in text and "### 关注重点" in text


@pytest.mark.parametrize("intent", ["summary", "comparison"])
@pytest.mark.parametrize("filename", ["设备指南.md", "项目计划2026.docx"])
def test_document_generator_uses_existing_claim_text_for_verified_topic_structure(intent, filename):
    source = "采用连续生产工艺。产品面向工业应用。"
    value = knowledge_input(source, query="归纳或比较资料内容，并引用原文。", file_name=filename)
    context = replace(
        _legacy_knowledge_context(value, None, allow_business_records=False), document_task=intent
    )

    def respond(request):
        payload = json.loads(request.prompt.splitlines()[-1])
        assert payload["DOCUMENT_TASK"] == intent
        assert "Do not prefix every claim with the full filename" in request.prompt
        assert "Attribute each statement to its document by exact file_name" not in request.prompt
        return json.dumps(
            {
                "answer_kind": "direct_answer",
                "missing_conditions": [],
                "claims": [
                    {
                        "text": "### 技术路线\n\n资料描述连续生产工艺。",
                        "evidence_ids": [payload["EVIDENCE"][0]["evidence_id"]],
                        "risk_level": "high",
                    },
                    {
                        "text": "> 采用连续生产工艺。",
                        "evidence_ids": [payload["EVIDENCE"][0]["evidence_id"]],
                        "risk_level": "high",
                    },
                ],
            }
        )

    completion = Completion(respond)
    strategy = KnowledgeQuestionAnswerStrategy(completion)
    result = strategy._propose(context, started=strategy._completion.clock())
    assert result.outcome in {"ready", "ready_with_limitations"}, result.reason_codes
    assert len(result.claims) == 2 and len(completion.requests) == 1
    assert result.claims[0].text.startswith("### 技术路线\n\n")
    assert all(c.evidence_ids for c in result.claims)


@pytest.mark.parametrize(
    "quote", ["> 未经核验的另一段话。", "> 采用连续生产…工艺。", "> 产品面向航空应用。"]
)
def test_invented_or_rewritten_quotation_cannot_become_a_document_claim(quote):
    value = knowledge_input("采用连续生产工艺。产品面向工业应用。", query="归纳资料，并引用原文。")
    context = replace(
        _legacy_knowledge_context(value, None, allow_business_records=False),
        document_task="summary",
    )

    def respond(request):
        payload = json.loads(request.prompt.splitlines()[-1])
        return json.dumps(
            {
                "answer_kind": "direct_answer",
                "missing_conditions": [],
                "claims": [
                    {
                        "text": quote,
                        "evidence_ids": [payload["EVIDENCE"][0]["evidence_id"]],
                        "risk_level": "high",
                    },
                ],
            }
        )

    strategy = KnowledgeQuestionAnswerStrategy(Completion(respond))
    result = strategy._propose(context, started=strategy._completion.clock())
    assert result.reason_codes == ("KNOWLEDGE_DOCUMENT_QUOTE_UNSUPPORTED",)
    assert not result.claims


def test_quotation_must_exist_in_its_cited_document_not_another_available_document():
    value = knowledge_input(
        "设备需要定期检查。", "产品面向工业应用。", query="比较两份文档并引用原文。"
    )
    context = replace(
        _legacy_knowledge_context(value, None, allow_business_records=False),
        document_task="comparison",
    )

    def respond(request):
        payload = json.loads(request.prompt.splitlines()[-1])
        return json.dumps(
            {
                "answer_kind": "direct_answer",
                "missing_conditions": [],
                "claims": [
                    {
                        "text": "> 产品面向工业应用。",
                        "evidence_ids": [
                            next(
                                item["evidence_id"]
                                for item in payload["EVIDENCE"]
                                if item["text"] == "设备需要定期检查。"
                            )
                        ],
                        "risk_level": "high",
                    },
                ],
            }
        )

    strategy = KnowledgeQuestionAnswerStrategy(Completion(respond))
    result = strategy._propose(context, started=strategy._completion.clock())
    assert result.reason_codes == ("KNOWLEDGE_DOCUMENT_QUOTE_UNSUPPORTED",)
    assert not result.claims
