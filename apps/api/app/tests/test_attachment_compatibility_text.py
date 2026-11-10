"""Regression: valid nullable Delivery titles must not fail attachment answers."""

import pytest

from app.application.delivery.answer_view_projector_v1 import attachment_compatibility_text
from app.domain.agent_run.answer_view_model import (
    AnswerViewModelV1,
    FindingItemV1,
    KeyFindingsBlockV1,
    SummaryBlockV1,
)
from app.tests.test_answer_view_model_contract_v1 import _view


def _with_block(block) -> AnswerViewModelV1:
    # Revalidate the entire DTO and its citation closure, not an untyped mock.
    return AnswerViewModelV1.create(**_view().model_dump(exclude={"blocks"}), blocks=(block,))


@pytest.mark.parametrize(
    ("headline", "label", "title"),
    [
        (None, None, "结论"),
        (None, "文件概览", "文件概览"),
        ("", None, "结论"),
        (" \t", " \n", "结论"),
        ("  已有标题  ", None, "已有标题"),
        ("  已有标题  ", "文件概览", "已有标题"),
    ],
)
def test_nullable_summary_titles_preserve_body_and_view(headline, label, title):
    base = _view().blocks[0]
    block = SummaryBlockV1(
        **base.model_dump(exclude={"headline", "label"}), headline=headline, label=label
    )
    view = _with_block(block)
    before = view.model_dump_json()

    assert attachment_compatibility_text(view) == f"## {title}\n\n{block.body}"
    assert view.model_dump_json() == before


@pytest.mark.parametrize(
    ("label", "title", "marker"),
    [
        (None, "核心发现", "1."),
        ("", "核心发现", "1."),
        (" \t", "核心发现", "1."),
        ("  行动建议  ", "行动建议", "1."),
        ("原有发现标题", "原有发现标题", "1."),
    ],
)
def test_nullable_findings_labels_preserve_claim_and_citations(label, title, marker):
    base = _view().blocks[0]
    finding = FindingItemV1(
        finding_id="finding-1",
        text="已验证的附件内容。",
        statement_kind="fact",
        claim_id=base.binding.claim_ids[0],
        citation_ids=("citation-1",),
        evidence_ids=("evidence-1",),
    )
    view = _with_block(
        KeyFindingsBlockV1(
            block_id="findings",
            order=0,
            binding=base.binding,
            citation_ids=base.citation_ids,
            label=label,
            items=(finding,),
        )
    )
    before = view.model_dump_json()

    assert attachment_compatibility_text(view) == f"## {title}\n\n{marker} {finding.text}"
    assert view.model_dump_json() == before
