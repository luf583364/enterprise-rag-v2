"""Build the Goal-only Execution-to-Evidence proof from trusted request bindings."""

from collections.abc import Mapping
from datetime import UTC, date, datetime, time
from typing import Protocol

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.access.authorized_scope_service import GoalDocumentAuthorizationDecisionV2
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.domain.agent_run.execution_result import (
    Freshness,
    PolicyProof,
    RequirementBinding,
    RuntimeRef,
    SourceProvenance,
    TemporalScope,
)
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1
from app.domain.agent_run.goal_selection import (
    SelectionCoverageContextV1,
    GoalExecutionSelectionBatchV1,
)
from app.domain.evidence.goal_selection_coverage import require_selection_coverage
from app.domain.agent_run.goal_continuation import (
    GoalContinuationCheckpointV2,
    GoalExecutionBatchV2,
)
from app.domain.evidence.goal_admission_context import (
    GoalAdmissionSubjectBindingV2,
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    GoalDocumentAdmissionContextV4,
    GoalDocumentAdmissionContextV5,
    GoalDocumentAdmissionContextV6,
    GoalContentSubjectMatchV1,
    GoalDocumentAdmissionItemV1,
    GoalMembershipReceiptV1,
    GoalTopicReviewProofV1,
    exact_document_subject_refs,
)
from app.domain.evidence.goal_documents import _normalize_goal_documents
from app.domain.generation.evidence_table import (
    spreadsheet_section_anchor,
    spreadsheet_section_for_row,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1
from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED


from app.domain.evidence.document_content_policy import allows_undated_content


class GoalBusinessDateReader(Protocol):
    def active_date_for(self, lineage: KnowledgeBaseEvidenceLineageV1) -> date | None: ...


class GoalTopicReviewReader(Protocol):
    def active_topic_review_for(
        self,
        lineage: KnowledgeBaseEvidenceLineageV1,
    ) -> tuple[DocumentTopicReviewV1, str] | None: ...


def require_current_goal_topics(
    context: GoalDocumentAdmissionContextV3
    | GoalDocumentAdmissionContextV4
    | GoalDocumentAdmissionContextV5
    | GoalDocumentAdmissionContextV6,
    batch: GoalExecutionBatchV1
    | GoalExecutionBatchV2
    | GoalExecutionSelectionBatchV1
    | GoalKnowledgeSupplementBatchV1,
    reader: GoalTopicReviewReader,
) -> None:
    """Re-read active Release topic review before admitting observed subjects."""
    results = {item.node_id: item for item in batch.results}
    items = {item.candidate_id: item for item in context.items}
    for proof in context.topic_proofs:
        item = items[proof.candidate_id]
        result = results.get(item.node_id)
        lineages = (
            tuple(
                part.knowledge_base_lineage
                for part in result.typed_payload.excerpts
                if part.knowledge_base_lineage is not None
                and (
                    part.knowledge_base_lineage.document_id,
                    part.knowledge_base_lineage.document_revision_id,
                    part.knowledge_base_lineage.content_hash,
                )
                == (proof.entry.document_id, proof.entry.revision_id, proof.entry.content_hash)
            )
            if result is not None and result.typed_payload is not None
            else ()
        )
        if not lineages or any(
            reader.active_topic_review_for(lineage) != (proof.entry, proof.review_hash)
            for lineage in lineages
        ):
            raise ExecutionScopeViolation("GOAL_TOPIC_REVIEW_PROOF_MISMATCH")


def require_current_goal_business_dates(
    context: GoalDocumentAdmissionContextV1
    | GoalDocumentAdmissionContextV2
    | GoalDocumentAdmissionContextV3
    | GoalDocumentAdmissionContextV4
    | GoalDocumentAdmissionContextV5
    | GoalDocumentAdmissionContextV6,
    batch: GoalExecutionBatchV1
    | GoalExecutionBatchV2
    | GoalExecutionSelectionBatchV1
    | GoalKnowledgeSupplementBatchV1,
    reader: GoalBusinessDateReader,
) -> None:
    """Evidence admission rechecks the active Release after Execution."""
    results = {item.node_id: item for item in batch.results}
    for item in context.items:
        if item.freshness.status != "known":
            continue
        result = results.get(item.node_id)
        lineages = (
            tuple(
                part.knowledge_base_lineage
                for part in result.typed_payload.excerpts
                if part.knowledge_base_lineage is not None
                and part.knowledge_base_lineage.document_id == item.provenance.document_id
                and part.knowledge_base_lineage.kb_release_id == item.provenance.snapshot_id
            )
            if result is not None and result.typed_payload is not None
            else ()
        )
        if not lineages or item.freshness.data_as_of is None:
            raise ExecutionScopeViolation("GOAL_BUSINESS_DATE_PROOF_MISMATCH")
        for lineage in lineages:
            current = reader.active_date_for(lineage)
            if current is None or item.freshness.data_as_of != datetime.combine(
                current, time.min, UTC
            ):
                raise ExecutionScopeViolation("GOAL_BUSINESS_DATE_PROOF_MISMATCH")


def build_goal_document_admission_context(
    *,
    handoff: MultiGoalRouteHandoffV1,
    compilation: GoalExecutionPlanCompilationV1,
    batch: GoalExecutionBatchV1
    | GoalExecutionBatchV2
    | GoalExecutionSelectionBatchV1
    | GoalKnowledgeSupplementBatchV1,
    scopes: tuple[GoalKnowledgeScopeV1, ...],
    receipts: Mapping[str, GoalMembershipReceiptV1],
    assessed_at: datetime,
    classification: str,
    connector_id: str,
    connector_version: str,
    business_date_reader: GoalBusinessDateReader | None = None,
    topic_review_reader: GoalTopicReviewReader | None = None,
    original_checkpoint: GoalContinuationCheckpointV2 | None = None,
    knowledge_undated_content_v1: bool = False,
    record_range_lookup_v1: bool = False,
    knowledge_content_topic_match_v1: bool = False,
    subject_clarification_v1: bool = False,
    selection_context: SelectionCoverageContextV1 | None = None,
) -> (
    GoalDocumentAdmissionContextV1
    | GoalDocumentAdmissionContextV2
    | GoalDocumentAdmissionContextV3
    | GoalDocumentAdmissionContextV4
    | GoalDocumentAdmissionContextV5
    | GoalDocumentAdmissionContextV6
):
    """No client input or synthetic membership; continuation requires original proof."""
    grant, route, envelope = handoff.grant, handoff.route, handoff.envelope
    if selection_context is not None:
        require_selection_coverage(
            route,
            grant,
            selection_context,
            compilation=compilation,
            batch=batch,
            assessed_at=assessed_at,
        )
    content_subject_matches = []
    continued = type(batch) is GoalExecutionBatchV2
    if continued:
        if type(original_checkpoint) is not GoalContinuationCheckpointV2:
            raise ExecutionScopeViolation("GOAL_ADMISSION_ORIGINAL_MEMBERSHIP_UNAVAILABLE")
        original_checkpoint = GoalContinuationCheckpointV2.model_validate(
            original_checkpoint.model_dump(mode="json")
        )
        if grant.query_envelope_hash != canonical_sha256(
            envelope
        ) or route.request_ref.query_envelope_hash != canonical_sha256(envelope):
            raise ExecutionScopeViolation("GOAL_ADMISSION_CURRENT_ENVELOPE_MISMATCH")
    elif original_checkpoint is not None:
        raise ExecutionScopeViolation("GOAL_ADMISSION_UNEXPECTED_ORIGINAL_PROOF")
    continuations = {ref.goal_id: ref for ref in batch.continuation_refs} if continued else {}
    original_records = (
        {record.scope.goal_id: record for record in original_checkpoint.records}
        if continued
        else {}
    )
    processing = _normalize_goal_documents(
        batch,
        compilation=compilation,
        grant=grant,
        scopes=scopes,
        assessed_at=assessed_at,
        selection_context=selection_context,
    )
    if (
        route.policy_summary.policy_snapshot_version == ""
        or envelope.runtime_snapshot.release_id != grant.release_id
        or envelope.runtime_snapshot.capability_registry_version
        != grant.capability_registry_version
        or envelope.runtime_snapshot.source_binding_version != grant.source_binding_version
        or envelope.runtime_snapshot.data_profile_version != grant.data_profile_version
        or classification not in {"internal", "confidential", "restricted"}
        or not connector_id
        or not connector_version
    ):
        raise ExecutionScopeViolation("GOAL_ADMISSION_RUNTIME_PROOF_MISSING")
    by_result = {result.node_id: result for result in batch.results}
    by_scope = {scope.node_scope.node_id: scope for scope in scopes}
    by_goal = {goal.goal_id: goal for goal in route.goals}
    multi_document = isinstance(handoff.document_decision, GoalDocumentAuthorizationDecisionV2)
    document_bindings = (
        {item.goal_id: item.binding for item in handoff.document_decision.document_bindings}
        if handoff.document_decision is not None and not multi_document
        else {}
    )
    subject_bindings = (
        tuple(
            GoalAdmissionSubjectBindingV2(
                goal_id=item.goal_id,
                subject_id=item.subject_binding.subject_id,
                binding=item.subject_binding.binding,
            )
            for item in handoff.document_decision.subject_bindings
        )
        if multi_document
        else ()
    )
    sources = sorted(
        {
            (source.source_id, source.kb_id, source.document_ids)
            for scope in scopes
            for source in scope.sources
        }
    )
    runtime_ref = RuntimeRef(
        release_id=grant.release_id,
        runtime_data_profile_id=f"knowledge-selection:{canonical_sha256(sources)[:24]}",
        runtime_data_profile_version=grant.data_profile_version,
        capability_registry_version=grant.capability_registry_version,
        source_binding_version=grant.source_binding_version,
        policy_snapshot_version=route.policy_summary.policy_snapshot_version,
    )
    items = []
    topic_proofs = []
    section_headings = {}
    if knowledge_content_topic_match_v1 and not continued and not multi_document:
        for candidate in processing.candidates:
            if anchor := spreadsheet_section_anchor(candidate.content):
                content = candidate.content
                key = (candidate.node_id, content.file_id, content.table_id, anchor[1])
                section_headings.setdefault(key, []).append(candidate)
    for candidate in processing.candidates:
        result = by_result[candidate.node_id]
        scope = by_scope[candidate.node_id]
        goal = by_goal[candidate.goal_id]
        ref = continuations.get(candidate.goal_id)
        original_record = original_records.get(candidate.goal_id) if ref is not None else None
        receipt = (
            original_record.membership_receipt
            if original_record is not None
            else receipts.get(candidate.node_id)
        )
        receipt_result = original_record.result if original_record is not None else result
        lineage = candidate.content.knowledge_base_lineage
        if (
            receipt is None
            or lineage is None
            or receipt.result_hash != receipt_result.content_hash
            or receipt.node_id != receipt_result.node_id
            or ref is not None
            and (
                ref.outcome != "reused" or original_record is None or candidate.node_id in receipts
            )
        ):
            raise ExecutionScopeViolation("GOAL_ADMISSION_MEMBERSHIP_PROOF_MISSING")
        lineages = tuple(
            excerpt.knowledge_base_lineage for excerpt in result.typed_payload.excerpts
        )
        if (
            receipt.lineages_hash
            != canonical_sha256([lineage.model_dump(mode="json") for lineage in lineages])
            or not receipt_result.started_at <= receipt.verified_at <= receipt_result.completed_at
        ):
            raise ExecutionScopeViolation("GOAL_ADMISSION_MEMBERSHIP_PROOF_MISMATCH")
        kb_sources = [source for source in scope.sources if source.kb_id == lineage.kb_id]
        pins = [pin for pin in scope.snapshot.knowledge_bases if pin.kb_id == lineage.kb_id]
        requirements = [
            req for req in goal.evidence_requirements if req.evidence_kind == "governed_document"
        ]
        if len(kb_sources) != 1 or len(pins) != 1 or len(requirements) != 1:
            raise ExecutionScopeViolation("GOAL_ADMISSION_SOURCE_OR_REQUIREMENT_AMBIGUOUS")
        req = requirements[0]
        instance = scope.node_scope.goal_grant
        if multi_document:
            matched = [
                item
                for item in subject_bindings
                if item.goal_id == goal.goal_id
                and (item.binding.kb_id, item.binding.document_id)
                == (lineage.kb_id, lineage.document_id)
            ]
            binding = matched[0].binding if len(matched) == 1 else None
            observed = (matched[0].subject_id,) if len(matched) == 1 else ()
            if bool(instance.document_ids) != (binding is not None) or (
                binding is not None
                and (
                    handoff.goal_ids.get(binding.candidate_id) != goal.goal_id
                    or (binding.kb_id, binding.release_id, binding.document_id, binding.revision_id)
                    != (
                        lineage.kb_id,
                        lineage.kb_release_id,
                        lineage.document_id,
                        lineage.document_revision_id,
                    )
                )
            ):
                raise ExecutionScopeViolation("GOAL_ADMISSION_DOCUMENT_IDENTITY_MISMATCH")
        else:
            binding = document_bindings.get(goal.goal_id)
            observed = set(exact_document_subject_refs(goal, binding))
            if bool(instance.document_ids) != (binding is not None) or (
                binding is not None
                and (
                    handoff.goal_ids.get(binding.candidate_id) != goal.goal_id
                    or instance.document_ids != (binding.document_id,)
                    or instance.knowledge_base_ids != (binding.kb_id,)
                    or (binding.kb_id, binding.release_id, binding.document_id, binding.revision_id)
                    != (
                        lineage.kb_id,
                        lineage.kb_release_id,
                        lineage.document_id,
                        lineage.document_revision_id,
                    )
                )
            ):
                raise ExecutionScopeViolation("GOAL_ADMISSION_DOCUMENT_IDENTITY_MISMATCH")
            if topic_review_reader is not None:
                reviewed = topic_review_reader.active_topic_review_for(lineage)
                if reviewed is not None:
                    entry, review_hash = reviewed
                    topic_proofs.append(
                        GoalTopicReviewProofV1(
                            candidate_id=candidate.candidate_id,
                            entry=entry,
                            review_hash=review_hash,
                        )
                    )
                    observed.update(
                        subject.subject_id
                        for subject in goal.subjects
                        if subject.display_label in entry.topics
                    )
            observed = tuple(sorted(observed))
        if req.time_scope is None:
            temporal = TemporalScope()
        else:
            try:
                start, end = (date.fromisoformat(value) for value in req.time_scope.split("/"))
                temporal = TemporalScope(period_start=start, period_end=end)
            except (TypeError, ValueError) as exc:
                raise ExecutionScopeViolation("GOAL_ADMISSION_TIME_SCOPE_INVALID") from exc
        proof = PolicyProof(
            grant_id=grant.grant_id,
            grant_version=grant.grant_version,
            grant_hash=grant.grant_hash,
            authorized_capability_id=scope.node_scope.capability_id,
            authorized_source_ids=instance.authorized_source_ids,
            authorized_entity_refs=instance.authorized_entity_ids,
            decision="filtered"
            if instance.row_policy_refs or instance.field_policy_refs
            else "allowed",
            row_policy_refs=instance.row_policy_refs,
            field_policy_refs=instance.field_policy_refs,
            output_classification=classification,
            policy_snapshot_version=runtime_ref.policy_snapshot_version,
        )
        business_date = (
            business_date_reader.active_date_for(lineage)
            if business_date_reader is not None
            else None
        )
        freshness = (
            Freshness(status="known", data_as_of=datetime.combine(business_date, time.min, UTC))
            if business_date is not None
            else Freshness(
                status="unknown",
                reason_code=DOCUMENT_CONTENT_DATE_UNREVIEWED
                if (
                    record_range_lookup_v1
                    and goal.goal_type == "business.order.lookup"
                    and req.time_scope is None
                )
                or allows_undated_content(
                    goal,
                    query=envelope.query_input.raw_query + "\n" + handoff.packet.effective_query,
                    enabled=knowledge_undated_content_v1,
                    bound_content=candidate.content
                    if (
                        binding is not None
                        and instance.document_ids == (binding.document_id,)
                        and len(route.goals) == len(goal.subjects) == 1
                        and tuple(observed) == (goal.subjects[0].subject_id,)
                    )
                    else None,
                )
                else "DOCUMENT_BUSINESS_DATE_UNKNOWN",
            )
        )
        if (
            knowledge_content_topic_match_v1
            and not continued
            and not multi_document
            and (subject_clarification_v1 or len(route.goals) == len(goal.subjects) == 1)
            and binding is None
            and not instance.document_ids
            and not instance.authorized_entity_ids
            and goal.subjects
            and all(s.resolved_entity_ref is None for s in goal.subjects)
            and allows_undated_content(
                goal,
                query=envelope.query_input.raw_query + "\n" + handoff.packet.effective_query,
                enabled=True,
            )
        ):
            matched = set(observed)
            content = candidate.content
            headings = section_headings.get(
                (candidate.node_id, content.file_id, content.table_id, content.row_id), ()
            )
            heading = headings[0] if len(headings) == 1 else None
            section_label = (
                spreadsheet_section_for_row(heading.content, content) if heading else None
            )
            for subject in goal.subjects:
                source = candidate
                if (
                    subject.display_label not in content.text
                    and section_label
                    and subject.display_label in section_label
                ):
                    source = heading
                start = source.content.text.find(subject.display_label)
                if len(subject.display_label.strip()) >= 2 and start >= 0:
                    content_subject_matches.append(
                        GoalContentSubjectMatchV1(
                            candidate_id=candidate.candidate_id,
                            subject_id=subject.subject_id,
                            char_start=start,
                            char_end=start + len(subject.display_label),
                            excerpt_hash=canonical_sha256(source.content.text),
                            section_heading_candidate_id=source.candidate_id
                            if source is not candidate
                            else None,
                        )
                    )
                    matched.add(subject.subject_id)
            observed = tuple(sorted(matched))
        items.append(
            GoalDocumentAdmissionItemV1(
                candidate_id=candidate.candidate_id,
                node_id=candidate.node_id,
                goal_id=candidate.goal_id,
                requirement_id=candidate.requirement_id,
                result_hash=result.content_hash,
                policy_proof=proof,
                provenance=SourceProvenance(
                    source_kind="vector_index"
                    if lineage.source_kind == "chunk"
                    else "knowledge_document",
                    source_id=kb_sources[0].source_id,
                    source_version=pins[0].ref_hash,
                    release_id=grant.release_id,
                    snapshot_id=lineage.kb_release_id,
                    index_version=(
                        lineage.document_index_version_id
                        if lineage.source_kind == "chunk"
                        else lineage.table_fact_index_version_id
                    ),
                    document_id=lineage.document_id,
                    connector_id=connector_id,
                    connector_version=connector_version,
                    data_profile_id=runtime_ref.runtime_data_profile_id,
                    data_profile_version=runtime_ref.runtime_data_profile_version,
                    retrieved_at=receipt.verified_at,
                ),
                freshness=freshness,
                temporal_scope=temporal,
                membership_receipt=receipt,
                requirement_binding=RequirementBinding(
                    requirement_id=goal.requirement_id,
                    evidence_kind=req.evidence_kind,
                    subject_refs=req.subject_refs,
                ),
                formal_time_scope=req.time_scope,
                formal_granularity=req.granularity,
                required=req.required,
                must_cite=req.must_cite,
                exact_document_binding=binding,
                observed_subject_refs=observed,
            )
        )
    context_type = (
        GoalDocumentAdmissionContextV4
        if continued
        else GoalDocumentAdmissionContextV6
        if content_subject_matches and subject_clarification_v1
        else GoalDocumentAdmissionContextV5
        if content_subject_matches
        else GoalDocumentAdmissionContextV2
        if multi_document
        else GoalDocumentAdmissionContextV3
        if topic_proofs
        else GoalDocumentAdmissionContextV1
    )
    context = context_type.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        compilation_hash=compilation.content_hash,
        batch_hash=batch.content_hash,
        grant_id=grant.grant_id,
        grant_version=grant.grant_version,
        grant_hash=grant.grant_hash,
        runtime_ref=runtime_ref,
        items=tuple(items),
        **(
            {"content_subject_matches": tuple(content_subject_matches)}
            if content_subject_matches
            else {}
        ),
        **({"subject_bindings": subject_bindings} if multi_document else {}),
        **(
            {"topic_proofs": tuple(sorted(topic_proofs, key=lambda proof: proof.candidate_id))}
            if context_type
            in {
                GoalDocumentAdmissionContextV3,
                GoalDocumentAdmissionContextV4,
                GoalDocumentAdmissionContextV5,
                GoalDocumentAdmissionContextV6,
            }
            else {}
        ),
        **(
            {
                "original_checkpoint": original_checkpoint,
                "continuation_refs": batch.continuation_refs,
                "proof_assessed_at": assessed_at,
            }
            if continued
            else {}
        ),
    )
    context.require_processing(processing, batch=batch, grant=grant, route=route, scopes=scopes)
    return context
