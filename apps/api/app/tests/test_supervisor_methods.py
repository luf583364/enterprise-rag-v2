from dataclasses import FrozenInstanceError
from hashlib import sha256

import pytest

from app.domain.agent_run.supervisor_methods import supervisor_methods_for


def test_only_relevant_reviewed_methods_are_projected():
    methods = supervisor_methods_for(("business.customer_orders", "business.order_shipments"))
    assert [method.method_id for method in methods] == ["sales-shipment-association"]
    assert supervisor_methods_for(("conversation.social_reply",)) == ()
    assert supervisor_methods_for(("/grader-only/answers", "execute", "../method")) == ()
    assert [
        method.method_id for method in supervisor_methods_for(("knowledge.question_answer",))
    ] == [
        "grounded-clause-question",
    ]


def test_methods_are_immutable_and_versions_bind_exact_content():
    methods = supervisor_methods_for(("business.customer_orders", "knowledge.question_answer"))
    for method in methods:
        assert method.required_capabilities
        assert method.reference() == {
            "method_id": method.method_id,
            "version": "1",
            "content_sha256": sha256(method.instructions.encode("utf-8")).hexdigest(),
        }
        with pytest.raises(FrozenInstanceError):
            method.instructions = "changed"
        assert all(
            value not in method.instructions
            for value in ("api_key", "GC-02", "GC-03", "grader-only")
        )
