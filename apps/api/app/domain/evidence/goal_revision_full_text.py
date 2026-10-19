"""Evidence admission for verified active-Release revision bytes, never index hits."""

from datetime import UTC, datetime, time
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
from app.domain.agent_run.execution_result import (
    Freshness,
    PolicyProof,
    RuntimeRef,
    SourceProvenance,
    TemporalScope,
)
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.domain.agent_run.knowledge_revision_full_text import (
    GoalRevisionReadReceiptV1,
    KnowledgeRevisionFullTextPayloadV1,
    KnowledgeRevisionFullTextV1,
    KnowledgeRevisionTextChunkV1,
    KnowledgeRevisionFullTextV2,
    KnowledgeRevisionTextChunkV2,
    RevisionSourceLocationV1,
)
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.evidence.citation_mapper import document_citation_item
from app.domain.evidence.decisions import EvidenceAdmissionPolicy
from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED, assess_freshness
from app.domain.evidence.document_content_policy import allows_undated_full_revision
from app.domain.evidence.goal_admission import (
    GoalDocumentAdmissionDecisionV1,
    _GoalAssessmentCandidate,
    admits_undated_document_content,
)
from app.domain.evidence.goal_admission_context import (
    GoalAdmissionSubjectBindingV2,
    exact_document_subject_refs,
)
from app.domain.evidence.goal_documents import _normalize_goal_documents
from app.domain.evidence.ingestion import decide_evidence_admission
from app.domain.evidence.provenance import ProvenanceRule, assess_provenance
from app.domain.knowledge_base.business_date_review import DocumentBusinessDateReviewV1
from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1


class GoalRevisionBlobProofV1(ContractModel):
    identity: AuthorizedDocumentIdentityV1
    release_ref: KnowledgeBaseSnapshotRef
    raw_byte_size: int = Field(ge=1, le=10 * 1024 * 1024)
    parser_name: Literal["strict-utf8-revision-text"]
    parser_version: Literal["v1"]
    decoded_text_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decoded_char_count: int = Field(ge=1, le=200_000)
    total_chunks: int = Field(ge=1, le=100)
    document_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    chunk_ordinal: int = Field(ge=1, le=100)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)
    text_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    read_receipt: GoalRevisionReadReceiptV1
    business_date_review: DocumentBusinessDateReviewV1
    business_date_review_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _exact_identity(self):
        identity, review = self.identity, self.business_date_review
        if (
            review is not None
            and (identity.document_id, identity.revision_id, identity.content_hash)
            != (review.document_id, review.revision_id, review.content_hash)
            or (identity.kb_id, identity.release_id)
            != (self.release_ref.kb_id, self.release_ref.release_id)
            or self.document_manifest_hash not in self.read_receipt.document_manifest_hashes
            or not 0 <= self.char_start < self.char_end <= self.decoded_char_count
            or self.chunk_ordinal > self.total_chunks
        ):
            raise ValueError("GOAL_FULLTEXT_REVISION_PROOF_MISMATCH")
        return self


class GoalRevisionBlobProofV2(GoalRevisionBlobProofV1):
    schema_version: Literal["goal-revision-blob-proof.v2"] = "goal-revision-blob-proof.v2"
    parser_name: Literal["pymupdf-complete-text", "python-docx-complete-text"]
    parser_version: NonEmptyStr
    unit_count: int = Field(ge=1, le=1000)
    location: RevisionSourceLocationV1


class GoalRevisionBlobProofV3(GoalRevisionBlobProofV1):
    """Complete revision content; no claim of a reviewed business date."""

    schema_version: Literal["goal-revision-blob-proof.v3"] = "goal-revision-blob-proof.v3"
    date_basis: Literal["document_content_only"] = "document_content_only"
    business_date_review: None = None
    business_date_review_hash: None = None
    parser_name: Literal[
        "strict-utf8-revision-text", "pymupdf-complete-text", "python-docx-complete-text"
    ]
    parser_version: NonEmptyStr
    unit_count: int | None = Field(default=None, ge=1, le=1000)
    location: RevisionSourceLocationV1 | None = None

    @model_validator(mode="after")
    def _parser_shape(self):
        if self.parser_name == "strict-utf8-revision-text":
            if (
                self.parser_version != "v1"
                or self.unit_count is not None
                or self.location is not None
            ):
                raise ValueError("GOAL_FULLTEXT_CONTENT_PROOF_PARSER_MISMATCH")
        elif self.unit_count is None or self.location is None:
            raise ValueError("GOAL_FULLTEXT_CONTENT_PROOF_PARSER_MISMATCH")
        return self


class GoalRevisionEvidenceDocumentV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    evidence_id: ContractId
    candidate_id: ContractId
    subject_refs: tuple[ContractId, ...] = Field(min_length=1)
    entity_refs: tuple[ContractId, ...] = ()
    content: DocumentSupportContent
    provenance: SourceProvenance
    freshness: Freshness
    temporal_scope: TemporalScope
    citation: CitationCatalogItemV1
    revision_blob_proof: GoalRevisionBlobProofV1 | GoalRevisionBlobProofV2 | GoalRevisionBlobProofV3
    policy_proof: PolicyProof

    @property
    def evidence_hash(self) -> str:
        return canonical_sha256(self)

    @model_validator(mode="after")
    def _closed(self):
        proof, content, provenance = self.revision_blob_proof, self.content, self.provenance
        KnowledgeRevisionTextChunkV1(
            ordinal=proof.chunk_ordinal,
            char_start=proof.char_start,
            char_end=proof.char_end,
            text=content.text,
            text_hash=proof.text_hash,
        )
        expected_span = (
            f"revision:{proof.identity.revision_id}:chars:{proof.char_start}-{proof.char_end}"
        )
        location = getattr(proof, "location", None)
        expected_freshness = (
            Freshness(status="unknown", reason_code=DOCUMENT_CONTENT_DATE_UNREVIEWED)
            if isinstance(proof, GoalRevisionBlobProofV3)
            else Freshness(
                status="known",
                data_as_of=datetime.combine(
                    proof.business_date_review.effective_date, time.min, UTC
                ),
            )
        )
        if location:
            expected_span = f"revision:{proof.identity.revision_id}:{location.source_span}:chars:{proof.char_start}-{proof.char_end}"
        candidate_hash = canonical_sha256(
            [
                value.model_dump(mode="json")
                for value in (content, proof, self.policy_proof, provenance, self.freshness)
            ]
        )
        expected_citation = document_citation_item(
            evidence_id=self.evidence_id,
            evidence_hash=candidate_hash,
            content=content,
            provenance=(provenance,),
        )
        if (
            content.knowledge_base_lineage is not None
            or content.source_type != "chunk"
            or (content.knowledge_base_id, content.file_id, content.file_name, content.source_span)
            != (
                proof.identity.kb_id,
                proof.identity.document_id,
                proof.identity.display_name,
                expected_span,
            )
            or content.page != (location.page if location else None)
            or content.table_id != (location.table_id if location else None)
            or content.retrieval_score is not None
            or (
                provenance.source_kind,
                provenance.document_id,
                provenance.snapshot_id,
                provenance.source_version,
                provenance.retrieved_at,
                provenance.index_version,
            )
            != (
                "knowledge_document",
                content.file_id,
                proof.identity.release_id,
                proof.release_ref.ref_hash,
                proof.read_receipt.verified_at,
                None,
            )
            or self.freshness != expected_freshness
            or self.temporal_scope != TemporalScope()
            or self.citation.evidence_id != self.evidence_id
            or (
                self.citation.file_id,
                self.citation.file_name,
                self.citation.source_type,
                self.citation.source_span,
                self.citation.page,
                self.citation.preview_text,
            )
            != (
                content.file_id,
                content.file_name,
                content.source_type,
                content.source_span,
                content.page,
                content.text[:1_000],
            )
            or self.policy_proof.authorized_capability_id != "knowledge_document_full_text"
            or provenance.source_id not in self.policy_proof.authorized_source_ids
            or self.evidence_id != "evidence-" + candidate_hash
            or self.citation != expected_citation
            or len(set(self.subject_refs)) != len(self.subject_refs)
        ):
            raise ValueError("GOAL_FULLTEXT_EVIDENCE_ITEM_MISMATCH")
        return self


class GoalRevisionFullTextEvidenceEntryV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    outcome: Literal["ready", "refused", "failed", "blocked"]
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    evidence_ids: tuple[ContractId, ...]


class GoalRevisionFullTextEvidenceBatchV1(ContractModel):
    schema_version: Literal["goal-revision-full-text-evidence-batch.v1"] = (
        "goal-revision-full-text-evidence-batch.v1"
    )
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    compilation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    current_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[GoalRevisionFullTextEvidenceEntryV1, ...]
    items: tuple[GoalRevisionEvidenceDocumentV1, ...]
    decisions: tuple[GoalDocumentAdmissionDecisionV1, ...]
    assessed_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @property
    def eligible_goal_ids(self) -> tuple[str, ...]:
        return tuple(entry.goal_id for entry in self.entries if entry.outcome == "ready")

    @classmethod
    def build(cls, **values: object):
        payload = {"schema_version": "goal-revision-full-text-evidence-batch.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        if (
            self.request_id != self.trace_id
            or self.assessed_at.tzinfo is None
            or self.assessed_at.utcoffset() is None
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
            or len({entry.goal_id for entry in self.entries}) != len(self.entries)
            or len({item.evidence_id for item in self.items}) != len(self.items)
            or tuple(sorted(self.items, key=lambda item: (item.ordinal, item.evidence_id)))
            != self.items
        ):
            raise ValueError("GOAL_FULLTEXT_EVIDENCE_BATCH_INVALID")
        admitted = {decision.candidate_id: decision for decision in self.decisions}
        for entry in self.entries:
            items = tuple(item for item in self.items if item.goal_id == entry.goal_id)
            if (
                entry.evidence_ids != tuple(item.evidence_id for item in items)
                or (entry.outcome == "ready") != bool(items)
                or any(
                    item.ordinal != entry.ordinal or item.requirement_id != entry.requirement_id
                    for item in items
                )
            ):
                raise ValueError("GOAL_FULLTEXT_EVIDENCE_ENTRY_INVALID")
            if items and (
                {item.revision_blob_proof.document_manifest_hash for item in items}
                != set(items[0].revision_blob_proof.read_receipt.document_manifest_hashes)
                or any(
                    item.revision_blob_proof.read_receipt
                    != items[0].revision_blob_proof.read_receipt
                    for item in items
                )
            ):
                raise ValueError("GOAL_FULLTEXT_EVIDENCE_DOCUMENT_SET_INCOMPLETE")
        if set(self.eligible_goal_ids) != {item.goal_id for item in self.items}:
            raise ValueError("GOAL_FULLTEXT_EVIDENCE_GOAL_SET_MISMATCH")
        groups = {}
        for item in self.items:
            proof = item.revision_blob_proof
            decision = admitted.get(item.candidate_id)
            if (
                decision is None
                or decision.outcome != "accepted"
                and not (
                    isinstance(proof, GoalRevisionBlobProofV3)
                    and admits_undated_document_content(decision, item)
                )
                or decision.policy_hash != self.policy_hash
                or decision.candidate_hash != item.evidence_id.removeprefix("evidence-")
                or (decision.goal_id, decision.requirement_id, decision.node_id)
                != (item.goal_id, item.requirement_id, proof.read_receipt.node_id)
                or decision.policy_proof_hash != item.policy_proof.proof_hash
                or (item.policy_proof.grant_hash, item.provenance.release_id)
                != (self.grant_hash, self.release_id)
                or proof.read_receipt.verified_at > self.assessed_at
                or proof.business_date_review is not None
                and proof.business_date_review.reviewed_at > self.assessed_at
            ):
                raise ValueError("GOAL_FULLTEXT_EVIDENCE_ADMISSION_MISMATCH")
            groups.setdefault((item.goal_id, proof.document_manifest_hash), []).append(item)
        for items in groups.values():
            items.sort(key=lambda item: item.revision_blob_proof.chunk_ordinal)
            head = items[0].revision_blob_proof
            varying_fields = {"chunk_ordinal", "char_start", "char_end", "text_hash", "location"}
            metadata = head.model_dump(exclude=varying_fields)
            if len(items) != head.total_chunks or any(
                item.revision_blob_proof.model_dump(exclude=varying_fields) != metadata
                for item in items
            ):
                raise ValueError("GOAL_FULLTEXT_EVIDENCE_DOCUMENT_INCOMPLETE")
            binary = getattr(head, "location", None) is not None
            document_type = KnowledgeRevisionFullTextV2 if binary else KnowledgeRevisionFullTextV1
            chunk_type = KnowledgeRevisionTextChunkV2 if binary else KnowledgeRevisionTextChunkV1
            doc = document_type(
                **head.model_dump(
                    include={
                        "identity",
                        "release_ref",
                        "raw_byte_size",
                        "parser_name",
                        "parser_version",
                        "decoded_text_hash",
                        "decoded_char_count",
                        *(("unit_count",) if binary else ()),
                    }
                ),
                chunks=tuple(
                    chunk_type(
                        ordinal=item.revision_blob_proof.chunk_ordinal,
                        char_start=item.revision_blob_proof.char_start,
                        char_end=item.revision_blob_proof.char_end,
                        text=item.content.text,
                        text_hash=item.revision_blob_proof.text_hash,
                        **({"location": item.revision_blob_proof.location} if binary else {}),
                    )
                    for item in items
                ),
            )
            if doc.manifest_hash != head.document_manifest_hash:
                raise ValueError("GOAL_FULLTEXT_EVIDENCE_DOCUMENT_HASH_MISMATCH")
        return self


def govern_goal_revision_full_text(
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    compilation: GoalExecutionPlanCompilationV1,
    batch: GoalExecutionBatchV1 | GoalExecutionBatchV2,
    scopes: tuple[GoalKnowledgeScopeV1, ...],
    current_snapshot: AuthorizedKnowledgeBaseCatalogSnapshot,
    current_identities: tuple[AuthorizedDocumentIdentityV1, ...],
    reviewed_dates: dict[tuple[str, str], tuple[DocumentBusinessDateReviewV1, str] | None],
    *,
    receipts: tuple[GoalRevisionReadReceiptV1, ...],
    subject_bindings: tuple[GoalAdmissionSubjectBindingV2, ...],
    policy: EvidenceAdmissionPolicy,
    assessed_at: datetime,
    undated_content_enabled: bool = False,
) -> GoalRevisionFullTextEvidenceBatchV1:
    """Pure ingress: source reads and review reads belong to server-owned producers."""
    if type(batch) not in {GoalExecutionBatchV1, GoalExecutionBatchV2}:
        raise ValueError("GOAL_FULLTEXT_BATCH_VERSION_UNSUPPORTED")
    if isinstance(batch, GoalExecutionBatchV2) and {
        ref.goal_id for ref in batch.continuation_refs
    } & {
        result.goal_id
        for result in batch.results
        if result.capability_id == "knowledge_document_full_text"
    }:
        raise ValueError("GOAL_FULLTEXT_ORIGINAL_READ_PROOF_UNAVAILABLE")
    route = type(route).model_validate(route.model_dump())
    _normalize_goal_documents(
        batch, compilation=compilation, grant=grant, scopes=scopes, assessed_at=assessed_at
    )
    current_snapshot = AuthorizedKnowledgeBaseCatalogSnapshot.model_validate(
        current_snapshot.model_dump()
    )
    if (
        (
            current_snapshot.request_id,
            current_snapshot.trace_id,
            current_snapshot.scope_grant_id,
            current_snapshot.scope_grant_hash,
        )
        != (grant.request_id, grant.trace_id, grant.grant_id, grant.grant_hash)
        or not max(result.completed_at for result in batch.results)
        <= current_snapshot.captured_at
        <= assessed_at
        or assessed_at >= current_snapshot.expires_at
        or (route.request_ref.request_id, route.request_ref.trace_id)
        != (grant.request_id, grant.trace_id)
        or route.scope.authorized_scope_grant_ref is None
        or route.scope.authorized_scope_grant_ref.grant_hash != grant.grant_hash
        or compilation.resolution.route_plan_hash != canonical_sha256(route)
    ):
        raise ValueError("GOAL_FULLTEXT_CURRENT_RELEASE_PROOF_INVALID")
    if (derivation := grant.document_scope_derivation) is not None:
        try:
            derivation.require_current(grant, current_snapshot, current_identities, at=assessed_at)
        except ValueError as exc:
            raise ValueError("GOAL_FULLTEXT_DOCUMENT_DERIVATION_INVALID") from exc
    pins = {ref.kb_id: ref for ref in current_snapshot.knowledge_bases}
    identities = {}
    for identity in current_identities:
        identity = AuthorizedDocumentIdentityV1.model_validate(identity.model_dump())
        key = (identity.kb_id, identity.document_id)
        if (
            key in identities
            or identity.kb_id not in pins
            or identity.release_id != pins[identity.kb_id].release_id
        ):
            raise ValueError("GOAL_FULLTEXT_CURRENT_DOCUMENT_PROOF_INVALID")
        identities[key] = identity
    receipt_by_node = {
        receipt.node_id: GoalRevisionReadReceiptV1.model_validate(receipt.model_dump())
        for receipt in receipts
    }
    expected = {
        result.node_id
        for result in batch.results
        if result.capability_id == "knowledge_document_full_text" and result.status == "ok"
    }
    if len(receipt_by_node) != len(receipts) or set(receipt_by_node) != expected:
        raise ValueError("GOAL_FULLTEXT_READ_RECEIPT_INCOMPLETE")
    # A separate, owner-approved provenance profile; the indexed profile is unchanged.
    provenance_policy = policy.provenance_policy.model_copy(
        update={
            "policy_id": "knowledge-revision-blob-provenance",
            "policy_version": "v1",
            "rules": tuple(
                rule
                for rule in policy.provenance_policy.rules
                if rule.candidate_kind != "document_support"
            )
            + (
                ProvenanceRule(
                    candidate_kind="document_support",
                    allowed_source_kinds=("knowledge_document",),
                    require_snapshot_id=True,
                ),
            ),
        }
    )
    policy = EvidenceAdmissionPolicy.model_validate(
        policy.model_copy(
            update={
                "policy_id": "knowledge-revision-blob-admission",
                "policy_version": "v1",
                "provenance_policy": provenance_policy,
            }
        ).model_dump()
    )
    scope_by_node, goals = (
        {scope.node_scope.node_id: scope for scope in scopes},
        {goal.goal_id: goal for goal in route.goals},
    )
    ordinals = {binding.goal_id: binding.ordinal for binding in compilation.resolution.bindings}
    source_sets = sorted(
        {
            (source.source_id, source.kb_id, source.document_ids)
            for scope in scopes
            for source in scope.sources
        }
    )
    runtime = RuntimeRef(
        release_id=grant.release_id,
        runtime_data_profile_id=f"knowledge-selection:{canonical_sha256(source_sets)[:24]}",
        runtime_data_profile_version=grant.data_profile_version,
        capability_registry_version=grant.capability_registry_version,
        source_binding_version=grant.source_binding_version,
        policy_snapshot_version=route.policy_summary.policy_snapshot_version,
    )
    entries, items, decisions = [], [], []
    for result in batch.results:
        if result.capability_id != "knowledge_document_full_text":
            continue
        scope, goal = scope_by_node[result.node_id], goals[result.goal_id]
        ordinal = ordinals[goal.goal_id]
        if goal.goal_type != "knowledge.question_answer" or goal.output_intent not in {
            "summary",
            "comparison",
        }:
            raise ValueError("GOAL_FULLTEXT_ROUTE_UNSUPPORTED")
        requirements = [
            requirement
            for requirement in goal.evidence_requirements
            if requirement.evidence_kind == "governed_document"
        ]
        if (
            len(requirements) != 1
            or (
                requirements[0].subject_refs
                and set(requirements[0].subject_refs)
                != {subject.subject_id for subject in goal.subjects}
            )
            or not requirements[0].required
            or not requirements[0].must_cite
        ):
            raise ValueError("GOAL_FULLTEXT_REQUIREMENT_PROOF_INVALID")
        if result.status != "ok":
            entries.append(
                GoalRevisionFullTextEvidenceEntryV1(
                    ordinal=ordinal,
                    goal_id=goal.goal_id,
                    requirement_id=result.requirement_id,
                    outcome="blocked" if result.status == "blocked" else "failed",
                    reason_codes=(result.error_code or "GOAL_FULLTEXT_RESULT_EMPTY",),
                    evidence_ids=(),
                )
            )
            continue
        payload = result.typed_payload
        receipt = receipt_by_node[result.node_id]
        if (
            not isinstance(payload, KnowledgeRevisionFullTextPayloadV1)
            or receipt.result_hash != result.content_hash
            or receipt.document_manifest_hashes
            != tuple(sorted(doc.manifest_hash for doc in payload.documents))
            or not result.started_at <= receipt.verified_at <= result.completed_at
            or result.source_versions
            != {f"kb:{ref.kb_id}": ref.ref_hash for ref in scope.snapshot.knowledge_bases}
            or any(pins.get(ref.kb_id) != ref for ref in scope.snapshot.knowledge_bases)
        ):
            raise ValueError("GOAL_FULLTEXT_READ_RECEIPT_MISMATCH")
        expected_pairs = {
            (source.kb_id, doc) for source in scope.sources for doc in source.document_ids
        }
        if {
            (doc.identity.kb_id, doc.identity.document_id) for doc in payload.documents
        } != expected_pairs:
            raise ValueError("GOAL_FULLTEXT_DOCUMENT_SCOPE_MISMATCH")
        bindings = [
            GoalAdmissionSubjectBindingV2.model_validate(binding.model_dump())
            for binding in subject_bindings
            if binding.goal_id == goal.goal_id
        ]
        if (
            {binding.subject_id for binding in bindings}
            != {subject.subject_id for subject in goal.subjects}
            or len(bindings) != len(goal.subjects)
            or {(binding.binding.kb_id, binding.binding.document_id) for binding in bindings}
            != expected_pairs
        ):
            raise ValueError("GOAL_FULLTEXT_SUBJECT_COVERAGE_INCOMPLETE")
        if requirements[0].time_scope is not None or requirements[0].granularity is not None:
            entries.append(
                GoalRevisionFullTextEvidenceEntryV1(
                    ordinal=ordinal,
                    goal_id=goal.goal_id,
                    requirement_id=result.requirement_id,
                    outcome="refused",
                    reason_codes=("GOAL_FULLTEXT_TEMPORAL_BASIS_UNAVAILABLE",),
                    evidence_ids=(),
                )
            )
            continue
        selected, reasons = [], []
        for doc in payload.documents:
            identity = doc.identity
            key = (identity.kb_id, identity.document_id)
            if identity != identities.get(key) or doc.release_ref != pins.get(identity.kb_id):
                raise ValueError("GOAL_FULLTEXT_ACTIVE_REVISION_MISMATCH")
            matched = [
                binding
                for binding in bindings
                if (binding.binding.kb_id, binding.binding.document_id) == key
            ]
            if not matched or any(
                (
                    binding.binding.release_id,
                    binding.binding.revision_id,
                    binding.binding.content_hash,
                )
                != (identity.release_id, identity.revision_id, identity.content_hash)
                or exact_document_subject_refs(goal, binding.binding) != (binding.subject_id,)
                for binding in matched
            ):
                raise ValueError("GOAL_FULLTEXT_SUBJECT_DOCUMENT_MISMATCH")
            review = reviewed_dates.get(key)
            content_only = review is None and allows_undated_full_revision(
                goal, enabled=undated_content_enabled
            )
            if review is None and not content_only:
                reasons.append("DOCUMENT_BUSINESS_DATE_UNKNOWN")
                continue
            entry, review_hash = None, None
            if review is not None:
                entry, review_hash = review
                entry = DocumentBusinessDateReviewV1.model_validate(entry.model_dump())
                if (entry.document_id, entry.revision_id, entry.content_hash) != (
                    identity.document_id,
                    identity.revision_id,
                    identity.content_hash,
                ) or entry.reviewed_at > assessed_at:
                    raise ValueError("GOAL_FULLTEXT_BUSINESS_DATE_PROOF_MISMATCH")
            instance = scope.node_scope.goal_grant
            proof = PolicyProof(
                grant_id=grant.grant_id,
                grant_version=grant.grant_version,
                grant_hash=grant.grant_hash,
                authorized_capability_id="knowledge_document_full_text",
                authorized_source_ids=instance.authorized_source_ids,
                authorized_entity_refs=instance.authorized_entity_ids,
                row_policy_refs=instance.row_policy_refs,
                field_policy_refs=instance.field_policy_refs,
                decision="filtered"
                if instance.row_policy_refs or instance.field_policy_refs
                else "allowed",
                output_classification="confidential",
                policy_snapshot_version=runtime.policy_snapshot_version,
            )
            source = next(source for source in scope.sources if source.kb_id == identity.kb_id)
            provenance = SourceProvenance(
                source_kind="knowledge_document",
                source_id=source.source_id,
                source_version=doc.release_ref.ref_hash,
                release_id=grant.release_id,
                snapshot_id=identity.release_id,
                document_id=identity.document_id,
                connector_id="goal-knowledge-revision-full-text-tool",
                connector_version="v1",
                data_profile_id=runtime.runtime_data_profile_id,
                data_profile_version=grant.data_profile_version,
                retrieved_at=receipt.verified_at,
            )
            freshness = (
                Freshness(status="unknown", reason_code=DOCUMENT_CONTENT_DATE_UNREVIEWED)
                if content_only
                else Freshness(
                    status="known", data_as_of=datetime.combine(entry.effective_date, time.min, UTC)
                )
            )
            for part in doc.chunks:
                candidate_id = "goal-revision-candidate-" + canonical_sha256(
                    (result.content_hash, doc.manifest_hash, part.ordinal)
                )
                content = DocumentSupportContent(
                    excerpt_id=candidate_id,
                    source_type="chunk",
                    text=part.text,
                    knowledge_base_id=identity.kb_id,
                    file_id=identity.document_id,
                    file_name=identity.display_name,
                    source_span=f"revision:{identity.revision_id}:chars:{part.char_start}-{part.char_end}",
                    **(
                        {
                            "page": part.location.page,
                            "table_id": part.location.table_id,
                        }
                        if isinstance(doc, KnowledgeRevisionFullTextV2)
                        else {}
                    ),
                )
                binary = isinstance(doc, KnowledgeRevisionFullTextV2)
                if binary:
                    content = content.model_copy(
                        update={
                            "source_span": f"revision:{identity.revision_id}:{part.location.source_span}:chars:{part.char_start}-{part.char_end}"
                        }
                    )
                proof_type = (
                    GoalRevisionBlobProofV3
                    if content_only
                    else GoalRevisionBlobProofV2
                    if binary
                    else GoalRevisionBlobProofV1
                )
                blob_proof = proof_type(
                    **doc.model_dump(exclude={"chunks", "schema_version"}),
                    **({"location": part.location} if binary else {}),
                    total_chunks=len(doc.chunks),
                    document_manifest_hash=doc.manifest_hash,
                    chunk_ordinal=part.ordinal,
                    char_start=part.char_start,
                    char_end=part.char_end,
                    text_hash=part.text_hash,
                    read_receipt=receipt,
                    business_date_review=entry,
                    business_date_review_hash=review_hash,
                )
                candidate_hash = canonical_sha256(
                    [
                        value.model_dump(mode="json")
                        for value in (content, blob_proof, proof, provenance, freshness)
                    ]
                )
                assessed = _GoalAssessmentCandidate(
                    candidate_id,
                    candidate_hash,
                    "document_support",
                    content,
                    runtime,
                    (provenance,),
                    freshness,
                    (),
                    result.limitation_codes,
                )
                prov_assessment = assess_provenance(
                    assessed, policy.provenance_policy, assessed_at=assessed_at
                )
                fresh_assessment = assess_freshness(
                    assessed, policy.freshness_policy, assessed_at=assessed_at
                )
                outcome, codes = decide_evidence_admission(
                    policy=policy,
                    policy_snapshot_version=runtime.policy_snapshot_version,
                    grant_expires_at=scope.node_scope.expires_at,
                    data_classification=proof.output_classification,
                    provenance=prov_assessment,
                    freshness=fresh_assessment,
                    warning_codes=(),
                    limitation_codes=result.limitation_codes,
                    content=content,
                    assessed_at=assessed_at,
                )
                decisions.append(
                    GoalDocumentAdmissionDecisionV1(
                        candidate_id=candidate_id,
                        goal_id=goal.goal_id,
                        requirement_id=result.requirement_id,
                        node_id=result.node_id,
                        candidate_hash=candidate_hash,
                        outcome=outcome,
                        reason_codes=codes,
                        policy_hash=policy.policy_hash,
                        policy_proof_hash=proof.proof_hash,
                        provenance_assessment=prov_assessment,
                        freshness_assessment=fresh_assessment,
                        assessed_at=assessed_at,
                    )
                )
                evidence_id = "evidence-" + candidate_hash
                citation = document_citation_item(
                    evidence_id=evidence_id,
                    evidence_hash=candidate_hash,
                    content=content,
                    provenance=(provenance,),
                )
                candidate_item = GoalRevisionEvidenceDocumentV1(
                    ordinal=ordinal,
                    goal_id=goal.goal_id,
                    requirement_id=result.requirement_id,
                    evidence_id=evidence_id,
                    candidate_id=candidate_id,
                    subject_refs=tuple(binding.subject_id for binding in matched),
                    content=content,
                    provenance=provenance,
                    freshness=freshness,
                    temporal_scope=TemporalScope(),
                    citation=citation,
                    revision_blob_proof=blob_proof,
                    policy_proof=proof,
                )
                if outcome != "accepted" and not (
                    content_only and admits_undated_document_content(decisions[-1], candidate_item)
                ):
                    reasons.extend(codes)
                    continue
                selected.append(candidate_item)
        selected.sort(key=lambda item: (item.ordinal, item.evidence_id))
        if reasons:
            selected = []
        items.extend(selected)
        entries.append(
            GoalRevisionFullTextEvidenceEntryV1(
                ordinal=ordinal,
                goal_id=goal.goal_id,
                requirement_id=result.requirement_id,
                outcome="ready" if selected else "refused",
                reason_codes=tuple(dict.fromkeys(reasons)) or ("GOAL_FULLTEXT_COMPLETE_APPROVED",),
                evidence_ids=tuple(item.evidence_id for item in selected),
            )
        )
    return GoalRevisionFullTextEvidenceBatchV1.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_hash=canonical_sha256(route),
        grant_hash=grant.grant_hash,
        compilation_hash=compilation.content_hash,
        batch_hash=batch.content_hash,
        current_snapshot_hash=canonical_sha256(current_snapshot),
        policy_hash=policy.policy_hash,
        entries=tuple(sorted(entries, key=lambda entry: entry.ordinal)),
        items=tuple(sorted(items, key=lambda item: (item.ordinal, item.evidence_id))),
        decisions=tuple(decisions),
        assessed_at=assessed_at,
    )
