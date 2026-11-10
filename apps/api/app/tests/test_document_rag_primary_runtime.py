from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.orchestration.analysis_passive_shadow import AnalysisPassiveShadow
from app.application.analysis.analysis_shadow_runner import AnalysisShadowRunner
from app.application.delivery.delivery_shadow_v1 import DeliveryShadowV1
from app.application.orchestration import document_rag_primary_runtime as primary_runtime_module
from app.application.orchestration.document_rag_primary_runtime import (
    DocumentRagPrimaryError,
    DocumentRagPrimaryResult,
    DocumentRagPrimaryRuntime,
)
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.execution_evidence_shadow import (
    ExecutionEvidenceShadow,
    capture_capability_result,
)
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.observability.sink import NullSink
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_fixtures import _env, _packet


def test_document_primary_boundary_has_no_shadow_or_sse_dto_dependency() -> None:
    source = inspect.getsource(primary_runtime_module)

    assert "execution_evidence_shadow" not in source
    assert "domain.observability" not in source
    assert "schemas.events" not in source
    assert set(DocumentRagPrimaryResult.__dataclass_fields__) == {
        "view_model",
        "compatibility_text",
        "citations",
    }


def test_document_primary_returns_one_verified_view_without_comparison_store() -> None:
    runtime, plan, grant, directive = _runtime()
    now = datetime.now(UTC)

    result = runtime.run(
        capture_capability_result(
            "knowledge_search",
            EvidencePack(
                query="采购制度",
                index_version="kb-default-v3",
                items=[
                    EvidenceItem(
                        text="采购申请必须由两名审批人复核。",
                        score=0.94,
                        source_type="chunk",
                        kb_id="kb_default",
                        file_id="procurement-policy",
                        file_name="采购制度.pdf",
                        page=3,
                        index_version="kb-default-v3",
                    )
                ],
                searched_resource_ids=["kb_default"],
                hit_resource_ids=["kb_default"],
            ),
            duration_ms=7,
            completed_at=now,
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("采购制度", "request-1"),
        analysis_directive=directive.directive,
        analysis_directive_decision=directive.decision,
    )

    assert result.view_model.status in {"ready", "partial"}
    assert result.view_model.request_id == "request-1"
    assert "采购申请必须由两名审批人复核" in result.compatibility_text
    assert len(result.citations) == 1
    assert result.citations[0].file_id == "procurement-policy"
    assert result.view_model.citations == result.citations


def test_document_primary_omits_raw_canonical_summary_when_table_is_available() -> None:
    runtime, plan, grant, directive = _runtime()
    now = datetime.now(UTC)
    items = [
        EvidenceItem(
            text=(f"headers: 成交方式 / 数量\nrow: 成交方式=FOB宁波; 数量={quantity}"),
            score=0.94,
            source_type="chunk",
            kb_id="kb_default",
            file_id="sales-orders",
            file_name="7.22采购款.xlsx",
            table_id="sales-orders:Sheet1",
            row_id=None,
            index_version="kb-default-v3",
        )
        for quantity in ("56", "140")
    ]

    result = runtime.run(
        capture_capability_result(
            "knowledge_search",
            EvidencePack(
                query="采购制度",
                index_version="kb-default-v3",
                items=items,
                vector_hits=2,
                searched_resource_ids=["kb_default"],
                hit_resource_ids=["kb_default"],
            ),
            duration_ms=7,
            completed_at=now,
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("采购制度", "request-1"),
        analysis_directive=directive.directive,
        analysis_directive_decision=directive.decision,
    )

    assert "| 成交方式 | 数量 |" in result.compatibility_text
    assert "headers:" not in result.compatibility_text
    assert "row:" not in result.compatibility_text
    assert any(block.kind == "data_table" for block in result.view_model.blocks)
    assert not any(block.kind == "summary" for block in result.view_model.blocks)


def test_document_primary_fails_closed_when_evidence_cannot_be_delivered() -> None:
    runtime, plan, grant, directive = _runtime()
    now = datetime.now(UTC)

    with pytest.raises(DocumentRagPrimaryError) as exc_info:
        runtime.run(
            capture_capability_result(
                "knowledge_search",
                EvidencePack(
                    query="采购制度",
                    index_version="kb-default-v3",
                    items=[],
                    searched_resource_ids=["kb_default"],
                ),
                duration_ms=2,
                completed_at=now,
            ),
            envelope=_env("request-1"),
            route_plan=plan,
            grant=grant,
            context_packet=_packet("采购制度", "request-1"),
            analysis_directive=directive.directive,
            analysis_directive_decision=directive.decision,
        )

    assert exc_info.value.code == "DOCUMENT_RAG_PRIMARY_NOT_DELIVERABLE"


def _runtime():
    now = datetime.now(UTC)
    planned = _planned_proceed()
    grant = planned.grant.model_copy(
        update={
            "knowledge_base_ids": ("kb_default",),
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
    directive = AnalysisDirectiveService().build(plan)
    assert directive.directive is not None
    assert directive.decision is not None
    execution = ExecutionEvidenceShadow(
        comparison_service=None,
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        allowed_capability_ids=("knowledge_search",),
        source_ids_by_capability={"knowledge_search": "kb_default"},
        runtime_data_profile_id="validation_snapshot",
        observability_sink=NullSink(),
    )
    analysis = AnalysisPassiveShadow(
        execution_evidence_shadow=execution,
        runner=AnalysisShadowRunner(
            delivery_shadow=DeliveryShadowV1(observability_sink=NullSink())
        ),
    )
    return DocumentRagPrimaryRuntime(analysis), plan, grant, directive
