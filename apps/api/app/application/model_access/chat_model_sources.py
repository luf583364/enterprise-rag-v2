"""Model input provenance from the single owned history read and Evidence handoff."""

from collections.abc import Callable, Iterable
from hashlib import sha256
import logging
from threading import Lock
from typing import TypeVar

from pydantic import BaseModel, Field, ValidationError

from app.application.query_routing.attachment_followup import (
    delivered_output_view,
    typed_output_target,
)
from app.application.model_access.model_evidence_scope import current_model_evidence, ModelEvidence
from app.application.analysis.analytics_summary_scope import current_analytics_summary
from app.domain.agent_run.evidence_v2 import GovernedEvidenceBundleV2
from app.domain.agent_run.answer_view_model import KeyFindingsBlockV1
from app.application.model_access.model_request_runtime import ModelCallSources
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.access.network_source_service import NetworkSourceService
from app.application.conversation.server_memory_service import PreparedServerMemory
from app.domain.context.session_store import StoredConversationMessage
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.context.query_plan import HistorySelectionUnavailable, QueryPlan
from app.domain.context.resolver import (
    _condition_edit,
    _replacement_query,
    has_independent_subject_after_cue,
    previous_output_kind,
    references_previous_output,
    resolve_context,
)
from app.domain.query_routing.intent_taxonomy import requests_requirement_explanation
from app.domain.query_routing.order_grade import ORDER_GRADE_REFERENCE, is_order_grade_request
from app.domain.db.slots import extract_order_identifiers
from app.domain.context.temporary_attachment_scope import TemporaryAttachmentManifestBindingV1
from app.domain.model_access.contracts import ModelAccessDTO
from app.domain.network_policy.contracts import (
    ResolvedNetworkContextV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
)
from app.domain.retrieval.evidence import EvidencePack
from app.domain.skill_runtime.office import OfficeSkillInvocationV1
from app.schemas.chat import ChatTurn
from app.schemas.events import AgentFilesEvent, TableEvent


NETWORK_MESSAGE_SOURCES_KEY = "_network_model_sources"
logger = logging.getLogger(__name__)


class StoredModelSourcesV1(ModelAccessDTO):
    schema_version: str = Field(
        default="stored-model-sources.v1", pattern=r"^stored-model-sources\.v1$"
    )
    context: ResolvedNetworkContextV1
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    sources: ModelCallSources


def message_source(message: StoredConversationMessage) -> SourceVersionRefV1:
    return SourceVersionRefV1(
        kind="conversation_turn",
        source_id=message.message_id,
        version="conversation-message.v1",
        content_hash=sha256(message.content.encode()).hexdigest(),
    )


_Source = TypeVar("_Source", bound=BaseModel)


def _unique_sources(items: Iterable[_Source]) -> tuple[_Source, ...]:
    return tuple({item.model_dump_json(): item for item in items}.values())


def _merge(*groups: ModelCallSources) -> ModelCallSources:
    values = {}
    for name in ModelCallSources.model_fields:
        values[name] = _unique_sources(item for group in groups for item in getattr(group, name))
    return ModelCallSources(**values)


def _generated_files(raw, session_id: str) -> AgentFilesEvent:
    try:
        event = AgentFilesEvent.model_validate(raw)
    except ValidationError:
        raise NetworkPolicyError("source_lineage_unresolved") from None
    if event.session_id != session_id:
        raise NetworkPolicyError("network_context_changed", 409)
    return event


class ChatModelSources:
    def __init__(
        self,
        context: ResolvedNetworkContextV1,
        prepared: PreparedServerMemory,
        sources: NetworkSourceService,
        *,
        require_owned: Callable[[], None],
        attachments: tuple[TemporaryAttachmentManifestBindingV1, ...] = (),
        query_envelope_hash: str | None = None,
        summary_egress_enabled: bool = False,
        order_grade_enabled: bool = False,
    ):
        if prepared.mode != "primary" or prepared.user_message is None:
            raise NetworkPolicyError("network_context_required", 409)
        user = prepared.user_message
        if (
            user.role != "user"
            or user.delivery_status != "pending"
            or user.content != prepared.request.message
            or prepared.request.session_id != context.conversation_session_id
            or user.ordinal != prepared.user_revision
            or not prepared.correlation_id
            or user.idempotency_key != f"turn:{prepared.correlation_id}:user"
        ):
            raise NetworkPolicyError("network_context_required", 409)
        self.context, self.sources, self.require_owned = context, sources, require_owned
        self._current_query = prepared.request.message
        self._inherited_attachments = bool(prepared.inherited_attachment_refs)
        self.instruction_sources: Callable | None = None
        self.query_plan_override: QueryPlan | None = None
        self._attachment_bindings = attachments
        self._query_envelope_hash = query_envelope_hash
        self._summary_egress_enabled = summary_egress_enabled
        self.office = prepared.request.skill_selection is not None
        self._office_selection = prepared.request.skill_selection
        if self.office and prepared.request.requested_analysis_output_ref is not None:
            # A verified report is not automatically an approved cloud summary.
            # Until its full historical lineage has a supported egress permit,
            # never relabel its database/document inputs as a user message.
            raise NetworkPolicyError("skill_analysis_egress_unavailable", 409)
        self._lock = Lock()
        saved_by_message = {}
        excluded_summaries = set()
        history_start = 0
        history_messages = (
            ()
            if self.office or prepared.request.instruction_skill_selection
            else prepared.history_messages
        )
        self._order_grade_turn = (
            order_grade_enabled
            and context.answer_method != "web_search"
            and not (
                attachments
                or prepared.request.kb_id
                or prepared.request.collection_name
                or prepared.request.resource_ids
                or prepared.request.resource_scope_mode == "scoped"
                or prepared.request.requested_analysis_output_ref
                or prepared.request.instruction_skill_selection
                or prepared.request.clarification_resume
                or prepared.request.workspace_mode == "knowledge"
                or self.office
            )
            and is_order_grade_request(self._current_query, history_messages)
        )
        if self._order_grade_turn:
            # The selected object comes from an owned user turn, never from generated rows.
            history_messages = (
                ()
                if extract_order_identifiers(self._current_query)
                else tuple(
                    item
                    for item in history_messages
                    if item.role == "user" and item.content.strip()
                )[-1:]
            )
        for index, message in enumerate(history_messages):
            if message.role != "assistant":
                continue
            source = message_source(message)
            try:
                saved = StoredModelSourcesV1.model_validate(
                    (message.structured_result or {}).get(NETWORK_MESSAGE_SOURCES_KEY)
                )
            except ValidationError:
                history_start = index + 1
                continue
            old = saved.context
            if any(item.kind == "skill_package" for item in saved.sources.input_sources):
                # A previous package permit is never a current-turn authorization.
                history_start = index + 1
                continue
            if (
                saved.content_hash != source.content_hash
                or old.conversation_session_id != context.conversation_session_id
                or old.actor_id != context.actor_id
                or old.workspace_id != context.workspace_id
                or old.data_profile_version != context.data_profile_version
            ):
                raise NetworkPolicyError("network_context_changed", 409)
            if (
                old.network_binding_revision != context.network_binding_revision
                or old.recipient_set_hash != context.recipient_set_hash
            ):
                history_start = index + 1
                continue
            saved_by_message[message.message_id] = saved
            if any(item.kind == "analytics_summary" for item in saved.sources.input_sources):
                excluded_summaries.add(message.message_id)
        # An explicit file analysis is self-contained. Reusing prior chat turns
        # here can add unrelated old-file provenance to the new model call.
        history = (
            ()
            if (attachments and not self._inherited_attachments) or self.office
            else tuple(
                message
                for message in history_messages[history_start:]
                if message.message_id not in excluded_summaries
            )
        )
        relative = references_previous_output(self._current_query)
        may_transform = not (
            (prepared.request.attachment_refs and not self._inherited_attachments)
            or prepared.request.kb_id
            or prepared.request.collection_name
            or prepared.request.resource_ids
            or prepared.request.resource_scope_mode in {"scoped", "all_authorized"}
            or prepared.request.workspace_mode == "business"
        )
        kind = previous_output_kind(self._current_query) if relative and may_transform else None
        completed = tuple(
            (i, message)
            for i, message in enumerate(history)
            if message.role == "assistant" and message.delivery_status == "complete"
        )
        target = None
        target_view = None
        self.latest_generated_files: AgentFilesEvent | None = None
        if kind is not None:
            # Attachment recovery occurs before the network history closure.
            # Never substitute a different object if that exact output is excluded.
            try:
                typed = typed_output_target(history_messages, kind)
            except ValidationError:
                raise NetworkPolicyError("source_lineage_unresolved") from None
            if typed is not None:
                message, delivery = typed
                target = next((pair for pair in completed if pair[1] is message), None)
                if target is None:
                    history = tuple(item for item in history if item.role == "user")
                    completed = ()
                elif isinstance(delivery, AgentFilesEvent):
                    if delivery.session_id != context.conversation_session_id:
                        raise NetworkPolicyError("network_context_changed", 409)
                    self.latest_generated_files = delivery
                else:
                    target_view = delivery
        elif may_transform:
            for i, message in reversed(completed):
                files = (message.structured_result or {}).get("agent_files")
                if files is not None:
                    self.latest_generated_files = _generated_files(
                        files, context.conversation_session_id
                    )
                elif relative:
                    target_view = delivered_output_view(message)
                else:
                    continue  # Non-explicit follow-ups keep legacy generated-file discovery.
                target = (i, message) if relative else None
                break
        if relative:
            # Legacy prose can still be visible without becoming a typed target.
            fallback = next(
                (
                    pair
                    for pair in reversed(completed)
                    if kind != "analysis"
                    or (pair[1].structured_result or {}).get("agent_files") is None
                ),
                None,
            )
            anchor = target or fallback
            if anchor is not None:
                # Reuse the validated source closure of the answer being transformed.
                # Later messages may add constraints even when their turn failed.
                target_index, anchor_message = anchor
                dependencies = {
                    source.source_id
                    for source in saved_by_message[anchor_message.message_id].sources.input_sources
                    if source.kind == "conversation_turn"
                }
                history = tuple(
                    message
                    for i, message in enumerate(history)
                    if i == target_index
                    or message.message_id in dependencies
                    or (i > target_index and (kind is None or message.role == "user"))
                )
            elif kind == "analysis":
                history = tuple(message for message in history if message.role == "user")
        self.safe_history = [ChatTurn(role=item.role, content=item.content) for item in history]
        self._transformation_target_turn = next(
            (
                turn
                for message, turn in zip(history, self.safe_history, strict=True)
                if target is not None and message is target[1]
            ),
            None,
        )
        messages = (*history, prepared.user_message)
        roots, facts, inherited = [], [], []
        for message in messages:
            if (
                message.session_id != context.conversation_session_id
                or message.actor_id != context.actor_id
            ):
                raise NetworkPolicyError("source_not_readable")
            source = message_source(message)
            parents = ()
            if message.role == "assistant":
                saved = saved_by_message[message.message_id]
                parents = saved.sources.input_sources
                inherited.append(saved.sources)
            roots.append(source)
            facts.append(
                SourceAuthorizationV1(
                    source=source,
                    in_request_scope=True,
                    currently_readable=True,
                    lineage_resolved=True,
                    parents=parents,
                )
            )
        self.base = _merge(
            ModelCallSources(
                input_sources=tuple(roots),
                conversation_sources=tuple(facts),
            ),
            *inherited,
        )
        user_roots = tuple(
            message_source(message) for message in messages if message.role == "user"
        )
        self._user_history_sources = ModelCallSources(
            input_sources=user_roots,
            conversation_sources=tuple(fact for fact in facts if fact.source in user_roots),
        )
        # Keep only displayed excerpts and retain repeats. The target's full
        # answer supplies audience and qualifications; excerpts are not Evidence.
        findings = tuple(
            item
            for block in (target_view.blocks if target_view is not None else ())
            if isinstance(block, KeyFindingsBlockV1)
            for item in block.items
            if target is not None and item.text in target[1].content
        )
        self._transformation_recommendations = tuple(
            item.text for item in findings if item.statement_kind == "recommendation"
        )
        self._transformation_source_findings = tuple(
            item.text for item in findings if item.statement_kind == "fact"
        )
        self.observed = self.base
        self.user_source = message_source(prepared.user_message)
        if self.office:
            if tuple(sorted(prepared.request.attachment_refs)) != tuple(
                sorted(item.attachment_ref for item in attachments)
            ) or any(item.source_truncated for item in attachments):
                raise NetworkPolicyError("source_lineage_unresolved")
            roots = [self.user_source]
            for binding in attachments:
                roots.extend(
                    (
                        self.sources.attachment_source(binding),
                        self.sources.original_attachment_source(
                            actor_id=context.actor_id,
                            session_id=context.conversation_session_id,
                            attachment_ref=binding.attachment_ref,
                        ),
                    )
                )
            self.base = self.observed = ModelCallSources(
                input_sources=tuple(roots),
                attachment_bindings=attachments,
                conversation_sources=self.base.conversation_sources,
            )

    @property
    def transformation_target_turn(self) -> ChatTurn | None:
        """Selected delivered output, only while the exact turn stays in owned history."""
        return next(
            (turn for turn in self.safe_history if turn is self._transformation_target_turn), None
        )

    @property
    def transformation_recommendations(self) -> tuple[str, ...]:
        """Displayed body excerpts from the selected answer, never source evidence."""
        return (
            self._transformation_recommendations
            if self.transformation_target_turn is not None
            else ()
        )

    @property
    def transformation_source_findings(self) -> tuple[str, ...]:
        """Displayed fact excerpts, not action classifications or new evidence."""
        return (
            self._transformation_source_findings
            if self.transformation_target_turn is not None
            else ()
        )

    def require_office_inputs(self, invocation: OfficeSkillInvocationV1) -> None:
        """Bind every Agent input to this request's immutable source closure."""
        self.require_owned()
        if not self.office:
            raise NetworkPolicyError("network_context_required", 409)
        selection = self._office_selection
        workbook_plan = invocation.workbook_plan
        if (
            invocation.pin != selection.pin
            or invocation.title != selection.title
            or invocation.output_format != selection.output_format
            or workbook_plan != selection.workbook_plan
        ):
            raise NetworkPolicyError("source_version_changed", 409)
        bindings = {item.attachment_ref: item for item in self._attachment_bindings}
        workbook_inputs = (
            {item.source_id: item for item in workbook_plan.inputs} if workbook_plan else {}
        )
        if workbook_plan and set(workbook_inputs) != set(bindings):
            raise NetworkPolicyError("source_lineage_unresolved")
        seen = set()
        seen_current_text = False
        for source in invocation.sources:
            if (
                source.actor_id != self.context.actor_id
                or source.session_id != self.context.conversation_session_id
            ):
                raise NetworkPolicyError("source_not_readable")
            if source.source_kind == "verified_analysis":
                raise NetworkPolicyError("skill_analysis_egress_unavailable", 409)
            if source.source_kind == "owned_text":
                if (
                    seen_current_text
                    or source.text != self._current_query
                    or source.text_sha256 != self.user_source.content_hash
                    or source.content_sha256 != self.user_source.content_hash
                ):
                    raise NetworkPolicyError("source_version_changed", 409)
                seen_current_text = True
            elif source.source_kind == "owned_attachment":
                binding = bindings.get(source.attachment_ref)
                original = self.sources.original_attachment_source(
                    actor_id=self.context.actor_id,
                    session_id=self.context.conversation_session_id,
                    attachment_ref=source.attachment_ref,
                )
                if (
                    binding is None
                    or source.attachment_ref in seen
                    or original.content_hash != source.content_sha256
                    or original not in self.base.input_sources
                ):
                    raise NetworkPolicyError("source_version_changed", 409)
                if workbook_plan:
                    from app.infrastructure.office_workbook_execution import project_workbook_source

                    read_original = self.sources.read_attachment_original
                    if read_original is None:
                        raise NetworkPolicyError("source_not_readable")
                    try:
                        record, data = read_original(
                            source.attachment_ref,
                            self.context.actor_id,
                            self.context.conversation_session_id,
                        )
                        if (
                            record.attachment_ref != source.attachment_ref
                            or record.actor_id != self.context.actor_id
                            or record.session_id != self.context.conversation_session_id
                            or record.size_bytes != len(data)
                            or sha256(data).hexdigest() != original.content_hash
                            or source.source_id != source.attachment_ref
                            or source.source_version != record.created_at
                            or source.locator != f"attachment:{source.attachment_ref}"
                        ):
                            raise NetworkPolicyError("source_version_changed", 409)
                        projected = project_workbook_source(
                            data,
                            source_ref=source.source_id,
                            selection=workbook_inputs[source.source_id],
                        )
                    except (ChatAttachmentNotFound, OSError, ValueError):
                        raise NetworkPolicyError("source_version_changed", 409) from None
                    if (
                        source.text != projected
                        or source.text_sha256 != sha256(projected.encode()).hexdigest()
                    ):
                        raise NetworkPolicyError("source_version_changed", 409)
                elif binding.content_hash != source.text_sha256:
                    raise NetworkPolicyError("source_version_changed", 409)
                seen.add(source.attachment_ref)
            else:
                raise NetworkPolicyError("source_lineage_unresolved")
        if seen != set(bindings) or not invocation.sources:
            raise NetworkPolicyError("source_lineage_unresolved")

    def bind_agent_attachment(self, attachment_ref: str) -> None:
        """Carry the owned manifest provenance into subsequent tool-turn inputs."""
        self.require_owned()
        binding = next(
            (b for b in self._attachment_bindings if b.attachment_ref == attachment_ref), None
        )
        if binding is None or binding.source_truncated:
            raise NetworkPolicyError("source_lineage_unresolved")
        selected = ModelCallSources(
            input_sources=(self.sources.attachment_source(binding),),
            attachment_bindings=(binding,),
        )
        with self._lock:
            self.base = _merge(self.base, selected)
            self.observed = _merge(self.observed, selected)

    def select_history(
        self,
        rewriter: object | None,
        prepare_subject_reply: Callable[[], QueryPlan | None] | None = None,
    ) -> list[ChatTurn]:
        """Select prompt text and its source closure together, before routing."""
        if self.office:
            return []
        if self._order_grade_turn and prepare_subject_reply is None:
            self.require_owned()
            self.query_plan_override = QueryPlan(
                raw_query=self._current_query,
                action="pass_through",
                relation_type="standalone",
                history_scope="none",
                rule_hit=ORDER_GRADE_REFERENCE,
            )
            return self.safe_history
        planner = getattr(rewriter, "requires_history", None)
        independent_subject = has_independent_subject_after_cue(self._current_query)
        if (
            prepare_subject_reply is None
            and not independent_subject
            and (not self.safe_history or not callable(planner))
        ):
            return self.safe_history
        previous = self.base
        current = ModelCallSources(
            input_sources=(self.user_source,),
            conversation_sources=tuple(
                fact for fact in previous.conversation_sources if fact.source == self.user_source
            ),
        )
        # This serial preflight sees only the current owned user message. The
        # normal model adapter still checks identity, destination and admission.
        self.base = self.observed = current
        try:
            self.query_plan_override = prepare_subject_reply() if prepare_subject_reply else None
            needs_history = (
                False
                if self.query_plan_override is not None or not self.safe_history
                else True
                if self._inherited_attachments
                else False
                if independent_subject
                else planner(self._current_query)
                if callable(planner)
                else True
            )
        finally:
            self.base = self.observed = previous
        if type(needs_history) is not bool:
            logger.info(
                "chat history selection request_id=%s outcome=unavailable", self.context.request_id
            )
            raise HistorySelectionUnavailable()
        standalone = not needs_history
        if standalone:
            self.safe_history = []
            self.latest_generated_files = None
            self._transformation_recommendations = ()
            self._transformation_source_findings = ()
            self.base = self.observed = current
        elif (
            not self._inherited_attachments
            and not references_previous_output(self._current_query)
            and (
                requests_requirement_explanation(self._current_query)
                or (
                    (
                        _condition_edit(self._current_query, None)[0]
                        or _replacement_query(self._current_query, None)[0]
                    )
                    and resolve_context(self._current_query, self.safe_history).inherited_context
                    is not None
                )
            )
        ):
            # Task edits need user conditions, not prior answer facts and their restricted sources.
            self.safe_history = [turn for turn in self.safe_history if turn.role == "user"]
            self.latest_generated_files = None
            self._transformation_recommendations = ()
            self._transformation_source_findings = ()
            self.base = self.observed = self._user_history_sources
        logger.info(
            "chat history selection request_id=%s outcome=%s history_turns=%s",
            self.context.request_id,
            "pending_subject"
            if self.query_plan_override is not None
            else "standalone"
            if standalone
            else "retained_dependent",
            len(self.safe_history),
        )
        return self.safe_history

    def _evidence(
        self, pack: EvidencePack | None, bundle: ModelEvidence | None
    ) -> ModelCallSources:
        roots, facts, lineages, bindings = [], [], [], []
        runtime = (
            bundle.runtime_lineage_ref
            if isinstance(bundle, GovernedEvidenceBundleV2)
            else bundle.runtime_ref
            if bundle is not None
            else None
        )
        if isinstance(bundle, GovernedEvidenceBundleV2):
            GovernedEvidenceBundleV2.model_validate(bundle.model_dump())
            # V2 has scoped profile/binding refs, not the V1 global version fields.
            # Bind it to the exact ingress whose network versions were checked.
            if (
                self._query_envelope_hash is None
                or bundle.request_ref.query_envelope_hash != self._query_envelope_hash
                or bundle.scope_grant_ref.authorization_revision
                != self.context.authorization_revision
            ):
                raise NetworkPolicyError("network_context_changed", 409)
        if bundle is not None and (
            bundle.request_ref.request_id != self.context.request_id
            or bundle.request_ref.actor_id != self.context.actor_id
            or runtime.release_id != self.context.release_id
            or not isinstance(bundle, GovernedEvidenceBundleV2)
            and (
                runtime.runtime_data_profile_version != self.context.data_profile_version
                or runtime.source_binding_version != self.context.source_binding_version
            )
        ):
            raise NetworkPolicyError("network_context_changed", 409)
        if pack is not None:
            for item in pack.items:
                if item.knowledge_base_lineage is None:
                    raise NetworkPolicyError("source_lineage_unresolved")
                lineages.append(item.knowledge_base_lineage)
        for item in bundle.items if bundle is not None else ():
            content = item.candidate.content
            if content.content_kind == "document_support":
                if content.knowledge_base_lineage is None:
                    raise NetworkPolicyError("source_lineage_unresolved")
                lineages.append(content.knowledge_base_lineage)
            elif content.content_kind in {
                "attachment_chunk_support",
                "attachment_retrieved_chunk_support",
            }:
                binding = next(
                    (
                        entry
                        for entry in self._attachment_bindings
                        if entry.attachment_ref == content.attachment_ref
                        and entry.content_hash == content.source_content_hash
                        and entry.manifest_hash == content.manifest_hash
                    ),
                    None,
                )
                if binding is None:
                    raise NetworkPolicyError("source_lineage_unresolved")
                bindings.append(binding)
                roots.append(self.sources.attachment_source(binding))
            elif content.content_kind in {
                "business_record",
                "metric_observation",
                "analytics_observation",
            }:
                source = SourceVersionRefV1(
                    kind="database_record",
                    source_id=item.evidence_id,
                    version=runtime.release_id,
                    content_hash=sha256(content.model_dump_json().encode()).hexdigest(),
                )
                roots.append(source)
                facts.append(
                    SourceAuthorizationV1(
                        source=source,
                        in_request_scope=True,
                        currently_readable=True,
                        lineage_resolved=True,
                    )
                )
            else:
                raise NetworkPolicyError("source_lineage_unresolved")
        for lineage in lineages:
            roots.append(self.sources.document_source(lineage, actor_id=self.context.actor_id))
        if not roots:
            return self.base
        return _merge(
            self.base,
            ModelCallSources(
                # Limits count distinct sources, not the chunks supported by each source.
                input_sources=_unique_sources(roots),
                document_lineages=_unique_sources(lineages),
                attachment_bindings=_unique_sources(bindings),
                conversation_sources=_unique_sources(facts),
            ),
        )

    def observe_bundle(self, bundle: ModelEvidence) -> None:
        if self.office:
            return
        selected = self._evidence(None, bundle)
        with self._lock:
            self.observed = _merge(self.observed, selected)

    def for_model(self, purpose: str, evidence: EvidencePack | None) -> ModelCallSources:
        self.require_owned()
        if self.instruction_sources is not None and purpose == "answer":
            if evidence is not None and evidence.items:
                raise NetworkPolicyError("egress_source_denied")
            facts = self.instruction_sources()
            selected = ModelCallSources(
                input_sources=(self.user_source, *(item.source for item in facts)),
                skill_sources=facts,
                conversation_sources=tuple(
                    item
                    for item in self.base.conversation_sources
                    if item.source == self.user_source
                ),
            )
            with self._lock:
                self.observed = _merge(self.observed, selected)
            return selected
        if self.office:
            if purpose != "answer" or evidence is not None:
                raise NetworkPolicyError("egress_source_denied")
            # Agent outputs and tool transcripts inherit this complete closure;
            # unrelated ambient Evidence cannot add or replace its parents.
            return self.base
        scoped = current_analytics_summary()
        if scoped is not None and self.context.answer_method == "cloud":
            snapshot, summary = scoped.snapshot, scoped.summary
            if (
                not self._summary_egress_enabled
                or purpose != "answer"
                or evidence is not None
                or snapshot.request_ref.request_id != self.context.request_id
                or snapshot.request_ref.actor_id != self.context.actor_id
                or snapshot.runtime_lineage_ref.release_id != self.context.release_id
                or summary.query_envelope_hash != self._query_envelope_hash
                or snapshot.scope_grant_ref.authorization_revision
                != self.context.authorization_revision
            ):
                raise NetworkPolicyError("egress_source_denied")
            selected = ModelCallSources(
                input_sources=(self.user_source, summary.source),
                conversation_sources=(
                    *(
                        fact
                        for fact in self.base.conversation_sources
                        if fact.source == self.user_source
                    ),
                    SourceAuthorizationV1(
                        source=summary.source,
                        in_request_scope=True,
                        currently_readable=True,
                        lineage_resolved=True,
                    ),
                ),
                analytics_summaries=(summary,),
            )
            with self._lock:
                self.observed = _merge(self.observed, selected)
            return selected
        bundle = current_model_evidence()
        if scoped is not None:
            bundle = scoped.snapshot.analysis_input.evidence
        if purpose in {"knowledge_base_rerank", "knowledge_base_profile"}:
            raise NetworkPolicyError("source_lineage_unresolved")
        selected = self._evidence(evidence, bundle)
        with self._lock:
            self.observed = _merge(self.observed, selected)
        return selected

    def observe_event(self, event) -> None:
        # Only typed source metadata establishes a database origin. An older
        # table without provenance stays unresolved when reused as model input.
        if isinstance(event, TableEvent):
            content_hash = sha256(event.model_dump_json().encode()).hexdigest()
            source = SourceVersionRefV1(
                kind="database_record" if event.source is not None else "conversation_turn",
                source_id=f"table:{content_hash}",
                version=self.context.release_id,
                content_hash=content_hash,
            )
            fact = SourceAuthorizationV1(
                source=source,
                in_request_scope=True,
                currently_readable=True,
                lineage_resolved=event.source is not None,
            )
            with self._lock:
                self.observed = _merge(
                    self.observed,
                    ModelCallSources(
                        input_sources=(source,),
                        conversation_sources=(fact,),
                    ),
                )

    def completed_sources(self, content: str) -> dict:
        self.require_owned()
        return StoredModelSourcesV1(
            context=self.context,
            content_hash=sha256(content.encode()).hexdigest(),
            sources=self.observed,
        ).model_dump(mode="json")
