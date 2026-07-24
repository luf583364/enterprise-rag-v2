"""Read-only queries over one sealed governed Evidence Bundle.

Analysis strategies use this facade instead of knowing which tool, database,
retriever, parser or provider produced an item.  It performs no I/O and never
changes the bundle.
"""

from __future__ import annotations

from app.domain.agent_run.evidence import (
    EvidenceConflict,
    EvidenceRequirementSpec,
    GovernedEvidenceBundle,
    GovernedEvidenceItem,
    RequirementCoverage,
)
from app.domain.evidence.candidates import (
    BusinessRecordContent,
    MetricObservationContent,
)


class EvidenceBundleReader:
    def __init__(self, bundle: GovernedEvidenceBundle) -> None:
        self._bundle = bundle
        self._requirements = {
            requirement.requirement_id: requirement
            for requirement in bundle.requirements
        }
        self._coverage = {
            coverage.requirement_id: coverage
            for coverage in bundle.requirement_coverage
        }

    @property
    def bundle(self) -> GovernedEvidenceBundle:
        return self._bundle

    def requirements(self) -> tuple[EvidenceRequirementSpec, ...]:
        return self._bundle.requirements

    def requirement(self, requirement_id: str) -> EvidenceRequirementSpec | None:
        return self._requirements.get(requirement_id)

    def items(self) -> tuple[GovernedEvidenceItem, ...]:
        return self._bundle.items

    def items_for_requirement(
        self, requirement_id: str
    ) -> tuple[GovernedEvidenceItem, ...]:
        return tuple(
            item
            for item in self._bundle.items
            if item.candidate.requirement_binding.requirement_id == requirement_id
        )

    def items_for_subject(self, subject_ref: str) -> tuple[GovernedEvidenceItem, ...]:
        return tuple(
            item
            for item in self._bundle.items
            if subject_ref in item.candidate.subject_refs
        )

    def coverage(self, requirement_id: str) -> RequirementCoverage | None:
        return self._coverage.get(requirement_id)

    def conflicts(self, requirement_id: str) -> tuple[EvidenceConflict, ...]:
        return tuple(
            conflict
            for conflict in self._bundle.conflicts
            if conflict.requirement_id == requirement_id
        )

    def subject_refs(self) -> tuple[str, ...]:
        declared = {
            subject_ref
            for requirement in self._bundle.requirements
            for subject_ref in requirement.subject_refs
        }
        observed = {
            subject_ref
            for item in self._bundle.items
            for subject_ref in item.candidate.subject_refs
        }
        return tuple(sorted(declared | observed))

    def dimension_ids(self) -> tuple[str, ...]:
        """Return dimensions actually present in admitted typed Evidence.

        Evidence does not decide which dimensions the user requested.  This
        inventory is only a bounded Shadow fallback while RoutePlan lacks a
        first-class AnalysisDirective.
        """

        dimensions: set[str] = set()
        for item in self._bundle.items:
            content = item.candidate.content
            if isinstance(content, MetricObservationContent):
                dimensions.add(content.metric_id)
            elif isinstance(content, BusinessRecordContent):
                dimensions.update(content.columns)
        return tuple(sorted(dimensions))

    def limitation_codes(self) -> tuple[str, ...]:
        codes = {
            code
            for item in self._bundle.items
            for code in (
                *item.admission_limitation_codes,
                *item.candidate.limitation_codes,
            )
        }
        codes.update(
            code
            for coverage in self._bundle.requirement_coverage
            for code in coverage.reason_codes
            if coverage.status != "covered"
        )
        return tuple(sorted(codes))

