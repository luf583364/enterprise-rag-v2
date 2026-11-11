"""Delivery projection for independently verified facts from the shared Analysis path."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from contextlib import contextmanager
from contextvars import ContextVar

from app.application.delivery.answer_view_projector_v1 import (
    _document_text,
    _inventory_finding_text,
)
from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.application.execution.execution_progress import current_section_observer
from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.answer_view_model import CitationItemV2, FindingItemV1
from app.domain.agent_run.attachment_document_template import document_content
from app.domain.agent_run.delivery_ports import ServerCitationCatalogV1
from app.domain.agent_run.verified_section import (
    VerifiedAnalysisSectionV1,
    VerifiedSectionConsumer,
    VerifiedSectionViewV1,
)
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.query_routing.hashing import canonical_sha256

SectionCatalogGuard = Callable[[VerifiedSectionViewV1, ServerCitationCatalogV1], object]
_section_access: ContextVar[SectionCatalogGuard | None] = ContextVar(
    "verified_section_access", default=None
)


@contextmanager
def verified_section_access(guard: SectionCatalogGuard | None):
    """Bind the primary facade's current-access port to its own async/thread context."""
    token = _section_access.set(guard)
    try:
        yield
    finally:
        _section_access.reset(token)


@dataclass(frozen=True)
class PendingVerifiedSection:
    analysis_input: AnalysisInputV1
    section: VerifiedAnalysisSectionV1
    catalog: ServerCitationCatalogV1
    guard: SectionCatalogGuard | None

    @property
    def request_id(self) -> str:
        return self.analysis_input.request_ref.request_id

    @property
    def trace_id(self) -> str:
        return self.analysis_input.request_ref.trace_id

    def deliver(self) -> VerifiedSectionViewV1:
        source, section = self.analysis_input, self.section
        if (
            section.analysis_input_ref.artifact_id != source.analysis_input_id
            or section.analysis_input_ref.artifact_hash != source.analysis_input_hash
            or section.analysis_input_ref.revision != 1
            or datetime.now(UTC) >= source.scope_grant_ref.expires_at
        ):
            raise PermissionError("verified section input or scope changed")
        evidence = {item.evidence_id: item for item in source.evidence.items}
        claim = section.claim
        for ref in claim.evidence_refs:
            item = evidence.get(ref.evidence_id)
            if (
                item is None
                or ref.evidence_hash != item.evidence_hash
                or ref.requirement_id != item.candidate.requirement_binding.requirement_id
            ):
                raise ValueError("verified section evidence binding mismatch")
        by_evidence = {item.evidence_id: item for item in self.catalog.public_catalog.items}
        citations = tuple(
            CitationItemV2.model_validate(by_evidence[ref.evidence_id].model_dump())
            for ref in claim.evidence_refs
        )
        identity = canonical_sha256(section)
        view = VerifiedSectionViewV1(
            section_id=f"verified-section-{identity[:24]}",
            analysis_input_ref=section.analysis_input_ref,
            finding=FindingItemV1(
                finding_id=f"section-finding-{identity[:24]}",
                claim_id=claim.claim_id,
                statement_kind=claim.statement_kind,
                text=(
                    _inventory_finding_text(claim, by_evidence, self.catalog)
                    if claim.dimension_id
                    else _document_text(claim.text)
                    if document_content(claim.text)
                    else claim.text
                ),
                evidence_ids=tuple(item.evidence_id for item in claim.evidence_refs),
                citation_ids=tuple(item.citation_id for item in citations),
            ),
            citations=citations,
        )
        if self.guard is not None:
            self.guard(view, self.catalog)
        return view


def verified_section_consumer(
    analysis_input: AnalysisInputV1,
    *,
    catalog_guard: SectionCatalogGuard | None = None,
) -> VerifiedSectionConsumer | None:
    observer = current_section_observer(analysis_input.request_ref.request_id)
    if observer is None:
        return None
    catalog_guard = catalog_guard or _section_access.get()
    # Knowledge content must retain the primary path's current-access/lineage guard.
    if catalog_guard is None and any(
        isinstance(item.candidate.content, DocumentSupportContent)
        for item in analysis_input.evidence.items
    ):
        return None
    catalog = EvidenceCitationCatalogBuilderV1().build_server_catalog(analysis_input.evidence)

    def consume(section: VerifiedAnalysisSectionV1) -> None:
        claim = section.claim
        if claim.statement_kind != "fact":
            return
        content = document_content(claim.text)
        # Exact attachment coverage claims are verifier premises, not user-facing sections.
        if (
            analysis_input.directive.analysis_kind == "document_analysis"
            and claim.verification_reason_code != "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
        ):
            return
        if (content is not None and content.slot != "finding") or (
            content is None and claim.text.startswith("{")
        ):
            return
        observer.add_section(
            PendingVerifiedSection(analysis_input, section, catalog, catalog_guard)
        )

    return consume
