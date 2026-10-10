"""Pure admission and citation identity for one exact news execution batch."""

from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1, CitationCatalogV1
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ArtifactRef, RuntimeRef
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.skill_runtime.execution import ReadOnlySkillScopeBindingV1
from app.domain.skill_runtime.external_news import (
    ExternalNewsItemV1,
    ExternalNewsResultsPayloadV1,
    NEWS_CAPABILITY,
)


class NewsEvidenceItemV1(ContractModel):
    evidence_id: str
    requirement_id: str
    item: ExternalNewsItemV1
    response_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @property
    def evidence_hash(self) -> str:
        return canonical_sha256(self)


class _NewsEvidencePayloadV1(ContractModel):
    scope_binding: ReadOnlySkillScopeBindingV1
    runtime_ref: RuntimeRef
    execution_batch_ref: VersionedArtifactRefV1
    items: tuple[NewsEvidenceItemV1, ...] = Field(max_length=320)
    required_requirement_ids: tuple[str, ...]
    limitation_codes: tuple[str, ...]
    assessed_at: AwareDatetime


class NewsEvidenceBundleV1(_NewsEvidencePayloadV1):
    schema_version: Literal["external-news-evidence.v1"] = "external-news-evidence.v1"
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        payload = _NewsEvidencePayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _sealed(self):
        payload = _NewsEvidencePayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("NEWS_EVIDENCE_HASH_MISMATCH")
        if len({i.evidence_id for i in self.items}) != len(self.items):
            raise ValueError("NEWS_EVIDENCE_ID_DUPLICATE")
        if self.execution_batch_ref.artifact_schema_version != "execution-result-batch.v2":
            raise ValueError("NEWS_EXECUTION_BATCH_VERSION_MISMATCH")
        if (
            not self.required_requirement_ids
            or len(set(self.required_requirement_ids)) != len(self.required_requirement_ids)
            or any(i.requirement_id not in self.required_requirement_ids for i in self.items)
            or {i.requirement_id for i in self.items}
            not in (set(), set(self.required_requirement_ids))
            or not {"EXTERNAL_NEWS_PROVIDER_GENERATED", "EXTERNAL_NEWS_ORIGINAL_NOT_FETCHED"}
            <= set(self.limitation_codes)
            or (not self.items) != ("EXTERNAL_NEWS_NO_RESULTS" in self.limitation_codes)
        ):
            raise ValueError("NEWS_EVIDENCE_COVERAGE_MISMATCH")
        return self

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=f"news-evidence:{self.execution_batch_ref.artifact_id}",
            revision=1,
            artifact_hash=self.content_hash,
        )

    def citation_catalog(self) -> CitationCatalogV1:
        return CitationCatalogV1(
            evidence_bundle_ref=self.to_ref(),
            items=tuple(
                CitationCatalogItemV1(
                    evidence_id=e.evidence_id,
                    citation_id=f"citation:{e.evidence_id}",
                    source_type="public_web",
                    file_id=e.item.item_id,
                    file_name=e.item.title,
                    source_span=e.item.service_url,
                    preview_text=(e.item.summary or "")[:1000],
                )
                for e in self.items
            ),
        )


def admit_external_news(
    batch: ExecutionResultBatchV2,
    binding: ReadOnlySkillScopeBindingV1,
    plan: ExecutionPlan,
    runtime_ref: RuntimeRef,
    *,
    assessed_at,
) -> NewsEvidenceBundleV1:
    batch = ExecutionResultBatchV2.model_validate(batch.model_dump())
    binding = ReadOnlySkillScopeBindingV1.model_validate(binding.model_dump())
    plan = ExecutionPlan.model_validate(plan.model_dump())
    if (
        batch.request_ref != binding.request_ref
        or batch.plan_ref != binding.plan_ref
        or batch.scope_grant_ref != binding.scope_grant_ref
        or batch.runtime_lineage_ref != binding.runtime_ref
        or canonical_sha256(plan) != binding.plan_ref.execution_plan_hash
        or any(node.inputs != binding.to_node_inputs() for node in plan.nodes)
        or not binding.scope_grant_ref.issued_at <= assessed_at < binding.scope_grant_ref.expires_at
        or len(plan.nodes) != 1
        or len(batch.results) != 1
        or batch.results[0].node_ref.node_id != plan.nodes[0].node_id
        or batch.status != "completed"
    ):
        raise ValueError("NEWS_EVIDENCE_EXECUTION_BINDING_MISMATCH")
    result = batch.results[0]
    if (
        result.capability_ref.capability_id != NEWS_CAPABILITY
        or result.capability_ref.adapter_id != "aihot-read"
        or result.policy_proof.authorized_source_ids != binding.authorized_source_ids
        or {r.requirement_id for r in result.requirement_bindings}
        != set(plan.required_evidence_ids)
        or any(
            r.evidence_kind != "public_web" or r.subject_refs != binding.authorized_source_ids
            for r in result.requirement_bindings
        )
        or len(result.provenance) != 1
        or result.provenance[0].source_kind != "public_web"
        or result.provenance[0].source_id not in binding.authorized_source_ids
        or result.provenance[0].retrieved_at > assessed_at
        or result.provenance[0].source_version != runtime_ref.source_binding_version
        or result.provenance[0].data_profile_id != runtime_ref.runtime_data_profile_id
        or result.provenance[0].data_profile_version != runtime_ref.runtime_data_profile_version
    ):
        raise ValueError("NEWS_EVIDENCE_SOURCE_MISMATCH")
    payload = result.payload
    if result.status == "ok":
        if (
            not isinstance(payload, ExternalNewsResultsPayloadV1)
            or payload.source_id != result.provenance[0].source_id
            or canonical_sha256(payload.request) != binding.input_hash
            or payload.response_sha256 != result.provenance[0].snapshot_id
            or payload.retrieved_at != result.provenance[0].retrieved_at
        ):
            raise ValueError("NEWS_EVIDENCE_RESPONSE_MISMATCH")
        values = tuple(payload.items)
        response_hash = payload.response_sha256
    elif result.status == "empty" and result.payload is None:
        values = ()
        response_hash = result.provenance[0].snapshot_id
    else:
        raise ValueError("NEWS_EVIDENCE_RESULT_NOT_ADMISSIBLE")
    items = tuple(
        NewsEvidenceItemV1(
            evidence_id=f"news:{canonical_sha256([batch.batch_hash, r.requirement_id, item.item_id])[:24]}",
            requirement_id=r.requirement_id,
            item=item,
            response_sha256=response_hash,
        )
        for r in result.requirement_bindings
        for item in values
    )
    limitations = tuple(
        sorted(
            set(result.limitation_codes)
            | {"EXTERNAL_NEWS_PROVIDER_GENERATED", "EXTERNAL_NEWS_ORIGINAL_NOT_FETCHED"}
            | (
                {"EXTERNAL_NEWS_PUBLICATION_DATE_UNKNOWN"}
                if any(i.item.published_at is None for i in items)
                else set()
            )
            | ({"EXTERNAL_NEWS_NO_RESULTS"} if not items else set())
        )
    )
    return NewsEvidenceBundleV1.build(
        scope_binding=binding,
        runtime_ref=runtime_ref,
        execution_batch_ref=VersionedArtifactRefV1(
            artifact_id=batch.batch_id,
            revision=batch.revision,
            artifact_schema_version=batch.schema_version,
            artifact_hash=batch.batch_hash,
        ),
        items=items,
        required_requirement_ids=tuple(plan.required_evidence_ids),
        limitation_codes=limitations,
        assessed_at=assessed_at,
    )
