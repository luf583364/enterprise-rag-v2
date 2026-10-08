"""Independent catalog failure keeps the original full-route authorization seal."""

from datetime import timedelta

import pytest

from app.domain.agent_run.goal_catalog_analysis import (
    GoalCatalogAnalysisBatchV2,
    analyze_goal_catalog,
)
from app.domain.agent_run.goal_catalog_delivery import (
    GoalCatalogDeliveryProjectionV1,
    GoalCatalogDeliveryProjectionV2,
    project_goal_catalog,
)
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.domain.evidence.goal_catalog import (
    GoalCatalogEvidenceBatchV2,
    govern_goal_catalog,
)
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_multi_goal_runtime_handoff import NOW, _handoff_runtime


async def _case(tmp_path, monkeypatch, *, topic_subjects=False):
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, _ = _handoff_runtime(
        tmp_path,
        catalog_first=True,
        catalog_only=True,
        topic_subjects=topic_subjects,
    )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert all(item.status == "ok" for item in outcome.batch.results)
    assert not retrieval.calls
    snapshots = runtime._executor._goal_tools["knowledge_catalog"]._snapshots
    snapshots._clock = lambda: NOW + timedelta(seconds=3)
    current = snapshots.capture(
        request_id=handoff.grant.request_id,
        trace_id=handoff.grant.trace_id,
        grant=handoff.grant,
        retrieval_target_ids=tuple(sorted(handoff.grant.knowledge_base_ids)),
        include_document_identities=True,
    )
    reviewed = {(item.kb_id, item.document_id): None for item in current.document_identities}
    return handoff, outcome, current, reviewed


def _change_first(batch, status, *, source_versions=None):
    first = batch.results[0]
    changed = GoalToolResultV1.build(
        **{
            **first.model_dump(exclude={"schema_version", "content_hash"}),
            "status": status,
            "typed_payload": None,
            "source_versions": source_versions or {},
            "error_code": "PRIVATE_BACKEND_DETAIL_MUST_NOT_LEAK",
        }
    )
    return GoalExecutionBatchV1.build(
        **{
            **batch.model_dump(
                exclude={"schema_version", "content_hash", "disposition", "results"}
            ),
            "results": (changed, *batch.results[1:]),
        }
    )


def _govern(handoff, outcome, current, reviewed, batch):
    return govern_goal_catalog(
        handoff.route,
        handoff.grant,
        batch,
        outcome.knowledge_scopes,
        current.snapshot,
        current.document_identities,
        reviewed,
        contract_version=2,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("status", ["failed", "timeout", "cancelled", "blocked"])
async def test_catalog_failure_keeps_success_and_exact_full_batch(tmp_path, monkeypatch, status):
    handoff, outcome, current, reviewed = await _case(tmp_path, monkeypatch)
    batch = _change_first(outcome.batch, status)
    evidence = _govern(handoff, outcome, current, reviewed, batch)
    assert type(evidence) is GoalCatalogEvidenceBatchV2
    assert evidence.batch_hash == batch.content_hash
    assert evidence.route_hash == canonical_sha256(handoff.route)
    assert evidence.grant_hash == handoff.grant.grant_hash
    assert tuple(item.goal_id for item in evidence.entries) == tuple(
        item.goal_id for item in handoff.route.goals
    )
    assert evidence.entries[0].outcome == ("blocked" if status == "blocked" else "failed")
    assert not evidence.entries[0].documents
    expected = outcome.batch.results[1].typed_payload.items[0].identity
    assert evidence.entries[1].documents[0].identity == expected
    analysis = analyze_goal_catalog(
        evidence, handoff.route, handoff.grant, analyzed_at=NOW + timedelta(seconds=4)
    )
    assert type(analysis) is GoalCatalogAnalysisBatchV2
    assert analysis.batch_hash == batch.content_hash
    assert not analysis.entries[0].documents
    delivery = project_goal_catalog(
        analysis, handoff.grant, projected_at=NOW + timedelta(seconds=5)
    )
    assert type(delivery) is GoalCatalogDeliveryProjectionV2 and delivery.outcome == "partial"
    assert expected.display_name.replace(".", "\\.") in delivery.text
    assert "PRIVATE_BACKEND_DETAIL" not in delivery.text
    with pytest.raises(ValueError):
        GoalCatalogDeliveryProjectionV1.model_validate(delivery.model_dump(mode="json"))
    with pytest.raises(ValueError, match="SOURCE_MISMATCH"):
        govern_goal_catalog(
            handoff.route,
            handoff.grant,
            batch,
            outcome.knowledge_scopes,
            current.snapshot,
            current.document_identities,
            reviewed,
        )
    sliced = GoalCatalogEvidenceBatchV2.build(
        **{
            **evidence.model_dump(exclude={"content_hash", "entries", "schema_version"}),
            "entries": evidence.entries[1:],
        }
    )
    with pytest.raises(ValueError, match="GOAL_MISMATCH"):
        analyze_goal_catalog(
            sliced, handoff.route, handoff.grant, analyzed_at=NOW + timedelta(seconds=4)
        )


@pytest.mark.anyio
async def test_catalog_denial_and_terminal_source_claims_cannot_be_partial(tmp_path, monkeypatch):
    handoff, outcome, current, reviewed = await _case(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="LINEAGE_MISMATCH"):
        _govern(handoff, outcome, current, reviewed, _change_first(outcome.batch, "denied"))
    with pytest.raises(ValueError, match="TERMINAL_PAYLOAD_FORBIDDEN"):
        _govern(
            handoff,
            outcome,
            current,
            reviewed,
            _change_first(
                outcome.batch,
                "failed",
                source_versions={"kb:kb-a": "untrusted"},
            ),
        )


@pytest.mark.anyio
async def test_catalog_subject_admission_refusal_withholds_successes(tmp_path, monkeypatch):
    handoff, outcome, current, reviewed = await _case(tmp_path, monkeypatch, topic_subjects=True)
    evidence = _govern(handoff, outcome, current, reviewed, _change_first(outcome.batch, "failed"))
    assert evidence.entries[1].outcome == "uncovered"
    analysis = analyze_goal_catalog(
        evidence, handoff.route, handoff.grant, analyzed_at=NOW + timedelta(seconds=4)
    )
    delivery = project_goal_catalog(
        analysis, handoff.grant, projected_at=NOW + timedelta(seconds=5)
    )
    assert delivery.outcome == "refused"
    assert all(item.display_name not in delivery.text for item in current.document_identities)


@pytest.mark.anyio
async def test_all_ready_catalog_v2_keeps_execution_hash(tmp_path, monkeypatch):
    handoff, outcome, current, reviewed = await _case(tmp_path, monkeypatch)
    evidence = _govern(handoff, outcome, current, reviewed, outcome.batch)
    analysis = analyze_goal_catalog(
        evidence, handoff.route, handoff.grant, analyzed_at=NOW + timedelta(seconds=4)
    )
    assert type(analysis) is GoalCatalogAnalysisBatchV2
    assert analysis.batch_hash == outcome.batch.content_hash
    delivery = project_goal_catalog(
        analysis, handoff.grant, projected_at=NOW + timedelta(seconds=5)
    )
    assert type(delivery) is GoalCatalogDeliveryProjectionV2 and delivery.outcome == "ready"


@pytest.mark.anyio
async def test_all_failed_catalog_has_only_terminal_delivery(tmp_path, monkeypatch):
    handoff, outcome, current, reviewed = await _case(tmp_path, monkeypatch)
    batch = _change_first(outcome.batch, "failed")
    last = GoalToolResultV1.build(
        **{
            **batch.results[1].model_dump(exclude={"schema_version", "content_hash"}),
            "status": "timeout",
            "typed_payload": None,
            "source_versions": {},
            "error_code": "PRIVATE_TIMEOUT_DETAIL",
        }
    )
    batch = GoalExecutionBatchV1.build(
        **{
            **batch.model_dump(
                exclude={"schema_version", "content_hash", "disposition", "results"}
            ),
            "results": (batch.results[0], last),
        }
    )
    evidence = _govern(handoff, outcome, current, reviewed, batch)
    analysis = analyze_goal_catalog(
        evidence, handoff.route, handoff.grant, analyzed_at=NOW + timedelta(seconds=4)
    )
    delivery = project_goal_catalog(
        analysis, handoff.grant, projected_at=NOW + timedelta(seconds=5)
    )
    assert delivery.outcome == "failed" and len(delivery.analysis.entries) == 2
    assert all(not item.documents for item in delivery.analysis.entries)
    assert "PRIVATE_" not in delivery.text
    assert all(item.display_name not in delivery.text for item in current.document_identities)


@pytest.mark.anyio
async def test_catalog_rejects_result_before_current_grant_even_when_resealed(
    tmp_path, monkeypatch
):
    handoff, outcome, current, reviewed = await _case(tmp_path, monkeypatch)
    first = GoalToolResultV1.build(
        **{
            **outcome.batch.results[0].model_dump(exclude={"schema_version", "content_hash"}),
            "started_at": NOW - timedelta(seconds=1),
        }
    )
    batch = GoalExecutionBatchV1.build(
        **{
            **outcome.batch.model_dump(
                exclude={"schema_version", "content_hash", "disposition", "results"}
            ),
            "results": (first, *outcome.batch.results[1:]),
        }
    )
    with pytest.raises(ValueError, match="SOURCE_MISMATCH"):
        _govern(handoff, outcome, current, reviewed, batch)
