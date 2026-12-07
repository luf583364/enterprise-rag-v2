"""Catalog selection reaches verified delivery without weakening old contracts."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV3
from app.domain.agent_run.goal_delivery import GoalDeliveryRequestV2
from app.domain.evidence.goal_evidence_view import GoalDocumentEvidenceViewV3
from app.schemas.events import CitationsEvent, DoneEvent
from app.tests.test_goal_execution_contract_recovery_binding import _chain, NOW
from app.tests.test_goal_feedback_knowledge_runtime import _chat, _Completion
from app.tests.test_route_plan_cutover import (
    _answer_text,
    _enable_shared_context,
    _FixedRoutePlanService,
)


def _run(tmp_path, monkeypatch, *, known=True, enabled=True, damage=None, upstream_damage=None):
    import app.application.conversation.chat_service as chat

    _enable_shared_context(monkeypatch)
    settings = chat.get_settings()
    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(
                update={"goal_execution_feedback_v1": True, "goal_result_binding_v1": enabled}
            )
        ),
    )

    class Clock(chat.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat, "datetime", Clock)
    monkeypatch.setattr(
        _FixedRoutePlanService,
        "terminate_multi_goal_handoff",
        lambda self, handoff: None,
        raising=False,
    )
    handoff, runtime, retrieval = _chain(
        tmp_path,
        monkeypatch,
        enabled=enabled,
        damage=upstream_damage,
        independent=upstream_damage is not None,
    )
    runtime._business_date_reader = SimpleNamespace(
        active_date_for=lambda _lineage: NOW.date() if known else None
    )
    catalog = runtime._executor._goal_tools["knowledge_catalog"]
    captures = 0

    def snapshot_clock():
        nonlocal captures
        captures += 1
        return NOW + timedelta(seconds=3, microseconds=captures)

    execute = runtime.execute_goal_handoff

    async def execute_then_advance_clock(*args, **kwargs):
        result = await execute(*args, **kwargs)
        catalog._snapshots._clock = snapshot_clock
        return result

    monkeypatch.setattr(runtime, "execute_goal_handoff", execute_then_advance_clock)
    topics = SimpleNamespace(active_topic_review_for_identity=lambda _identity, _ref: None)
    catalog._topic_review_reader = topics
    captured = []
    build = chat.build_goal_delivery_request_v5

    def capture(*args, **kwargs):
        result = build(*args, **kwargs)
        captured.append(result)
        return result

    monkeypatch.setattr(chat, "build_goal_delivery_request_v5", capture)
    if damage:
        govern = chat.govern_goal_catalog
        reads = 0

        def damaged(*args, **kwargs):
            nonlocal reads
            reads += 1
            if damage == "revoked_after_analysis":
                if reads > 1:
                    raise ValueError("GOAL_CATALOG_CURRENT_ACCESS_DENIED")
                return govern(*args, **kwargs)
            proof = govern(*args, **kwargs)
            if damage == "changed_after_analysis" and reads == 1:
                return proof
            values = {
                name: getattr(proof, name)
                for name in type(proof).model_fields
                if name not in {"schema_version", "content_hash"}
            }
            if damage in {"request_id", "actor_id", "batch_hash", "grant_hash"}:
                values[damage] = "b" * 64 if damage.endswith("hash") else "wrong-request"
            else:
                entry = proof.entries[0]
                if damage == "empty":
                    entry = entry.model_copy(update={"outcome": "empty", "documents": ()})
                else:
                    document = entry.documents[0]
                    field = "revision_id" if damage == "changed_after_analysis" else damage
                    identity = document.identity.model_copy(update={field: "b" * 64})
                    entry = entry.model_copy(
                        update={"documents": (document.model_copy(update={"identity": identity}),)}
                    )
                values["entries"] = (entry, *proof.entries[1:])
            return type(proof).build(**values)

        monkeypatch.setattr(chat, "govern_goal_catalog", damaged)
    completion = _Completion("governed excerpt")
    events = _chat(
        handoff,
        runtime,
        completion,
        goal_catalog_snapshot_service=catalog._snapshots,
        goal_catalog_topic_reader=topics,
        goal_document_catalog_enabled=True,
    )
    assert len([event for event in events if isinstance(event, DoneEvent)]) == 1
    assert not runtime._goal_replay
    return events, retrieval, completion, captured


@pytest.mark.parametrize("known", [False, True])
def test_catalog_to_verified_answer_keeps_original_citation(tmp_path, monkeypatch, known):
    events, retrieval, completion, captured = _run(tmp_path, monkeypatch, known=known)
    assert len(retrieval.calls) == 1
    assert retrieval.calls[0][1]["metadata_filter"] == {"file_id": "doc-a"}
    assert ("governed excerpt" in _answer_text(events)) is known
    citations = [
        item for event in events if isinstance(event, CitationsEvent) for item in event.items
    ]
    if known:
        assert "差旅制度" in _answer_text(events)
        assert len(citations) == 1 and citations[0].file_id == "doc-a"
        assert "knowledge_answer" in completion.operations and len(completion.operations) >= 2
        request = captured[0]
        assert request.analysis_request.route_plan.goals[1].depends_on_goal_ids
        for old, new in (
            (GoalAnalysisRequestV3, request.analysis_request),
            (GoalDocumentEvidenceViewV3, request.analysis_request.evidence_view),
            (GoalDeliveryRequestV2, request),
        ):
            with pytest.raises(ValueError):
                old.model_validate(new.model_dump(mode="json"))
    else:
        assert not citations and not completion.operations and not captured


@pytest.mark.parametrize(
    "damage",
    [
        "request_id",
        "actor_id",
        "batch_hash",
        "grant_hash",
        "document_id",
        "revision_id",
        "content_hash",
        "empty",
    ],
)
def test_catalog_proof_mismatch_never_reaches_analysis(tmp_path, monkeypatch, damage):
    events, _, completion, captured = _run(tmp_path, monkeypatch, damage=damage)
    assert not completion.operations and not captured
    assert "governed excerpt" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))


def test_binding_disabled_keeps_original_independent_catalog_path(tmp_path, monkeypatch):
    events, retrieval, completion, captured = _run(tmp_path, monkeypatch, enabled=False)
    assert not retrieval.calls and not completion.operations and not captured
    assert "governed excerpt" not in _answer_text(events)
    assert "差旅制度" in _answer_text(events)


@pytest.mark.parametrize("damage", ["revoked_after_analysis", "changed_after_analysis"])
def test_catalog_change_before_delivery_withholds_verified_claims(tmp_path, monkeypatch, damage):
    events, _, completion, captured = _run(tmp_path, monkeypatch, damage=damage)
    assert completion.operations and captured
    assert "governed excerpt" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))


def test_failed_catalog_blocks_consumer_and_preserves_independent_answer(tmp_path, monkeypatch):
    events, retrieval, completion, captured = _run(tmp_path, monkeypatch, upstream_damage="failed")
    assert len(retrieval.calls) == 1
    assert "governed excerpt" in _answer_text(events)
    assert completion.operations and not captured


def test_empty_status_without_catalog_provenance_withholds_all_answers(tmp_path, monkeypatch):
    # A valid empty catalog still carries its typed payload and source versions.
    events, retrieval, _, captured = _run(tmp_path, monkeypatch, upstream_damage="empty")
    assert len(retrieval.calls) == 1 and not captured
    assert "governed excerpt" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
