"""Primary coordinator for one authorized Execution → Evidence → Analysis run."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from datetime import UTC, datetime

from app.application.analysis.analysis_shadow_runner import AnalysisShadowRunner
from app.application.analysis.document_rag_analysis import DocumentRagAnalysisUnavailable
from app.application.orchestration.execution_evidence_shadow import (
    CapturedCapabilityResult,
    ExecutionEvidenceShadow,
    ExecutionEvidenceShadowRunResult,
)
from app.application.access.knowledge_base_access_guard import (
    KnowledgeBaseAccessGuard,
    KnowledgeBaseAccessTarget,
    KnowledgeBaseSourceBinding,
)
from app.domain.agent_run.delivery_ports import ServerCitationCatalogV1
from app.domain.agent_run.delivery_ports import ServerCitationCatalogStore
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.observability.analysis_shadow import AnalysisShadowComparisonRecord


AnalysisPrimaryUnavailable = DocumentRagAnalysisUnavailable


@dataclass(frozen=True)
class AnalysisPrimaryRunResult:
    execution_evidence: ExecutionEvidenceShadowRunResult
    analysis_record: AnalysisShadowComparisonRecord
    view_model: AnswerViewModelV1


class AnalysisPassiveShadow:
    """Run Analysis over one authorized result.

    ``run_primary`` treats only the governed Delivery view as authoritative.
    """

    def __init__(
        self,
        *,
        execution_evidence_shadow: ExecutionEvidenceShadow,
        runner: AnalysisShadowRunner,
        knowledge_base_access_guard: KnowledgeBaseAccessGuard | None = None,
        require_knowledge_base_access_guard: bool = False,
        server_citation_catalog_store: ServerCitationCatalogStore | None = None,
    ) -> None:
        self._execution_evidence = execution_evidence_shadow
        self._runner = runner
        self._knowledge_base_access_guard = knowledge_base_access_guard
        self._require_knowledge_base_access_guard = bool(require_knowledge_base_access_guard)
        self._server_citation_catalog_store = server_citation_catalog_store
        if self._require_knowledge_base_access_guard and self._knowledge_base_access_guard is None:
            raise ValueError("Document Primary requires the real-time access guard")
        if (
            self._require_knowledge_base_access_guard
            and self._server_citation_catalog_store is None
        ):
            raise ValueError("Document Primary requires the private Citation catalog store")

    def run_primary(
        self,
        observation: CapturedCapabilityResult,
        *,
        envelope: QueryEnvelope | None,
        route_plan: RoutePlan | None,
        grant: AuthorizedScopeGrant | None,
        context_packet: ContextPacket | None,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
        knowledge_base_source_bindings: tuple[KnowledgeBaseSourceBinding, ...] = (),
        auth_session_id: str | None = None,
        identity_version: str | None = None,
    ) -> AnalysisPrimaryRunResult:
        """Run the same pure contracts as authority and fail on any open edge."""

        if route_plan is None or grant is None:
            raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_ROUTE_CONTEXT_MISSING",))
        result = self._execution_evidence.run(
            observation,
            envelope=envelope,
            route_plan=route_plan,
            grant=grant,
            context_packet=context_packet,
            orchestration_runtime="document-rag-primary.v1",
            knowledge_base_source_bindings=knowledge_base_source_bindings,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
        )
        if result is None:
            raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_EVIDENCE_UNAVAILABLE",))
        views: list[AnswerViewModelV1] = []
        guarded_context_supplied = bool(
            knowledge_base_source_bindings or auth_session_id or identity_version
        )

        def consume_server_catalog(
            view: AnswerViewModelV1,
            catalog: ServerCitationCatalogV1,
            *,
            record_final: bool = True,
        ) -> AnswerViewModelV1:
            if grant is None:
                raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_SCOPE_MISSING",))
            guard = self._knowledge_base_access_guard
            if guard is None or not auth_session_id or not identity_version:
                raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_SECURITY_CONTEXT_MISSING",))
            binding_by_kb = {item.kb_id: item for item in knowledge_base_source_bindings}
            targets: dict[tuple[str, str, str], KnowledgeBaseAccessTarget] = {}
            for citation in view.citations:
                entry = catalog.entry_for_evidence(citation.evidence_id)
                lineage = entry.knowledge_base_lineage
                if lineage is None:
                    raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_CITATION_LINEAGE_MISSING",))
                binding = binding_by_kb.get(lineage.kb_id)
                if binding is None:
                    raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_SOURCE_BINDING_MISSING",))
                target = KnowledgeBaseAccessTarget(
                    kb_id=lineage.kb_id,
                    document_id=lineage.document_id,
                    source_id=binding.source_id,
                    row_policy_refs=grant.row_policy_refs,
                    field_policy_refs=grant.field_policy_refs,
                )
                targets[(target.kb_id, target.document_id or "", target.source_id)] = target
            if not targets:
                raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_CITATION_SET_EMPTY",))
            guard.require_access(
                stage="delivery",
                grant=grant,
                actor_id=grant.actor_id,
                auth_session_id=auth_session_id,
                identity_version=identity_version,
                targets=tuple(targets[key] for key in sorted(targets)),
                source_bindings=knowledge_base_source_bindings,
                checked_at=datetime.now(UTC),
            )
            store = self._server_citation_catalog_store
            if store is None:
                raise AnalysisPrimaryUnavailable(
                    ("ANALYSIS_PRIMARY_CITATION_CATALOG_STORE_MISSING",)
                )
            try:
                store.put(catalog)
            except Exception:
                raise AnalysisPrimaryUnavailable(
                    ("ANALYSIS_PRIMARY_CITATION_CATALOG_PERSIST_FAILED",)
                ) from None
            if record_final:
                views.append(view)
            return view

        analysis_record = self._runner.run(
            route_plan=route_plan,
            evidence=result.evidence,
            sufficiency=result.sufficiency,
            legacy=result.legacy_projection,
            analysis_directive=analysis_directive,
            analysis_directive_decision=analysis_directive_decision,
            execution_evidence_comparison_id=(
                result.comparison_record.comparison_id
                if result.comparison_record is not None
                else None
            ),
            observed_at=result.sufficiency.assessed_at,
            locale=(envelope.query_input.locale if envelope is not None else "zh-CN"),
            timezone=(envelope.query_input.timezone if envelope is not None else "Asia/Shanghai"),
            delivery_view_consumer=(
                None
                if self._require_knowledge_base_access_guard or guarded_context_supplied
                else views.append
            ),
            server_catalog_consumer=(
                consume_server_catalog
                if self._require_knowledge_base_access_guard or guarded_context_supplied
                else None
            ),
            section_catalog_guard=(
                partial(consume_server_catalog, record_final=False)
                if self._require_knowledge_base_access_guard or guarded_context_supplied
                else None
            ),
        )
        if len(views) != 1:
            raise AnalysisPrimaryUnavailable(
                (
                    "ANALYSIS_PRIMARY_DELIVERY_NOT_CLOSED",
                    *analysis_record.shadow.reason_codes,
                )
            )
        return AnalysisPrimaryRunResult(
            execution_evidence=result,
            analysis_record=analysis_record,
            view_model=views[0],
        )
