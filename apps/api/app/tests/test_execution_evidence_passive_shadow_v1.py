from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.application.evidence_assembler import EvidenceAssembler
from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonService,
)
from app.application.execution_evidence_shadow import (
    ExecutionEvidenceShadow,
    capture_capability_result,
)
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.db.models import DbResultDTO
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_execution_evidence_comparison_store import (
    SqliteExecutionEvidenceComparisonStore,
)
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_shadow import _env, _packet
from app.tests.test_route_plan_shadow import NOW


def test_passive_shadow_records_safe_comparison_and_real_evidence_graph(tmp_path) -> None:
    planned = _planned_proceed()
    now = datetime.now(UTC)
    grant = planned.grant.model_copy(
        update={
            "knowledge_base_ids": ("kb-1",),
            "issued_at": now - timedelta(seconds=1),
            "expires_at": now + timedelta(minutes=5),
        }
    )
    plan = planned.plan.model_copy(
        update={
            "scope": planned.plan.scope.model_copy(
                update={"authorized_scope_grant_ref": grant.to_ref()}
            )
        }
    )
    db_path = tmp_path / "shadow.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    store = SqliteExecutionEvidenceComparisonStore(make_session_factory(engine))
    shadow = ExecutionEvidenceShadow(
        comparison_service=ExecutionEvidenceComparisonService(store),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        allowed_capability_ids=("knowledge_search",),
        source_ids_by_capability={"knowledge_search": "kb_default"},
        runtime_data_profile_id="validation_snapshot",
    )
    source_result = EvidencePack(
        query="governed query",
        index_version="kb-1-v1",
        items=[
            EvidenceItem(
                text="customer payload must not be stored in comparison",
                score=0.9,
                source_type="chunk",
                kb_id="kb-1",
                file_id="file-1",
                source_span="page:1",
            )
        ],
    )

    record = shadow.observe(
        capture_capability_result(
            "knowledge_search",
            source_result,
            duration_ms=12,
            completed_at=now,
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("governed query", "request-1"),
    )

    assert record is not None
    assert record.capability_ids == ("knowledge_search",)
    assert record.legacy.data_access_count == record.v1.data_access_count == 1
    assert record.legacy.memory_read_count == record.v1.memory_read_count == 0
    assert record.v1.governance.applied is True
    assert record.v1.governance.accepted_count == 1
    assert record.v1.governance.rejected_count == 0
    assert record.v1.governance.data_control_block_count == 0
    graph = store.get_graph(record.comparison_id)
    assert graph is not None
    assert {node.kind for node in graph.nodes} >= {
        "capability_execution",
        "normalization",
        "evidence_validation",
        "coverage",
        "sufficiency",
    }
    raw = db_path.read_bytes().lower()
    assert b"customer payload must not be stored" not in raw
    assert b"select * from" not in raw


def test_shadow_keeps_unversioned_document_evidence_fail_closed(tmp_path) -> None:
    planned = _planned_proceed()
    now = datetime.now(UTC)
    grant = planned.grant.model_copy(
        update={
            "knowledge_base_ids": ("kb-1",),
            "issued_at": now - timedelta(seconds=1),
            "expires_at": now + timedelta(minutes=5),
        }
    )
    plan = planned.plan.model_copy(
        update={
            "scope": planned.plan.scope.model_copy(
                update={"authorized_scope_grant_ref": grant.to_ref()}
            )
        }
    )
    shadow = _shadow_without_writes(tmp_path)

    record = shadow.observe(
        capture_capability_result(
            "knowledge_search",
            EvidencePack(
                query="governed query",
                items=[
                    EvidenceItem(
                        text="unversioned document evidence",
                        score=0.9,
                        source_type="chunk",
                        kb_id="kb-1",
                        file_id="file-1",
                        source_span="page:1",
                    )
                ],
            ),
            duration_ms=1,
            completed_at=now,
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("governed query", "request-1"),
    )

    assert record is not None
    assert record.v1.governance.accepted_count == 0
    assert record.v1.governance.rejected_count == 1
    assert record.v1.governance.data_control_block_count == 1


def test_governed_run_keeps_multi_resource_index_provenance_without_retrieval(
    tmp_path,
) -> None:
    planned = _planned_proceed()
    now = datetime.now(UTC)
    grant = planned.grant.model_copy(
        update={
            "knowledge_base_ids": ("kb-1", "kb-2"),
            "issued_at": now - timedelta(seconds=1),
            "expires_at": now + timedelta(minutes=5),
        }
    )
    plan = planned.plan.model_copy(
        update={
            "scope": planned.plan.scope.model_copy(
                update={"authorized_scope_grant_ref": grant.to_ref()}
            )
        }
    )
    shadow = _shadow_without_writes(tmp_path)
    source_result = EvidencePack(
        query="governed query",
        items=[
            EvidenceItem(
                text="采购制度要求双人复核。",
                score=0.92,
                source_type="chunk",
                kb_id="kb-1",
                file_id="file-1",
                index_version="kb-1-index-v3",
            ),
            EvidenceItem(
                text="付款制度要求完成预算校验。",
                score=0.88,
                source_type="chunk",
                kb_id="kb-2",
                file_id="file-2",
                index_version="kb-2-index-v7",
            ),
        ],
        searched_resource_ids=["kb-1", "kb-2"],
        hit_resource_ids=["kb-1", "kb-2"],
        context_selection_mode="multi_resource",
    )

    result = shadow.run(
        capture_capability_result(
            "knowledge_search",
            source_result,
            duration_ms=8,
            completed_at=now,
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("governed query", "request-1"),
    )

    assert result is not None
    assert len(result.evidence.items) == 2
    assert {
        provenance.index_version
        for item in result.evidence.items
        for provenance in item.candidate.provenance
    } == {"kb-1-index-v3", "kb-2-index-v7"}
    assert result.comparison_record is not None
    assert result.comparison_record.v1.data_access_count == 2


def test_shadow_rejects_scope_grant_not_bound_to_route_plan(tmp_path) -> None:
    planned = _planned_proceed()
    changed_grant = planned.grant.model_copy(update={"knowledge_base_ids": ("kb-1",)})
    shadow = _shadow_without_writes(tmp_path)

    result = shadow.observe_best_effort(
        capture_capability_result(
            "knowledge_search",
            EvidencePack(query="q", items=[]),
            duration_ms=1,
            completed_at=NOW,
        ),
        envelope=_env("request-1"),
        route_plan=planned.plan,
        grant=changed_grant,
        context_packet=_packet("governed query", "request-1"),
    )

    assert result is None


def test_business_result_from_unapproved_db_slot_is_skipped_before_projection(
    tmp_path,
) -> None:
    planned = _planned_proceed()
    grant = planned.grant.model_copy(
        update={
            "workspace": "business",
            "authorized_capability_ids": ("business_lookup",),
            "authorized_source_ids": ("sales_smoke",),
        }
    )
    plan = planned.plan.model_copy(
        update={
            "scope": planned.plan.scope.model_copy(
                update={"authorized_scope_grant_ref": grant.to_ref()}
            )
        }
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'db-slot.db').as_posix()}")
    init_db(engine)
    shadow = ExecutionEvidenceShadow(
        comparison_service=ExecutionEvidenceComparisonService(
            SqliteExecutionEvidenceComparisonStore(make_session_factory(engine))
        ),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        allowed_capability_ids=("business_lookup",),
        source_ids_by_capability={"business_lookup": "sales_smoke"},
        runtime_data_profile_id="validation_snapshot",
        safe_db_slots=(),
    )

    record = shadow.observe_best_effort(
        capture_capability_result(
            "business_lookup",
            DbResultDTO(
                columns=["order_id"],
                rows=[["sensitive-value"]],
                query_meta={"db_slot": "sales_db"},
            ),
            duration_ms=4,
            completed_at=NOW,
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("governed query", "request-1"),
    )

    assert record is None


def _shadow_without_writes(tmp_path) -> ExecutionEvidenceShadow:
    engine = make_engine(f"sqlite:///{(tmp_path / 'scope.db').as_posix()}")
    init_db(engine)
    store = SqliteExecutionEvidenceComparisonStore(make_session_factory(engine))
    return ExecutionEvidenceShadow(
        comparison_service=ExecutionEvidenceComparisonService(store),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        allowed_capability_ids=("knowledge_search",),
        source_ids_by_capability={"knowledge_search": "kb_default"},
        runtime_data_profile_id="smoke",
    )
