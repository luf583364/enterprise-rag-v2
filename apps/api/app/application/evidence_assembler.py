"""Contract-only Evidence ingress; no executor, tool or data-provider dependency."""

from __future__ import annotations

from datetime import datetime

from pydantic import ValidationError

from app.domain.agent_run.evidence import (
    EvidenceRequirementSpec,
    GovernedEvidenceBundle,
)
from app.domain.agent_run.execution_result import ArtifactRef, ExecutionResultBatch
from app.domain.evidence.conflicts import detect_evidence_conflicts
from app.domain.evidence.coverage import calculate_requirement_coverage
from app.domain.evidence.decisions import EvidenceAdmissionResult
from app.domain.evidence.deduplication import deduplicate_evidence
from app.domain.evidence.normalizers import EvidenceNormalizerRegistry
from app.domain.evidence.ports import EvidenceIngressContext, EvidenceProcessingResult
from app.domain.query_routing.hashing import canonical_sha256


class EvidenceIngressError(ValueError):
    """Safe Evidence boundary failure suitable for refusal/audit mapping."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class EvidenceAssembler:
    """Normalize a sealed Execution batch into not-yet-admitted candidates.

    The historical ``assemble(plan, PlanExecutionResult, ...)`` entry point was
    deliberately removed: it imported application executor DTOs, branched on
    tool names and parsed arbitrary dictionaries. EE-06 accepts only the
    framework-neutral ExecutionResultBatch v1 contract.
    """

    def __init__(self, normalizers: EvidenceNormalizerRegistry) -> None:
        self._normalizers = normalizers

    def ingest(
        self,
        batch: ExecutionResultBatch,
        context: EvidenceIngressContext,
    ) -> EvidenceProcessingResult:
        validated = self._validate_batch(batch)
        self._assert_context(validated, context)

        candidates = []
        normalized: list[str] = []
        empty: list[str] = []
        non_candidate: list[str] = []
        for envelope in validated.results:
            if envelope.status == "ok":
                candidates.extend(self._normalizers.normalize(envelope, validated))
                normalized.append(envelope.tool_call_id)
            elif envelope.status == "empty":
                empty.append(envelope.tool_call_id)
            else:
                non_candidate.append(envelope.tool_call_id)

        return EvidenceProcessingResult(
            batch_ref=ArtifactRef(
                artifact_id=validated.batch_id,
                revision=validated.revision,
                artifact_hash=validated.batch_hash,
            ),
            request_ref=validated.request_ref,
            plan_ref=validated.plan_ref,
            scope_grant_ref=validated.scope_grant_ref,
            runtime_ref=validated.runtime_ref,
            candidates=tuple(candidates),
            normalized_tool_call_ids=tuple(normalized),
            empty_tool_call_ids=tuple(empty),
            non_candidate_tool_call_ids=tuple(non_candidate),
        )

    def assemble_bundle(
        self,
        admission: EvidenceAdmissionResult,
        requirements: tuple[EvidenceRequirementSpec, ...],
        *,
        built_at: datetime,
        previous_bundle: GovernedEvidenceBundle | None = None,
    ) -> GovernedEvidenceBundle:
        """Build one immutable, cumulative Bundle revision.

        EE-09 carries forward only the parent's already-governed items, appends
        the current admission, and recomputes dedup/conflict/coverage.  It never
        mutates the parent or reaches back into an executor/provider payload.
        """

        validated = self._validate_admission(admission)
        previous = self._validate_previous(previous_bundle)
        bundle_id = self._bundle_id(validated)
        if previous is not None:
            self._assert_previous_compatible(
                previous,
                validated,
                requirements,
                bundle_id,
            )

        source_items = self._merge_revision_items(previous, validated)
        deduplication = deduplicate_evidence(
            source_items,
            preferred_evidence_ids=(
                tuple(item.evidence_id for item in previous.items)
                if previous is not None
                else ()
            ),
        )
        conflict_result = detect_evidence_conflicts(deduplication.retained_items)
        coverage_result = calculate_requirement_coverage(
            requirements,
            deduplication.retained_items,
            conflict_result.conflicts,
        )
        revision = 1 if previous is None else previous.revision + 1
        parent_ref = (
            None
            if previous is None
            else ArtifactRef(
                artifact_id=previous.bundle_id,
                revision=previous.revision,
                artifact_hash=previous.bundle_hash,
            )
        )
        try:
            return GovernedEvidenceBundle(
                bundle_id=bundle_id,
                revision=revision,
                parent_bundle_ref=parent_ref,
                admission_result_hash=validated.result_hash,
                admission_result_hashes=self._append_unique(
                    (
                        previous.admission_result_hashes
                        if previous is not None
                        else ()
                    ),
                    (validated.result_hash,),
                ),
                batch_ref=validated.batch_ref,
                execution_batch_refs=self._append_unique(
                    previous.execution_batch_refs if previous is not None else (),
                    (validated.batch_ref,),
                ),
                request_ref=validated.request_ref,
                plan_ref=validated.plan_ref,
                scope_grant_ref=validated.scope_grant_ref,
                runtime_ref=validated.runtime_ref,
                requirements=requirements,
                items=deduplication.retained_items,
                duplicate_groups=self._merge_duplicate_groups(
                    previous,
                    deduplication.duplicate_groups,
                ),
                conflicts=conflict_result.conflicts,
                requirement_coverage=coverage_result.coverage,
                empty_tool_call_ids=self._append_unique(
                    previous.empty_tool_call_ids if previous is not None else (),
                    validated.empty_tool_call_ids,
                ),
                non_candidate_tool_call_ids=self._append_unique(
                    (
                        previous.non_candidate_tool_call_ids
                        if previous is not None
                        else ()
                    ),
                    validated.non_candidate_tool_call_ids,
                ),
                built_at=built_at,
            )
        except ValidationError as exc:
            raise EvidenceIngressError("MALFORMED_EVIDENCE_BUNDLE_INPUT") from exc

    @staticmethod
    def _validate_batch(batch: ExecutionResultBatch) -> ExecutionResultBatch:
        try:
            return ExecutionResultBatch.model_validate(batch.model_dump())
        except ValidationError as exc:
            raise EvidenceIngressError("MALFORMED_EXECUTION_BATCH") from exc

    @staticmethod
    def _validate_admission(
        admission: EvidenceAdmissionResult,
    ) -> EvidenceAdmissionResult:
        try:
            return EvidenceAdmissionResult.model_validate(admission.model_dump())
        except ValidationError as exc:
            raise EvidenceIngressError("MALFORMED_EVIDENCE_ADMISSION_RESULT") from exc

    @staticmethod
    def _validate_previous(
        previous: GovernedEvidenceBundle | None,
    ) -> GovernedEvidenceBundle | None:
        if previous is None:
            return None
        try:
            return GovernedEvidenceBundle.model_validate(previous.model_dump())
        except ValidationError as exc:
            raise EvidenceIngressError("MALFORMED_PREVIOUS_EVIDENCE_BUNDLE") from exc

    @staticmethod
    def _bundle_id(admission: EvidenceAdmissionResult) -> str:
        fingerprint = canonical_sha256(
            {
                "request_id": admission.request_ref.request_id,
                "agent_run_id": admission.request_ref.agent_run_id,
                "route_plan_id": admission.plan_ref.route_plan_id,
                "execution_plan_id": admission.plan_ref.execution_plan_id,
            }
        )
        return f"evidence-bundle-{fingerprint[:24]}"

    @staticmethod
    def _assert_previous_compatible(
        previous: GovernedEvidenceBundle,
        admission: EvidenceAdmissionResult,
        requirements: tuple[EvidenceRequirementSpec, ...],
        bundle_id: str,
    ) -> None:
        if previous.bundle_id != bundle_id:
            raise EvidenceIngressError("EVIDENCE_BUNDLE_LINEAGE_MISMATCH")
        if (
            previous.request_ref != admission.request_ref
            or previous.plan_ref.route_plan_id != admission.plan_ref.route_plan_id
            or previous.plan_ref.route_plan_revision
            != admission.plan_ref.route_plan_revision
            or previous.plan_ref.route_plan_hash != admission.plan_ref.route_plan_hash
            or previous.plan_ref.execution_plan_id
            != admission.plan_ref.execution_plan_id
            or admission.plan_ref.execution_plan_revision
            not in {
                previous.plan_ref.execution_plan_revision,
                previous.plan_ref.execution_plan_revision + 1,
            }
            or (
                admission.plan_ref.execution_plan_revision
                == previous.plan_ref.execution_plan_revision
                and admission.plan_ref.execution_plan_hash
                != previous.plan_ref.execution_plan_hash
            )
            or previous.scope_grant_ref != admission.scope_grant_ref
            or previous.runtime_ref != admission.runtime_ref
            or previous.requirements != requirements
        ):
            raise EvidenceIngressError("EVIDENCE_BUNDLE_CONTEXT_MISMATCH")

    @staticmethod
    def _merge_revision_items(
        previous: GovernedEvidenceBundle | None,
        admission: EvidenceAdmissionResult,
    ):
        by_id = {
            item.evidence_id: item
            for item in (previous.items if previous is not None else ())
        }
        for item in admission.items:
            existing = by_id.get(item.evidence_id)
            if existing is not None and existing.evidence_hash != item.evidence_hash:
                raise EvidenceIngressError("EVIDENCE_ID_REUSED_WITH_DIFFERENT_CONTENT")
            by_id[item.evidence_id] = item
        return tuple(by_id[item_id] for item_id in sorted(by_id))

    @staticmethod
    def _append_unique(existing: tuple, additions: tuple) -> tuple:
        return tuple(dict.fromkeys((*existing, *additions)))

    @staticmethod
    def _merge_duplicate_groups(previous, current):
        by_id = {
            item.group_id: item
            for item in (previous.duplicate_groups if previous is not None else ())
        }
        for item in current:
            by_id[item.group_id] = item
        return tuple(by_id[item_id] for item_id in sorted(by_id))

    @staticmethod
    def _assert_context(
        batch: ExecutionResultBatch,
        context: EvidenceIngressContext,
    ) -> None:
        checks = (
            (batch.request_ref == context.request_ref, "EVIDENCE_REQUEST_REF_MISMATCH"),
            (batch.plan_ref == context.plan_ref, "EVIDENCE_PLAN_REF_MISMATCH"),
            (
                batch.scope_grant_ref == context.scope_grant_ref,
                "EVIDENCE_SCOPE_GRANT_MISMATCH",
            ),
            (batch.runtime_ref == context.runtime_ref, "EVIDENCE_RUNTIME_REF_MISMATCH"),
            (batch.batch_id == context.expected_batch_id, "EVIDENCE_BATCH_ID_MISMATCH"),
            (
                batch.revision == context.expected_batch_revision,
                "EVIDENCE_BATCH_REVISION_MISMATCH",
            ),
            (
                batch.batch_hash == context.expected_batch_hash,
                "EVIDENCE_BATCH_HASH_MISMATCH",
            ),
        )
        for matches, code in checks:
            if not matches:
                raise EvidenceIngressError(code)
