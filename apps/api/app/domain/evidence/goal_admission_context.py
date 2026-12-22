"""Server-only proof carried from Goal Execution to document Evidence ingress."""

import hashlib
from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import (
    Freshness,
    PolicyProof,
    RequirementBinding,
    RuntimeRef,
    SourceProvenance,
    TemporalScope,
)
from app.domain.evidence.goal_documents import GoalDocumentProcessingV1
from app.domain.generation.evidence_table import spreadsheet_section_for_row
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.goal_selection import GoalExecutionSelectionBatchV1
from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1
from app.domain.agent_run.goal_continuation import (
    GoalContinuationCheckpointV2,
    GoalContinuationRefV1,
    GoalExecutionBatchV2,
    continuation_authority_hash,
    goal_semantics_hash_for_goal,
)
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1 as GoalMembershipReceiptV1
from app.domain.agent_run.resolver import GoalDocumentBindingV1
from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import GoalSpecV2, RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1


class GoalDocumentAdmissionItemV1(ContractModel):
    candidate_id: ContractId
    node_id: ContractId
    goal_id: ContractId
    requirement_id: ContractId
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_proof: PolicyProof
    provenance: SourceProvenance
    freshness: Freshness
    temporal_scope: TemporalScope
    membership_receipt: GoalMembershipReceiptV1
    requirement_binding: RequirementBinding
    formal_time_scope: NonEmptyStr | None = None
    formal_granularity: NonEmptyStr | None = None
    required: bool
    must_cite: bool
    # Only a uniquely matched, authorized document title can produce a subject ref.
    exact_document_binding: GoalDocumentBindingV1 | None = None
    observed_subject_refs: tuple[ContractId, ...] = ()


def exact_document_subject_refs(
    goal: GoalSpecV2,
    binding: GoalDocumentBindingV1 | None,
) -> tuple[str, ...]:
    """Map one verified document title, never a general business subject."""
    if binding is None:
        return ()
    matches = tuple(
        subject.subject_id
        for subject in goal.subjects
        if hashlib.sha256(subject.display_label.encode("utf-8")).hexdigest()
        == binding.matched_name_sha256
    )
    return matches if len(matches) == 1 else ()


class GoalDocumentAdmissionContextV1(ContractModel):
    """No text, copied Grant, or executable plan; old Evidence DTOs are untouched."""

    schema_version: Literal["goal-document-admission-context.v1"] = (
        "goal-document-admission-context.v1"
    )
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    workspace: NonEmptyStr
    compilation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_id: ContractId
    grant_version: NonEmptyStr
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    runtime_ref: RuntimeRef
    items: tuple[GoalDocumentAdmissionItemV1, ...]
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentAdmissionContextV1":
        payload = {"schema_version": "goal-document-admission-context.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        if self.request_id != self.trace_id or self.runtime_ref.release_id == "":
            raise ValueError("Goal admission identity invalid")
        if len({item.candidate_id for item in self.items}) != len(self.items):
            raise ValueError("duplicate Goal admission candidate")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("Goal admission context hash mismatch")
        return self

    def require_processing(
        self,
        processing: GoalDocumentProcessingV1,
        *,
        batch: GoalExecutionBatchV1 | GoalExecutionSelectionBatchV1 | GoalKnowledgeSupplementBatchV1,
        grant: AuthorizedScopeGrantV3,
        route: RoutePlanV3,
        scopes: tuple[GoalKnowledgeScopeV1, ...],
    ) -> None:
        # A canonical hash alone cannot attest that a verifier ran. The trusted
        # Execution producer must additionally supply the actual receipt.
        if type(batch) not in {GoalExecutionBatchV1, GoalExecutionSelectionBatchV1,
                               GoalKnowledgeSupplementBatchV1}:
            raise ValueError("GOAL_ADMISSION_ORIGINAL_MEMBERSHIP_UNAVAILABLE")
        self._require_processing(processing, batch=batch, grant=grant, route=route, scopes=scopes)

    def _require_processing(self, processing, *, batch, grant, route, scopes) -> None:
        self.__class__.model_validate(self.model_dump(mode="json"))
        if (
            self.compilation_hash != processing.compilation_hash
            or self.batch_hash != processing.batch_hash
            or self.batch_hash != batch.content_hash
            or (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.workspace,
                self.grant_id,
                self.grant_version,
                self.grant_hash,
            )
            != (
                grant.request_id,
                grant.trace_id,
                grant.actor_id,
                grant.workspace,
                grant.grant_id,
                grant.grant_version,
                grant.grant_hash,
            )
            or (
                self.runtime_ref.release_id,
                self.runtime_ref.runtime_data_profile_version,
                self.runtime_ref.capability_registry_version,
                self.runtime_ref.source_binding_version,
                self.runtime_ref.policy_snapshot_version,
            )
            != (
                grant.release_id,
                grant.data_profile_version,
                grant.capability_registry_version,
                grant.source_binding_version,
                route.policy_summary.policy_snapshot_version,
            )
            or {
                item.candidate_id: (
                    item.goal_id,
                    item.requirement_id,
                    item.node_id,
                    item.result_hash,
                )
                for item in self.items
            }
            != {
                item.candidate_id: (
                    item.goal_id,
                    item.requirement_id,
                    item.node_id,
                    item.result_hash,
                )
                for item in processing.candidates
            }
        ):
            raise ValueError("GOAL_ADMISSION_CONTEXT_CANDIDATE_MISMATCH")
        candidates = {item.candidate_id: item for item in processing.candidates}
        results = {item.node_id: item for item in batch.results}
        by_scope = {item.node_scope.node_id: item for item in scopes}
        goals = {item.goal_id: item for item in route.goals}
        if any(scope.node_scope.route_plan_hash != canonical_sha256(route) for scope in scopes):
            raise ValueError("GOAL_ADMISSION_ROUTE_PROOF_MISMATCH")
        source_selection = sorted(
            {
                (source.source_id, source.kb_id, source.document_ids)
                for scope in scopes
                for source in scope.sources
            }
        )
        if self.runtime_ref.runtime_data_profile_id != (
            f"knowledge-selection:{canonical_sha256(source_selection)[:24]}"
        ):
            raise ValueError("GOAL_ADMISSION_CONTEXT_PROFILE_MISMATCH")
        for item in self.items:
            candidate = candidates[item.candidate_id]
            result = results[item.node_id]
            scope = by_scope[item.node_id]
            goal = goals[item.goal_id]
            lineage = candidate.content.knowledge_base_lineage
            source = next(
                (
                    part
                    for part in scope.sources
                    if part.kb_id == candidate.content.knowledge_base_id
                ),
                None,
            )
            pin = next(
                (
                    part
                    for part in scope.snapshot.knowledge_bases
                    if part.kb_id == candidate.content.knowledge_base_id
                ),
                None,
            )
            requirements = [
                req
                for req in goal.evidence_requirements
                if req.evidence_kind == "governed_document"
            ]
            proof = item.policy_proof
            receipt = item.membership_receipt
            instance = scope.node_scope.goal_grant
            if (
                lineage is None
                or source is None
                or pin is None
                or len(requirements) != 1
                or proof.grant_id != grant.grant_id
                or proof.grant_version != grant.grant_version
                or proof.grant_hash != grant.grant_hash
                or proof.authorized_capability_id != scope.node_scope.capability_id
                or proof.authorized_source_ids != scope.node_scope.goal_grant.authorized_source_ids
                or proof.authorized_entity_refs != scope.node_scope.goal_grant.authorized_entity_ids
                or proof.row_policy_refs != scope.node_scope.goal_grant.row_policy_refs
                or proof.field_policy_refs != scope.node_scope.goal_grant.field_policy_refs
                or proof.decision
                != ("filtered" if proof.row_policy_refs or proof.field_policy_refs else "allowed")
                or proof.policy_snapshot_version != self.runtime_ref.policy_snapshot_version
                or item.provenance.source_id != source.source_id
                or item.provenance.source_kind
                != ("vector_index" if lineage.source_kind == "chunk" else "knowledge_document")
                or item.provenance.source_version != pin.ref_hash
                or item.provenance.release_id != grant.release_id
                or item.provenance.snapshot_id != lineage.kb_release_id
                or item.provenance.document_id != lineage.document_id
                or item.provenance.index_version
                != (
                    lineage.document_index_version_id
                    if lineage.source_kind == "chunk"
                    else lineage.table_fact_index_version_id
                )
                or item.provenance.data_profile_id != self.runtime_ref.runtime_data_profile_id
                or item.provenance.data_profile_version
                != self.runtime_ref.runtime_data_profile_version
                or item.provenance.retrieved_at != receipt.verified_at
                or not self._membership_matches(item, result, candidate)
                or item.requirement_binding.requirement_id != goal.requirement_id
                or item.requirement_binding.evidence_kind != "governed_document"
                or item.requirement_binding.subject_refs != requirements[0].subject_refs
                or item.formal_time_scope != requirements[0].time_scope
                or item.formal_granularity != requirements[0].granularity
                or item.required != requirements[0].required
                or item.must_cite != requirements[0].must_cite
                or not self._document_identity_matches(item, goal, instance, lineage)
            ):
                raise ValueError("GOAL_ADMISSION_CONTEXT_PROOF_MISMATCH")

    def _membership_matches(self, item, result, candidate) -> bool:
        receipt = item.membership_receipt
        return (
            receipt.node_id == item.node_id
            and receipt.result_hash == result.content_hash
            and result.started_at <= receipt.verified_at <= result.completed_at
            and receipt.lineages_hash
            == canonical_sha256(
                [
                    excerpt.knowledge_base_lineage.model_dump(mode="json")
                    for excerpt in result.typed_payload.excerpts
                ]
            )
        )

    def _document_identity_matches(self, item, goal, instance, lineage) -> bool:
        binding = item.exact_document_binding
        return (
            bool(instance.document_ids) == (binding is not None)
            and (
                binding is None
                or (
                    instance.document_ids == (binding.document_id,)
                    and instance.knowledge_base_ids == (binding.kb_id,)
                    and (
                        binding.kb_id,
                        binding.release_id,
                        binding.document_id,
                        binding.revision_id,
                    )
                    == (
                        lineage.kb_id,
                        lineage.kb_release_id,
                        lineage.document_id,
                        lineage.document_revision_id,
                    )
                )
            )
            and item.observed_subject_refs == exact_document_subject_refs(goal, binding)
        )


class GoalAdmissionSubjectBindingV2(ContractModel):
    goal_id: ContractId
    subject_id: ContractId
    binding: GoalDocumentBindingV1


class GoalDocumentAdmissionContextV2(GoalDocumentAdmissionContextV1):
    """New Goal-only pair proof; the V1 admission contract remains unchanged."""

    schema_version: Literal["goal-document-admission-context.v2"] = (
        "goal-document-admission-context.v2"
    )
    subject_bindings: tuple[GoalAdmissionSubjectBindingV2, ...] = Field(min_length=1)

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentAdmissionContextV2":
        payload = {"schema_version": "goal-document-admission-context.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _pair_set_is_unique(self):
        subjects = [(item.goal_id, item.subject_id) for item in self.subject_bindings]
        pairs = [
            (item.goal_id, item.binding.kb_id, item.binding.document_id)
            for item in self.subject_bindings
        ]
        if len(set(subjects)) != len(subjects) or len(set(pairs)) != len(pairs):
            raise ValueError("Goal admission subject pairs must be unique")
        return self

    def require_processing(self, processing, *, batch, grant, route, scopes) -> None:
        self._require_subject_bindings(grant=grant, route=route, scopes=scopes)
        super().require_processing(processing, batch=batch, grant=grant, route=route, scopes=scopes)

    def _require_subject_bindings(self, *, grant, route, scopes) -> None:
        goals = {item.goal_id: item for item in route.goals}
        instances = {item.goal_id: item for item in grant.goal_grants}
        grouped: dict[str, list[GoalAdmissionSubjectBindingV2]] = {}
        for item in self.subject_bindings:
            grouped.setdefault(item.goal_id, []).append(item)
        expected = {goal_id for goal_id, instance in instances.items() if instance.document_ids}
        if set(grouped) != expected:
            raise ValueError("GOAL_ADMISSION_SUBJECT_SET_MISMATCH")
        for goal_id, bindings in grouped.items():
            goal, instance = goals.get(goal_id), instances[goal_id]
            if (
                goal is None
                or {item.subject_id for item in bindings}
                != {item.subject_id for item in goal.subjects}
                or {(item.binding.kb_id, item.binding.document_id) for item in bindings}
                != {
                    (source.kb_id, doc)
                    for source in scopes
                    if source.node_scope.goal_id == goal_id
                    for source in source.sources
                    for doc in source.document_ids
                }
                or {item.binding.kb_id for item in bindings} != set(instance.knowledge_base_ids)
                or {item.binding.document_id for item in bindings} != set(instance.document_ids)
                or len({item.binding.candidate_id for item in bindings}) != 1
                or any(
                    exact_document_subject_refs(goal, item.binding) != (item.subject_id,)
                    for item in bindings
                )
            ):
                raise ValueError("GOAL_ADMISSION_SUBJECT_SET_MISMATCH")

    def _document_identity_matches(self, item, goal, instance, lineage) -> bool:
        binding = item.exact_document_binding
        if not instance.document_ids:
            return binding is None and item.observed_subject_refs == ()
        subjects = tuple(
            proof.subject_id
            for proof in self.subject_bindings
            if proof.goal_id == goal.goal_id and proof.binding == binding
        )
        return (
            binding is not None
            and len(subjects) == 1
            and item.observed_subject_refs == subjects
            and (binding.kb_id, binding.release_id, binding.document_id, binding.revision_id)
            == (
                lineage.kb_id,
                lineage.kb_release_id,
                lineage.document_id,
                lineage.document_revision_id,
            )
            and binding.kb_id in instance.knowledge_base_ids
            and binding.document_id in instance.document_ids
        )


class GoalTopicReviewProofV1(ContractModel):
    candidate_id: ContractId
    review_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entry: DocumentTopicReviewV1


class GoalDocumentAdmissionContextV3(GoalDocumentAdmissionContextV1):
    """KB-only ordinary subjects require reviewed document-topic ownership."""

    schema_version: Literal["goal-document-admission-context.v3"] = (
        "goal-document-admission-context.v3"
    )
    topic_proofs: tuple[GoalTopicReviewProofV1, ...] = Field(min_length=1)

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentAdmissionContextV3":
        payload = {"schema_version": "goal-document-admission-context.v3", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _topic_proofs_unique(self):
        ids = tuple(item.candidate_id for item in self.topic_proofs)
        if ids != tuple(sorted(set(ids))) or not set(ids).issubset(
            {item.candidate_id for item in self.items}
        ):
            raise ValueError("Goal topic proofs must be sorted, unique, and candidate-bound")
        return self

    def _document_identity_matches(
        self, item, goal, instance, lineage, *, content_refs: tuple[str, ...] = ()
    ) -> bool:
        binding = item.exact_document_binding
        proof = next(
            (part for part in self.topic_proofs if part.candidate_id == item.candidate_id), None
        )
        if proof is not None and (
            proof.entry.document_id != lineage.document_id
            or proof.entry.revision_id != lineage.document_revision_id
            or proof.entry.content_hash != lineage.content_hash
        ):
            return False
        observed = set(exact_document_subject_refs(goal, binding))
        observed.update(content_refs)
        if proof is not None:
            observed.update(
                subject.subject_id
                for subject in goal.subjects
                if subject.display_label in proof.entry.topics
            )
        return (
            bool(instance.document_ids) == (binding is not None)
            and (
                binding is None
                or (
                    instance.document_ids == (binding.document_id,)
                    and instance.knowledge_base_ids == (binding.kb_id,)
                    and (
                        binding.kb_id,
                        binding.release_id,
                        binding.document_id,
                        binding.revision_id,
                    )
                    == (
                        lineage.kb_id,
                        lineage.kb_release_id,
                        lineage.document_id,
                        lineage.document_revision_id,
                    )
                )
            )
            and item.observed_subject_refs == tuple(sorted(observed))
        )


class GoalContentSubjectMatchV1(ContractModel):
    candidate_id: ContractId
    subject_id: ContractId
    char_start: int = Field(ge=0)
    char_end: int = Field(gt=0)
    excerpt_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    section_heading_candidate_id: ContractId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class GoalDocumentAdmissionContextV5(GoalDocumentAdmissionContextV3):
    """Literal content matches are candidates for verification, not reviewed ownership."""

    schema_version: Literal["goal-document-admission-context.v5"] = (
        "goal-document-admission-context.v5"
    )
    topic_proofs: tuple[GoalTopicReviewProofV1, ...] = ()
    content_subject_matches: tuple[GoalContentSubjectMatchV1, ...] = Field(min_length=1)

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": "goal-document-admission-context.v5", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    def require_processing(self, processing, *, batch, grant, route, scopes):
        from app.domain.evidence.document_content_policy import allows_undated_content

        candidates = {item.candidate_id: item for item in processing.candidates}
        multi = type(self) is GoalDocumentAdmissionContextV6
        if (len(route.goals) != 1 and not multi) or type(batch) is GoalExecutionBatchV2:
            raise ValueError("GOAL_CONTENT_TOPIC_SCOPE_INVALID")
        goals = {goal.goal_id: goal for goal in route.goals}
        matched_goals = {
            candidates[m.candidate_id].goal_id
            for m in self.content_subject_matches
            if m.candidate_id in candidates
        }
        if any(
            not allows_undated_content(goals[gid], query=goals[gid].standalone_query, enabled=True)
            or (len(goals[gid].subjects) != 1 and not multi)
            or any(s.resolved_entity_ref is not None for s in goals[gid].subjects)
            for gid in matched_goals
        ) or any(
            item.document_ids or item.authorized_entity_ids
            for item in grant.goal_grants
            if item.goal_id in matched_goals
        ):
            raise ValueError("GOAL_CONTENT_TOPIC_SCOPE_INVALID")
        ids = [(item.candidate_id, item.subject_id) for item in self.content_subject_matches]
        if len(ids) != len(set(ids)):
            raise ValueError("GOAL_CONTENT_TOPIC_DUPLICATE")
        for match in self.content_subject_matches:
            candidate = candidates.get(match.candidate_id)
            goal = goals.get(candidate.goal_id) if candidate is not None else None
            subject = (
                next((s for s in goal.subjects if s.subject_id == match.subject_id), None)
                if goal
                else None
            )
            source = candidate
            if match.section_heading_candidate_id is not None:
                source = candidates.get(match.section_heading_candidate_id)
                if (
                    source is None
                    or candidate is None
                    or subject is None
                    or source.node_id != candidate.node_id
                    or source.goal_id != candidate.goal_id
                    or source.requirement_id != candidate.requirement_id
                    or subject.display_label not in (
                        spreadsheet_section_for_row(source.content, candidate.content) or ""
                    )
                ):
                    raise ValueError("GOAL_CONTENT_TOPIC_EXCERPT_MISMATCH")
            if (
                source is None
                or subject is None
                or len(subject.display_label.strip()) < 2
                or match.char_end > len(source.content.text)
                or match.char_end - match.char_start != len(subject.display_label)
                or canonical_sha256(source.content.text) != match.excerpt_hash
                or source.content.text[match.char_start : match.char_end]
                != subject.display_label
            ):
                raise ValueError("GOAL_CONTENT_TOPIC_EXCERPT_MISMATCH")
        super().require_processing(processing, batch=batch, grant=grant, route=route, scopes=scopes)

    def _document_identity_matches(self, item, goal, instance, lineage):
        refs = tuple(
            part.subject_id for part in self.content_subject_matches
            if part.candidate_id == item.candidate_id
        )
        if refs and (instance.document_ids or item.exact_document_binding is not None):
            return False
        return super()._document_identity_matches(
            item, goal, instance, lineage, content_refs=refs
        )


class GoalDocumentAdmissionContextV6(GoalDocumentAdmissionContextV5):
    """Independent literal anchors for each subject; no name-to-fact assertion."""

    schema_version: Literal["goal-document-admission-context.v6"] = (
        "goal-document-admission-context.v6"
    )

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": "goal-document-admission-context.v6", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))


class GoalDocumentAdmissionContextV4(GoalDocumentAdmissionContextV1):
    """New request authority with exact original membership proof for resumed chunks."""

    schema_version: Literal["goal-document-admission-context.v4"] = (
        "goal-document-admission-context.v4"
    )
    original_checkpoint: GoalContinuationCheckpointV2
    continuation_refs: tuple[GoalContinuationRefV1, ...] = Field(min_length=1, max_length=64)
    proof_assessed_at: datetime
    subject_bindings: tuple[GoalAdmissionSubjectBindingV2, ...] = ()
    topic_proofs: tuple[GoalTopicReviewProofV1, ...] = ()

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": "goal-document-admission-context.v4", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _originals_closed(self):
        checkpoint = self.original_checkpoint
        refs = {ref.goal_id: ref for ref in self.continuation_refs}
        records = {record.scope.goal_id: record for record in checkpoint.records}
        if (
            type(checkpoint) is not GoalContinuationCheckpointV2
            or len(refs) != len(self.continuation_refs)
            or set(refs) != set(records)
            or self.proof_assessed_at.tzinfo is None
            or self.proof_assessed_at.utcoffset() is None
            or not checkpoint.created_at <= self.proof_assessed_at < checkpoint.expires_at
            or checkpoint.actor_id != self.actor_id
            or checkpoint.original_request_id == self.request_id
            or any(
                (
                    ref.checkpoint_id,
                    ref.checkpoint_hash,
                    ref.original_request_id,
                    ref.original_result_hash,
                    ref.original_grant_hash,
                )
                != (
                    checkpoint.checkpoint_id,
                    checkpoint.content_hash,
                    records[goal_id].result.request_id,
                    records[goal_id].result.content_hash,
                    records[goal_id].result.parent_grant_hash,
                )
                for goal_id, ref in refs.items()
            )
        ):
            raise ValueError("GOAL_ADMISSION_ORIGINAL_PROOF_MISMATCH")
        for item in self.items:
            ref = refs.get(item.goal_id)
            if ref is not None and ref.outcome == "reused":
                record = records[item.goal_id]
                if (
                    record.result.capability_id != "knowledge_search"
                    or item.membership_receipt != record.membership_receipt
                    or item.result_hash != ref.current_result_hash
                    or item.provenance.retrieved_at != record.membership_receipt.verified_at
                ):
                    raise ValueError("GOAL_ADMISSION_ORIGINAL_MEMBERSHIP_UNAVAILABLE")
        if self.subject_bindings:
            GoalDocumentAdmissionContextV2._pair_set_is_unique(self)
        if self.topic_proofs:
            GoalDocumentAdmissionContextV3._topic_proofs_unique(self)
        return self

    def require_current_original_proof(self, *, batch, grant, route, scopes, assessed_at):
        """Pure replay proof assessment, including the present expiry and source pins."""
        self.__class__.model_validate(self.model_dump(mode="json"))
        if (
            type(batch) is not GoalExecutionBatchV2
            or batch.continuation_refs != self.continuation_refs
            or assessed_at.tzinfo is None
            or assessed_at.utcoffset() is None
            or assessed_at < self.proof_assessed_at
            or assessed_at >= self.original_checkpoint.expires_at
            or self.original_checkpoint.actor_id != grant.actor_id
            or self.original_checkpoint.authority_hash != continuation_authority_hash(grant)
            or self.original_checkpoint.route_plan_id != route.route_plan_id
        ):
            raise ValueError("GOAL_ADMISSION_ORIGINAL_AUTHORITY_MISMATCH")
        results = {result.goal_id: result for result in batch.results}
        sources = {scope.node_scope.goal_id: scope for scope in scopes}
        goals = {goal.goal_id: goal for goal in route.goals}
        records = {record.scope.goal_id: record for record in self.original_checkpoint.records}
        for ref in self.continuation_refs:
            result, record = results.get(ref.goal_id), records[ref.goal_id]
            if (
                result is None
                or ref.current_result_hash != result.content_hash
                or (ref.outcome == "reused") != (result.status in {"ok", "empty"})
            ):
                raise ValueError("GOAL_ADMISSION_CONTINUATION_REF_MISMATCH")
            if ref.outcome != "reused":
                continue
            source, goal = sources.get(ref.goal_id), goals.get(ref.goal_id)
            if (
                source is None
                or goal is None
                or record.scope.goal_grant != source.node_scope.goal_grant
                or record.scope.requirement_id != source.node_scope.requirement_id
                or record.scope.capability_id != source.node_scope.capability_id
                or record.scope.output_type != source.node_scope.output_type
                or record.goal_semantics_hash != goal_semantics_hash_for_goal(goal)
                or record.result.tool_name != result.tool_name
                or record.result.release_id != result.release_id
                or record.result.source_versions != result.source_versions
                or result.source_versions
                != {f"kb:{pin.kb_id}": pin.ref_hash for pin in source.snapshot.knowledge_bases}
                or record.result.typed_payload != result.typed_payload
                or record.result.limitation_codes != result.limitation_codes
            ):
                raise ValueError("GOAL_ADMISSION_ORIGINAL_SCOPE_MISMATCH")
            source.require_current(assessed_at)

    def require_processing(self, processing, *, batch, grant, route, scopes):
        self.require_current_original_proof(
            batch=batch, grant=grant, route=route, scopes=scopes, assessed_at=self.proof_assessed_at
        )
        if self.subject_bindings:
            GoalDocumentAdmissionContextV2._require_subject_bindings(
                self, grant=grant, route=route, scopes=scopes
            )
        self._require_processing(processing, batch=batch, grant=grant, route=route, scopes=scopes)

    def _membership_matches(self, item, result, candidate):
        ref = next((ref for ref in self.continuation_refs if ref.goal_id == item.goal_id), None)
        if candidate.continuation_ref != ref:
            return False
        if ref is None:
            return super()._membership_matches(item, result, candidate)
        record = next(
            record
            for record in self.original_checkpoint.records
            if record.scope.goal_id == item.goal_id
        )
        return (
            ref.outcome == "reused"
            and item.membership_receipt == record.membership_receipt
            and record.membership_receipt is not None
            and record.result.typed_payload == result.typed_payload
        )

    def _document_identity_matches(self, item, goal, instance, lineage):
        if self.subject_bindings:
            return GoalDocumentAdmissionContextV2._document_identity_matches(
                self, item, goal, instance, lineage
            )
        if self.topic_proofs:
            return GoalDocumentAdmissionContextV3._document_identity_matches(
                self, item, goal, instance, lineage
            )
        return super()._document_identity_matches(item, goal, instance, lineage)
