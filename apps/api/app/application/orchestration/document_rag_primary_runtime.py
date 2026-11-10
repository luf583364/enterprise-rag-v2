"""Strict first-batch document RAG Primary coordinator.

The coordinator never retrieves, reads memory or calls a model. It consumes
the one already-authorized retrieval result and requires the existing typed
Execution -> Evidence -> Analysis -> Delivery contracts to close.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.application.execution.capability_result_capture import CapturedCapabilityResult
from app.application.analysis.document_rag_analysis import DocumentRagAnalysisUnavailable
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.domain.agent_run.answer_view_model import AnswerViewModelV1, CitationItemV2
from app.domain.agent_run.models import ContextPacket
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class DocumentRagPrimaryError(RuntimeError):
    def __init__(
        self,
        code: str,
        *,
        reason_codes: tuple[str, ...] = (),
    ) -> None:
        self.code = code
        self.reason_codes = tuple(dict.fromkeys((code, *reason_codes)))
        super().__init__(code)


@dataclass(frozen=True)
class DocumentRagPrimaryResult:
    view_model: AnswerViewModelV1
    compatibility_text: str
    citations: tuple[CitationItemV2, ...]


class _AnalysisPrimaryResult(Protocol):
    view_model: AnswerViewModelV1


class DocumentRagAnalysisPort(Protocol):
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
    ) -> _AnalysisPrimaryResult: ...


class DocumentRagPrimaryRuntime:
    """Make the governed Delivery projection authoritative for document RAG."""

    def __init__(self, analysis: DocumentRagAnalysisPort) -> None:
        self._analysis = analysis

    def run(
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
    ) -> DocumentRagPrimaryResult:
        if observation.capability_id != "knowledge_search":
            raise DocumentRagPrimaryError("DOCUMENT_RAG_PRIMARY_CAPABILITY_DENIED")
        try:
            governed = self._analysis.run_primary(
                observation,
                envelope=envelope,
                route_plan=route_plan,
                grant=grant,
                context_packet=context_packet,
                analysis_directive=analysis_directive,
                analysis_directive_decision=analysis_directive_decision,
                knowledge_base_source_bindings=knowledge_base_source_bindings,
                auth_session_id=auth_session_id,
                identity_version=identity_version,
            )
        except DocumentRagAnalysisUnavailable as exc:
            raise DocumentRagPrimaryError(
                "DOCUMENT_RAG_PRIMARY_NOT_DELIVERABLE",
                reason_codes=exc.reason_codes,
            ) from exc

        view = governed.view_model
        if view.status not in {"ready", "partial"}:
            raise DocumentRagPrimaryError(
                "DOCUMENT_RAG_PRIMARY_NOT_DELIVERABLE",
                reason_codes=view.reason_codes,
            )
        text = document_compatibility_text(view)
        if not text:
            raise DocumentRagPrimaryError(
                "DOCUMENT_RAG_PRIMARY_EMPTY_DELIVERY",
                reason_codes=view.reason_codes,
            )
        return DocumentRagPrimaryResult(
            view_model=view,
            compatibility_text=text,
            citations=_compatibility_citations(view),
        )


def document_compatibility_text(view: AnswerViewModelV1) -> str:
    """Deterministic non-stream/old-client projection of the same Answer View."""

    sections: list[str] = []
    for block in view.blocks:
        if block.kind == "summary":
            body = block.body.strip()
            if block.headline:
                body = f"{block.headline.strip()}\n\n{body}"
            sections.append(body)
        elif block.kind == "key_findings":
            sections.append("\n".join(f"- {item.text.strip()}" for item in block.items))
        elif block.kind == "metric_grid":
            sections.append(
                "\n".join(
                    f"- {item.label}：{item.formatted_value}"
                    + (f" {item.unit}" if item.unit else "")
                    for item in block.items
                )
            )
        elif block.kind == "data_table":
            sections.append(_markdown_table(block))
        elif block.kind == "chart":
            sections.append(block.accessible_summary)
        elif block.kind == "limitations":
            sections.append("证据限制：\n" + "\n".join(f"- {item.message}" for item in block.items))
        elif block.kind == "refusal":
            sections.append(f"{block.title}\n\n{block.message}")
    return "\n\n".join(section for section in sections if section.strip()).strip()


def _markdown_table(block) -> str:
    labels = [column.label for column in block.columns]
    if not labels:
        return ""
    header = "| " + " | ".join(labels) + " |"
    separator = "| " + " | ".join("---" for _ in labels) + " |"
    rows = []
    for row in block.rows:
        by_column = {cell.column_id: cell for cell in row.cells}
        rows.append(
            "| "
            + " | ".join(
                str(
                    by_column[column.column_id].formatted_value
                    or by_column[column.column_id].value
                    or ""
                ).replace("|", "\\|")
                for column in block.columns
            )
            + " |"
        )
    return "\n".join((header, separator, *rows))


def _compatibility_citations(
    view: AnswerViewModelV1,
) -> tuple[CitationItemV2, ...]:
    values: list[CitationItemV2] = []
    for item in view.citations:
        if item.source_type not in {"table_fact", "chunk"}:
            raise DocumentRagPrimaryError("DOCUMENT_RAG_PRIMARY_CITATION_TYPE_INVALID")
        values.append(item)
    return tuple(values)
