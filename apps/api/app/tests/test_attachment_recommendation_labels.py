"""Delivery retains the verified recommendation category in text-only history."""

import json

import pytest

from app.application.delivery.answer_view_projector_v1 import (
    DeterministicAnswerViewProjectorV1,
    attachment_compatibility_text,
)
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.tests import test_attachment_document_template as fixture
from app.tests.test_delivery_planner_v1 import _delivery_case


@pytest.mark.parametrize("audience", ["读者", "行动建议"])
def test_typed_recommendation_label_survives_history_without_body_keyword(monkeypatch, audience):
    original = fixture.proposal_response

    def response(evidence_id):
        value = json.loads(original(evidence_id))
        for item in value["claims"]:
            if item.get("document", {}).get("slot") == "recommendation":
                item["document"]["audience"] = audience
        return json.dumps(value, ensure_ascii=False)

    monkeypatch.setattr(fixture, "proposal_response", response)
    _, old, _ = fixture.document_result(projector_template=False)
    _, current, _ = fixture.document_result()
    expected = "补充建议" if audience == "行动建议" else f"补充建议 · {audience}"
    old_by_id = {block.block_id: block for block in old.blocks}
    actions = [
        block
        for block in current.blocks
        if block.kind == "key_findings"
        and all(item.statement_kind == "recommendation" for item in block.items)
    ]
    assert actions
    for block in actions:
        assert block.label == expected
        assert all("补充" not in item.text for item in block.items)
        assert block.model_dump(exclude={"label"}) == old_by_id[block.block_id].model_dump(
            exclude={"label"}
        )
    assert current.citations == old.citations
    assert current.content_hash != old.content_hash
    # Canonical validation rejects mutated sealed content; normal JSON roundtrip
    # retains exactly the new label and its original item/citation identities.
    restored = AnswerViewModelV1.model_validate_json(current.model_dump_json())
    assert restored == current
    assert AnswerViewModelV1.create(**restored.model_dump()).content_hash == current.content_hash
    text = attachment_compatibility_text(restored)
    assert f"## {expected}\n" in text
    for block in actions:
        assert all(item.text in text for item in block.items)
    legacy = AnswerViewModelV1.model_validate_json(old.model_dump_json())
    assert legacy == old and attachment_compatibility_text(legacy)
    assert old.model_dump_json() == legacy.model_dump_json()


def test_general_report_projection_does_not_gain_attachment_labels():
    _, snapshot, output, catalog, _, result = _delivery_case("rag", surface="report")
    ordinary = DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)
    enabled = DeterministicAnswerViewProjectorV1(attachment_document_template_enabled=True).project(
        result, output, snapshot, catalog
    )
    assert [block.label for block in enabled.blocks] == [block.label for block in ordinary.blocks]
