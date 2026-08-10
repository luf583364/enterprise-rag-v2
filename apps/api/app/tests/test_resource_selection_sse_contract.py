import json

from app.schemas.events import (
    RetrievalEvent,
    ResourceSelectionTrace,
    SelectedResourceMeta,
    sse,
)


def test_retrieval_event_serializes_payload_free_resource_selection_trace() -> None:
    event = RetrievalEvent(
        planner="table_fact_first_vector_fallback",
        vector_hits=2,
        resource_selection=ResourceSelectionTrace(
            selection_mode="auto",
            strategy="deterministic_ranked",
            outcome="selected",
            selector_version="authorized-resource-selector.v1",
            catalog_hash="a" * 64,
            hard_scope_applied=False,
            candidate_count=4,
            selected_count=1,
            max_selected=3,
            selected_resources=[
                SelectedResourceMeta(
                    resource_id="kb-procurement",
                    name="采购制度",
                )
            ],
            searched_resource_ids=["kb-procurement"],
            hit_resource_ids=["kb-procurement"],
            reason_codes=["RESOURCE_SELECTION_DETERMINISTIC"],
            duration_ms=2,
        ),
    )

    block = sse(event)
    payload = json.loads(block.split("data: ", 1)[1])

    assert payload["resource_selection"]["selection_mode"] == "auto"
    assert payload["resource_selection"]["selected_resources"] == [
        {"resource_id": "kb-procurement", "name": "采购制度"}
    ]
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "document_text" not in serialized
    assert "collection_name" not in serialized
    assert "policy" not in serialized
