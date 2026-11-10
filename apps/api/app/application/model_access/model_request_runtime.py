"""Bind actual model prompts to trusted request sources and a retained release."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4
import logging

from pydantic import Field, SecretStr

from app.application.model_access.model_access_runtime import (
    ModelAccessRuntime,
    PublishedModelSnapshot,
    PurposeModelUnavailable,
)
from app.application.access.network_policy_service import NetworkPolicyError, NetworkPolicyService
from app.application.access.network_source_service import NetworkSourceService
from app.domain.context.temporary_attachment_scope import TemporaryAttachmentManifestBindingV1
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.model_access.contracts import ModelAccessDTO
from app.domain.network_policy.contracts import (
    EgressCallV1,
    MAX_EGRESS_WIRE_BYTES,
    OcrPageMediaV1,
    ResolvedNetworkContextV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
    AnalyticsSummaryInputV1,
    AnalyticsSummaryPermitV1,
    SyntheticPlanningInputV1,
    SyntheticPlanningPermitV1,
    BusinessPlanningPermitV1,
    SkillPackageSourceV1,
    SkillPackagePermitV1,
)
from app.domain.network_policy.targets import DestinationDenied
from app.domain.retrieval.evidence import EvidencePack
from app.domain.tokens.estimator import estimate_messages_tokens
from app.infrastructure.governed_http import GovernedHttpClient
from app.infrastructure.embedding.model_access_provider import PublishedEmbeddingProvider
from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
from app.infrastructure.llm.model_runtime_scope import RequestEmbeddingCache
from app.infrastructure.rerank.model_access_provider import PublishedReranker
from app.infrastructure.model_access_secrets import ModelAccessSecretUnavailable
from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessStoreError

if TYPE_CHECKING:
    from app.infrastructure.ocr.model_access_engine import OcrImageInput, PublishedGlmOcrEngine

_MODEL_UNAVAILABLE = (
    PurposeModelUnavailable,
    DestinationDenied,
    ModelAccessSecretUnavailable,
    ModelAccessStoreError,
)
logger = logging.getLogger(__name__)


class ModelCallSources(ModelAccessDTO):
    """Server-owned source closure for the complete prompt, including its history.

    Input roots are supplied by the existing routing/Evidence handoff. This
    bridge never infers authority from prompt text or from a client source ID.
    """

    input_sources: tuple[SourceVersionRefV1, ...] = Field(min_length=1, max_length=1000)
    document_lineages: tuple[KnowledgeBaseEvidenceLineageV1, ...] = Field(
        default=(), max_length=1000
    )
    attachment_bindings: tuple[TemporaryAttachmentManifestBindingV1, ...] = Field(
        default=(), max_length=32
    )
    conversation_sources: tuple[SourceAuthorizationV1, ...] = Field(default=(), max_length=1000)
    analytics_summaries: tuple[AnalyticsSummaryInputV1, ...] = Field(default=(), max_length=2)
    synthetic_planning_inputs: tuple[SyntheticPlanningInputV1, ...] = Field(
        default=(), max_length=1
    )
    synthetic_sources: tuple[SourceAuthorizationV1, ...] = Field(default=(), max_length=1)
    business_planning_permits: tuple[BusinessPlanningPermitV1, ...] = Field(
        default=(), max_length=1
    )
    business_sources: tuple[SourceAuthorizationV1, ...] = Field(default=(), max_length=1)
    skill_sources: tuple[SkillPackageSourceV1, ...] = Field(default=(), max_length=32)


TrustedModelSources = Callable[[str, EvidencePack | None], ModelCallSources]


@dataclass(frozen=True)
class ModelRequestRuntime:
    context: ResolvedNetworkContextV1
    models: ModelAccessRuntime
    network: NetworkPolicyService
    sources: NetworkSourceService
    trusted_sources: TrustedModelSources
    client: GovernedHttpClient | None = None
    task_deadline: datetime | None = None
    reasoning_effort: str | None = None
    snapshot: PublishedModelSnapshot = field(init=False)
    embedding_cache: RequestEmbeddingCache = field(
        default_factory=RequestEmbeddingCache,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        if self.task_deadline is not None and self.task_deadline.utcoffset() is None:
            raise NetworkPolicyError("egress_budget_exceeded")
        if self.context.workspace_id != self.models.scope.workspace_id:
            raise NetworkPolicyError("network_context_changed", 409)
        try:
            snapshot = self.models.load(self.context.model_access_release_id)
            recipient_hash = self.models.recipients(
                snapshot,
                self.context.answer_method,
                self.context.answer_model_entry_id,
            )[1]
        except _MODEL_UNAVAILABLE:
            raise NetworkPolicyError("purpose_model_unavailable", 503) from None
        if recipient_hash != self.context.recipient_set_hash:
            raise NetworkPolicyError("network_context_changed", 409)
        object.__setattr__(self, "snapshot", snapshot)

    def resolve(
        self, purpose: str, evidence: EvidencePack | None
    ) -> (
        PublishedModelGenerator
        | PublishedEmbeddingProvider
        | PublishedGlmOcrEngine
        | PublishedReranker
    ):
        """PurposeModelProxy resolver. Each invocation captures its own source facts."""
        try:
            selected_model = self.context.answer_model_entry_id if purpose == "answer" else None
            connection, model, binding = self.snapshot.model_binding(
                purpose, self.context.answer_method, selected_model
            )
            policy_binding = next(
                item
                for item in self.snapshot.policy_bindings(
                    self.context.answer_method,
                    self.context.answer_model_entry_id,
                )
                if item.purpose == purpose
            )
            destination = self.models.destination(connection)
        except _MODEL_UNAVAILABLE:
            raise NetworkPolicyError("purpose_model_unavailable", 503) from None
        trusted = self.trusted_sources(purpose, evidence)
        if len(trusted.analytics_summaries) > 1:
            raise NetworkPolicyError("egress_source_denied")
        deadline = datetime.now(UTC) + timedelta(seconds=binding.timeout_seconds)
        if self.task_deadline is not None:
            deadline = min(deadline, self.task_deadline)

        def source_authorizations(call: EgressCallV1) -> tuple[SourceAuthorizationV1, ...]:
            current = self.trusted_sources(purpose, evidence)
            if (
                current.input_sources != trusted.input_sources
                or current.document_lineages != trusted.document_lineages
                or current.attachment_bindings != trusted.attachment_bindings
                or current.analytics_summaries != trusted.analytics_summaries
                or current.synthetic_planning_inputs != trusted.synthetic_planning_inputs
                or current.synthetic_sources != trusted.synthetic_sources
                or current.business_planning_permits != trusted.business_planning_permits
                or current.business_sources != trusted.business_sources
                or current.skill_sources != trusted.skill_sources
            ):
                raise NetworkPolicyError("source_version_changed", 409)
            return self.sources.source_authorizations(
                call,
                document_lineages=current.document_lineages,
                attachment_bindings=current.attachment_bindings,
                conversation_sources=current.conversation_sources,
                synthetic_sources=current.synthetic_sources,
                **(
                    {"business_sources": current.business_sources}
                    if current.business_sources
                    else {}
                ),
                **({"skill_sources": current.skill_sources} if current.skill_sources else {}),
            )

        def authorize(prompt: str) -> None:
            from app.domain.observability.sink import require_recording_available

            require_recording_available()
            # Destination and source reads recur even after DNS resolution.
            # The adapter separately reserves output + safety against this
            # context window using the actual generate/complete call budget.
            call = EgressCallV1(
                call_id=uuid4().hex,
                context=self.context,
                binding=policy_binding,
                input_sources=trusted.input_sources,
                input_text=SecretStr(prompt),
                input_tokens=estimate_messages_tokens([prompt]),
                max_input_tokens=model.capabilities.context_tokens,
                max_input_bytes=5_242_880,
                deadline=deadline,
                analytics_summary=(
                    AnalyticsSummaryPermitV1(
                        summary=trusted.analytics_summaries[0],
                        context=self.context,
                        binding=policy_binding,
                    )
                    if trusted.analytics_summaries
                    else None
                ),
                synthetic_planning=(
                    SyntheticPlanningPermitV1(
                        input=trusted.synthetic_planning_inputs[0],
                        context=self.context,
                        binding=policy_binding,
                    )
                    if trusted.synthetic_planning_inputs
                    else None
                ),
                business_planning=(
                    trusted.business_planning_permits[0]
                    if trusted.business_planning_permits
                    else None
                ),
                skill_packages=(
                    SkillPackagePermitV1(
                        sources=trusted.skill_sources, context=self.context, binding=policy_binding
                    )
                    if trusted.skill_sources
                    else None
                ),
            )
            try:
                self.network.authorize_call(call, source_authorizations=source_authorizations)
            except NetworkPolicyError as exc:
                logger.info(
                    "model authorization request_id=%s purpose=%s sources=%s outcome=%s",
                    self.context.request_id,
                    purpose,
                    len(trusted.input_sources),
                    exc.code,
                )
                raise

        def secret() -> str | None:
            try:
                return self.models.secret(self.snapshot, connection)
            except _MODEL_UNAVAILABLE:
                raise NetworkPolicyError("purpose_model_unavailable", 503) from None

        client = self.client or GovernedHttpClient(request_id=self.context.request_id)
        if purpose == "ocr":
            from app.infrastructure.ocr.model_access_engine import PublishedGlmOcrEngine

            # A parser handles one raw file at a time. Do not choose a file
            # from a chat prompt, an evidence snippet or multiple input roots.
            if len(trusted.input_sources) != 1 or trusted.input_sources[0].kind not in {
                "document",
                "attachment",
            }:
                raise NetworkPolicyError("egress_source_denied")

            def authorize_image(image: OcrImageInput) -> None:
                from app.domain.observability.sink import require_recording_available

                require_recording_available()
                call = EgressCallV1(
                    call_id=uuid4().hex,
                    context=self.context,
                    binding=policy_binding,
                    input_sources=trusted.input_sources,
                    input_text=SecretStr(""),
                    input_tokens=0,
                    max_input_tokens=1,
                    max_input_bytes=MAX_EGRESS_WIRE_BYTES,
                    deadline=deadline,
                    media=OcrPageMediaV1(
                        source=image.source,
                        source_byte_size=image.source_byte_size,
                        page_number=image.page_number,
                        media_type=image.media_type,
                        image_hash=image.image_hash,
                        image_byte_size=len(image.image),
                        width=image.width,
                        height=image.height,
                        wire_bytes=image.wire_bytes,
                    ),
                )
                self.network.authorize_call(call, source_authorizations=source_authorizations)

            return PublishedGlmOcrEngine(
                connection,
                model,
                binding,
                destination,
                source=trusted.input_sources[0],
                secret=secret,
                authorize=authorize_image,
                client=client,
                deadline=deadline,
            )

        if purpose == "document_rerank":
            return PublishedReranker(
                connection,
                model,
                binding,
                destination,
                secret=secret,
                authorize=authorize,
                client=client,
                deadline=deadline,
            )
        if purpose == "answer" and self.reasoning_effort is not None:
            from app.domain.model_access.reasoning import validate_reasoning

            try:
                validate_reasoning(connection.provider_key, model.model_id, self.reasoning_effort)
            except ValueError:
                raise NetworkPolicyError("model_reasoning_unsupported", 422) from None
            model = model.model_copy(update={"reasoning_effort": self.reasoning_effort})
        adapter = PublishedEmbeddingProvider if purpose == "embedding" else PublishedModelGenerator
        return adapter(
            connection,
            model,
            binding,
            destination,
            secret=secret,
            authorize=authorize,
            client=client,
        )
