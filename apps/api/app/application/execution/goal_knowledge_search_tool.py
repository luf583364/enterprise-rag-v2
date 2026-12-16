"""Request-bound Goal adapter over the existing governed knowledge retrieval capability."""

from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
import logging
from typing import Protocol

import anyio

from app.application.execution.agent_tools import KnowledgeSearchTool
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import (
    GoalDocumentAuthorizationDecisionV2,
    require_document_scope_derivation,
)
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.access.knowledge_base_access_guard import KnowledgeBaseRealtimeAccessDenied
from app.application.evidence.knowledge_base_evidence_membership import (
    KnowledgeBaseEvidenceMembershipDenied,
)
from app.application.execution.multi_goal_execution_context import (
    BoundGoalDependency,
    GoalNodeInvocation,
    GoalToolBinding,
    GoalToolExecutionContext,
)
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.execution.tool_payload_adapters import (
    evidence_pack_to_multi_kb_document_excerpts,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.resolver import GoalDocumentBindingV1
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.execution_result import (
    DocumentCatalogItemV1,
    DocumentCatalogPayloadV1,
    DocumentExcerptsPayload,
)
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.evidence.document_content_policy import allows_undated_content
from app.domain.knowledge_base.snapshots import AuthorizedDocumentIdentityV1
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1
from app.domain.retrieval.snapshot_validation import SnapshotEvidenceMismatch
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
    SourceBindingVersionedScopeRegistryProvider,
    source_binding_version,
)
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1, KnowledgeSkillSourceV1


_KNOWLEDGE_DENIALS = (
    KnowledgeBaseRealtimeAccessDenied,
    KnowledgeBaseSnapshotError,
    SnapshotEvidenceMismatch,
    KnowledgeBaseEvidenceMembershipDenied,
)


def _knowledge_denial(error: Exception, request_id: str, node_id: str) -> ExecutionScopeViolation:
    # Nested failures can contain provider payloads. Only log a typed, allowlisted cause.
    while isinstance(error, ExceptionGroup):
        error = error.exceptions[0]
    if isinstance(
        error, (KnowledgeBaseRealtimeAccessDenied, KnowledgeBaseEvidenceMembershipDenied)
    ):
        reason = error.code
    elif isinstance(error, KnowledgeBaseSnapshotError) and error.code in {
        "KNOWLEDGE_BASE_DOCUMENT_SCOPE_CARDINALITY_UNSUPPORTED",
        "KNOWLEDGE_BASE_DOCUMENT_SCOPE_CONFLICT",
        "KNOWLEDGE_BASE_DOCUMENT_SCOPE_VIOLATION",
        "KNOWLEDGE_BASE_DOCUMENT_SCOPE_UNAVAILABLE",
        "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_MISMATCH",
    }:
        reason = error.code
    else:
        reason = (
            "snapshot_error"
            if isinstance(error, KnowledgeBaseSnapshotError)
            else (
                "lineage_mismatch"
                if isinstance(error, SnapshotEvidenceMismatch)
                else "scope_violation"
            )
        )
    logging.getLogger(__name__).warning(
        "knowledge execution denied request_id=%s node_id=%s reason=%s",
        request_id,
        node_id,
        reason,
    )
    return ExecutionScopeViolation("GOAL_KNOWLEDGE_ACCESS_OR_LINEAGE_INVALID")


class CatalogTopicReviewReader(Protocol):
    def active_topic_review_for_identity(
        self,
        identity: AuthorizedDocumentIdentityV1,
        ref: KnowledgeBaseSnapshotRef,
    ) -> tuple[DocumentTopicReviewV1, str] | None: ...


class GoalKnowledgeSearchTool:
    supports_goal_dependencies = False
    tool_name = "knowledge_search"
    capability_id = "knowledge_search"
    output_type = "document_excerpts.v1"
    output_classification = "confidential"
    connector_id = "goal-knowledge-search-tool"
    connector_version = "v1"

    def __init__(
        self,
        tool: KnowledgeSearchTool,
        *,
        snapshots: AuthorizedKnowledgeBaseSnapshotService,
        registry: ScopeRegistryProvider,
        clock: Callable[[], datetime] | None = None,
        topic_review_reader: CatalogTopicReviewReader | None = None,
        record_range_lookup_enabled: bool = False,
        content_topic_match_enabled: bool = False,
        adaptive_recovery_enabled: bool = False,
        result_binding_enabled: bool = False,
        product_registry=None,
        product_dependency_reader=None,
        relation_provider=None,
    ):
        self._tool, self._snapshots, self._registry = tool, snapshots, registry
        self._product_registry = product_registry
        self._product_dependency_reader = product_dependency_reader
        from app.domain.db.result_relations import APPROVED_RESULT_RELATIONS

        self._relation_provider = relation_provider or (lambda: APPROVED_RESULT_RELATIONS)
        self._product_context = None
        self._topic_review_reader = topic_review_reader
        self._clock = clock or (lambda: datetime.now(UTC))
        self._record_range_lookup_enabled = record_range_lookup_enabled
        self._content_topic_match_enabled = content_topic_match_enabled
        self.supports_serial_recovery = (
            adaptive_recovery_enabled and self.capability_id == "knowledge_search"
        )
        self.supports_goal_dependencies = (
            result_binding_enabled and self.capability_id == "knowledge_search"
        )
        self.dependency_input_types = (
            ("document_catalog.v1",) if self.supports_goal_dependencies else ()
        )
        if (
            self.supports_goal_dependencies
            and product_registry is not None
            and product_dependency_reader is not None
        ):
            self.dependency_input_types += ("business_records.v1",)
        self._record_nodes: set[str] = set()
        self._scopes: dict[str, GoalKnowledgeScopeV1] = {}
        self._periods: dict[str, tuple[date | None, date | None]] = {}
        self._required_subjects: dict[str, tuple[str, ...]] = {}
        self._membership_checks: dict[str, tuple[str, datetime]] = {}
        self._catalog_identities: dict[str, tuple[AuthorizedDocumentIdentityV1, ...]] = {}

    @property
    def result_relations(self):
        return (
            tuple(r for r in self._relation_provider() if r.target_capability == self.capability_id)
            if self._product_registry is not None
            else ()
        )

    async def bind_request(
        self, context: GoalToolExecutionContext, handoff: MultiGoalRouteHandoffV1
    ) -> GoalToolBinding:
        # The registered singleton is immutable; only the returned instance holds this request.
        bound = type(self)(
            self._tool,
            snapshots=self._snapshots,
            registry=self._registry,
            clock=self._clock,
            topic_review_reader=self._topic_review_reader,
            record_range_lookup_enabled=self._record_range_lookup_enabled,
            content_topic_match_enabled=self._content_topic_match_enabled,
            adaptive_recovery_enabled=self.supports_serial_recovery,
            result_binding_enabled=self.supports_goal_dependencies,
            product_registry=self._product_registry,
            product_dependency_reader=self._product_dependency_reader,
            relation_provider=self._relation_provider,
        )
        bound._product_context = (context, handoff)
        versions = await anyio.to_thread.run_sync(lambda: bound._bind(context, handoff))
        return GoalToolBinding(
            tool=bound,
            source_versions=versions,
            knowledge_scopes=tuple(bound._scopes.values()),
            membership_receipt_for=(
                bound.membership_receipt_for if self.output_type == "document_excerpts.v1" else None
            ),
            # The current knowledge tool uses the same
            # confidential descriptor as the legacy path.
            document_classification=self.output_classification,
            document_connector_id=self.connector_id,
            document_connector_version=self.connector_version,
        )

    def membership_receipt_for(self, result: GoalToolResultV1) -> GoalMembershipReceiptV1:
        checked = self._membership_checks.get(result.node_id)
        payload = result.typed_payload
        if checked is None or payload is None or result.status != "ok":
            raise ExecutionScopeViolation("GOAL_MEMBERSHIP_RECEIPT_MISSING")
        lineages = tuple(excerpt.knowledge_base_lineage for excerpt in payload.excerpts)
        if (
            any(lineage is None for lineage in lineages)
            or canonical_sha256([lineage.model_dump(mode="json") for lineage in lineages])
            != checked[0]
        ):
            raise ExecutionScopeViolation("GOAL_MEMBERSHIP_RECEIPT_MISMATCH")
        return GoalMembershipReceiptV1(
            node_id=result.node_id,
            result_hash=result.content_hash,
            lineages_hash=checked[0],
            verified_at=checked[1],
        )

    async def readmit_result(
        self,
        result: GoalToolResultV1,
        receipt: GoalMembershipReceiptV1,
    ) -> None:
        scope = self._scopes.get(result.node_id)
        payload = result.typed_payload
        if (
            scope is None
            or result.status != "ok"
            or self.capability_id != "knowledge_search"
            or not isinstance(payload, DocumentExcerptsPayload)
            or receipt.node_id != result.node_id
            or receipt.result_hash != result.content_hash
            or not result.started_at <= receipt.verified_at <= result.completed_at
            or result.source_versions
            != {f"kb:{ref.kb_id}": ref.ref_hash for ref in scope.snapshot.knowledge_bases}
        ):
            raise ExecutionScopeViolation("GOAL_READMISSION_BINDING_CHANGED")
        lineages = tuple(excerpt.knowledge_base_lineage for excerpt in payload.excerpts)
        if any(
            lineage is None for lineage in lineages
        ) or receipt.lineages_hash != canonical_sha256(
            [lineage.model_dump(mode="json") for lineage in lineages]
        ):
            raise ExecutionScopeViolation("GOAL_MEMBERSHIP_RECEIPT_MISMATCH")
        try:
            await self._tool.revalidate_retained_excerpts(scope, payload)
        except _KNOWLEDGE_DENIALS as exc:
            raise _knowledge_denial(exc, result.request_id, result.node_id) from exc
        self._membership_checks[result.node_id] = (receipt.lineages_hash, receipt.verified_at)
        logging.getLogger(__name__).info(
            "knowledge receipt readmitted request_id=%s node_id=%s result_hash=%s checked_at=%s",
            result.request_id,
            result.node_id,
            result.content_hash,
            self._clock().isoformat(),
        )

    def _bind(self, context: GoalToolExecutionContext, handoff: MultiGoalRouteHandoffV1):
        grant, actor = context.grant, handoff.envelope.actor_context
        nodes = [
            node for node in context.compilation.plan.nodes if node.tool_name == self.tool_name
        ]
        if not nodes:
            return {}
        for node in nodes:
            context.assert_node_authorized(node, at=self._clock())
        registry_context = ScopeRegistryContext(
            actor_id=actor.actor_id,
            role=actor.role,
            workspace_preference=grant.workspace,
            authorization_revision=actor.authorization_revision,
            auth_session_id=actor.auth_session_id,
            identity_version=actor.identity_version,
            primary_department_id=actor.primary_department_id,
        )
        if isinstance(self._registry, SourceBindingVersionedScopeRegistryProvider):
            registry = self._registry.snapshot_for_source_binding_version(
                grant.source_binding_version,
                registry_context,
            )
            version = self._registry.source_binding_version(registry)
        else:
            registry = self._registry.snapshot(registry_context)
            version = source_binding_version(registry)
        if version != grant.source_binding_version:
            raise ExecutionScopeViolation("GOAL_SOURCE_BINDING_CHANGED")
        if grant.document_scope_derivation is not None:
            if handoff.document_decision is None or handoff.document_decision.grant != grant:
                raise ExecutionScopeViolation("GOAL_DOCUMENT_DERIVATION_INVALID")
            try:
                require_document_scope_derivation(handoff.document_decision)
            except ValueError as exc:
                raise ExecutionScopeViolation("GOAL_DOCUMENT_DERIVATION_INVALID") from exc
        capture = self._snapshots.capture(
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            grant=grant,
            retrieval_target_ids=tuple(
                sorted({kb for node in nodes for kb in node.knowledge_base_ids})
            ),
            include_document_identities=True,
            **(
                {"allow_structured_business_lookup": True}
                if self._record_range_lookup_enabled
                else {}
            ),
        )
        result = {}
        if (derivation := grant.document_scope_derivation) is not None:
            try:
                derivation.require_current(
                    grant, capture.snapshot, capture.document_identities, at=self._clock()
                )
                current_sources = {
                    source.source_id: source for source in registry.enabled_sources("knowledge")
                }
                for pair in derivation.pairs:
                    source = current_sources.get(pair.source_id)
                    if (
                        source is None
                        or pair.identity.kb_id not in source.knowledge_base_ids
                        or "knowledge_text_search" not in source.capability_ids()
                        or (
                            source.document_ids
                            and pair.identity.document_id not in source.document_ids
                        )
                    ):
                        raise ValueError("document source pair changed")
            except ValueError as exc:
                raise ExecutionScopeViolation("GOAL_DOCUMENT_DERIVATION_INVALID") from exc
        multi_document = isinstance(handoff.document_decision, GoalDocumentAuthorizationDecisionV2)
        proofs = (
            {item.goal_id: item.binding for item in handoff.document_decision.document_bindings}
            if handoff.document_decision is not None and not multi_document
            else {}
        )
        subject_proofs: dict[str, list[GoalDocumentBindingV1]] = {}
        if multi_document:
            for item in handoff.document_decision.subject_bindings:
                subject_proofs.setdefault(item.goal_id, []).append(item.subject_binding.binding)
        goals = {goal.goal_id: goal for goal in context.route.goals}
        for node in nodes:
            scope = context.scope_for(node.node_id)
            instance = scope.goal_grant
            from app.domain.query_routing.scope_grant import has_goal_file_record_binding

            record_goal = has_goal_file_record_binding(instance.goal_type, instance)
            if record_goal:
                if not self._record_range_lookup_enabled:
                    raise ExecutionScopeViolation("GOAL_FILE_RECORD_LOOKUP_DISABLED")
                self._record_nodes.add(node.node_id)
            selected = tuple(
                ref
                for ref in capture.snapshot.knowledge_bases
                if ref.kb_id in instance.knowledge_base_ids
            )
            identities = [
                item
                for item in capture.document_identities
                if item.kb_id in instance.knowledge_base_ids
                and item.document_id in instance.document_ids
            ]
            if instance.document_ids:
                bound = (
                    subject_proofs.get(scope.goal_id, [])
                    if multi_document
                    else [proofs.get(scope.goal_id)]
                )
                pairs = {(proof.kb_id, proof.document_id) for proof in bound if proof is not None}
                if (
                    len(pairs) != len(bound)
                    or (not multi_document and len(identities) != 1)
                    or {kb for kb, _ in pairs} != set(instance.knowledge_base_ids)
                    or {doc for _, doc in pairs} != set(instance.document_ids)
                ):
                    raise ExecutionScopeViolation("GOAL_DOCUMENT_VERSION_CHANGED")
                by_pair = {(item.kb_id, item.document_id): item for item in identities}
                if len(by_pair) != len(identities) or any(
                    (identity := by_pair.get((proof.kb_id, proof.document_id))) is None
                    or any(
                        getattr(proof, field) != getattr(identity, field)
                        for field in (
                            "kb_id",
                            "release_id",
                            "document_id",
                            "revision_id",
                            "content_hash",
                        )
                    )
                    for proof in bound
                ):
                    raise ExecutionScopeViolation("GOAL_DOCUMENT_VERSION_CHANGED")
                identities = [by_pair[pair] for pair in sorted(pairs)]
            sources = []
            for ref in selected:
                docs = tuple(
                    sorted(item.document_id for item in identities if item.kb_id == ref.kb_id)
                )
                matches = [
                    source
                    for source in registry.enabled_sources("knowledge")
                    if source.source_id in instance.authorized_source_ids
                    and ref.kb_id in source.knowledge_base_ids
                    and "knowledge_text_search" in source.capability_ids()
                    and (
                        not docs or not source.document_ids or set(docs) <= set(source.document_ids)
                    )
                ]
                if len(matches) != 1:
                    raise ExecutionScopeViolation("GOAL_SOURCE_BINDING_AMBIGUOUS")
                if not docs and matches[0].document_ids:
                    docs = tuple(
                        sorted(
                            item.document_id
                            for item in capture.document_identities
                            if item.kb_id == ref.kb_id
                            and item.document_id in matches[0].document_ids
                        )
                    )
                    if not docs:
                        raise ExecutionScopeViolation("GOAL_SOURCE_DOCUMENTS_NOT_ACTIVE")
                sources.append(
                    KnowledgeSkillSourceV1(
                        source_id=matches[0].source_id, kb_id=ref.kb_id, document_ids=docs
                    )
                )
            narrow = GoalKnowledgeScopeV1(
                grant=grant,
                node_scope=scope,
                snapshot=capture.snapshot.model_copy(update={"knowledge_bases": selected}),
                sources=tuple(sources),
                auth_session_id=actor.auth_session_id,
                identity_version=actor.identity_version,
            )
            narrow.require_current(self._clock())
            # Current authorization is read even when a completed result will be reused.
            self._tool.revalidate_scope(narrow)
            self._scopes[node.node_id] = narrow
            if self.output_type == "document_catalog.v1" or self.supports_goal_dependencies:
                source_docs = {source.kb_id: source.document_ids for source in sources}
                catalog = tuple(
                    sorted(
                        (
                            item
                            for item in capture.document_identities
                            if item.kb_id in instance.knowledge_base_ids
                            and (
                                not source_docs[item.kb_id]
                                or item.document_id in source_docs[item.kb_id]
                            )
                        ),
                        key=lambda item: (item.kb_id, item.document_id),
                    )
                )
                if self.output_type == "document_catalog.v1" and len(catalog) > 1_000:
                    raise ExecutionScopeViolation("GOAL_DOCUMENT_CATALOG_TOO_LARGE")
                self._catalog_identities[node.node_id] = catalog
            time_scopes = {
                item.time_scope
                for item in goals[scope.goal_id].evidence_requirements
                if item.time_scope is not None
            }
            if len(time_scopes) > 1:
                raise ExecutionScopeViolation("GOAL_TIME_SCOPE_CONFLICT")
            period = (
                tuple(date.fromisoformat(value) for value in next(iter(time_scopes)).split("/"))
                if time_scopes
                else (None, None)
            )
            if record_goal:
                local = next(
                    item
                    for item in handoff.resolved.goal_resolutions
                    if handoff.goal_ids[item.candidate_id] == scope.goal_id
                )
                period = (
                    (local.time_scope.start, local.time_scope.end)
                    if local.time_scope
                    else (None, None)
                )
            if len(period) != 2 or (period[0] is not None and period[1] < period[0]):
                raise ExecutionScopeViolation("GOAL_TIME_SCOPE_INVALID")
            self._periods[node.node_id] = period
            goal = goals[scope.goal_id]
            if (
                not instance.document_ids
                and not instance.authorized_entity_ids
                and allows_undated_content(
                    goal,
                    query=handoff.packet.effective_query,
                    enabled=self._content_topic_match_enabled,
                )
            ):
                self._required_subjects[node.node_id] = tuple(
                    subject.display_label
                    for subject in goal.subjects
                    if subject.resolved_entity_ref is None
                    and len(subject.display_label.strip()) >= 2
                    and subject.display_label in handoff.packet.effective_query
                )
            result[scope.goal_id] = {f"kb:{ref.kb_id}": ref.ref_hash for ref in selected}
        return result

    def _dependency_documents(
        self, invocation: GoalNodeInvocation, dependencies: Mapping[str, BoundGoalDependency]
    ) -> dict[str, str]:
        scope = self._scopes[invocation.node_id]
        identities = set(self._catalog_identities[invocation.node_id])
        versions = {f"kb:{ref.kb_id}": ref.ref_hash for ref in scope.snapshot.knowledge_bases}
        selected: dict[str, str] = {}
        for dependency in dependencies.values():
            payload = dependency.typed_payload
            if not isinstance(payload, DocumentCatalogPayloadV1) or not payload.items:
                raise ValueError("DEPENDENCY_DOCUMENT_BINDING_INVALID")
            for item in payload.items:
                identity = item.identity
                if identity not in identities or dependency.source_versions.get(
                    f"kb:{identity.kb_id}"
                ) != versions.get(f"kb:{identity.kb_id}"):
                    raise ValueError("DEPENDENCY_DOCUMENT_BINDING_INVALID")
                previous = selected.setdefault(identity.kb_id, identity.document_id)
                if previous != identity.document_id:
                    raise ValueError("DEPENDENCY_DOCUMENT_CARDINALITY_UNSUPPORTED")
        return selected

    async def execute_goal(
        self,
        invocation: GoalNodeInvocation,
        dependencies: Mapping[str, BoundGoalDependency],
        cancellation: ExecutionCancellation,
    ) -> GoalToolResponseV1:
        scope = self._scopes.get(invocation.node_id)
        if scope is None or scope.node_scope != invocation.scope:
            raise ExecutionScopeViolation("GOAL_TOOL_REQUEST_BINDING_MISSING")
        if dependencies and not self.supports_goal_dependencies:
            return GoalToolResponseV1(
                status="failed", error_code="GOAL_RETRIEVAL_DEPENDENCY_UNSUPPORTED"
            )
        if cancellation.is_cancelled:
            return GoalToolResponseV1(status="failed", error_code="EXECUTION_CANCELLED")
        if invocation.retrieval_mode != "default" and not self.supports_serial_recovery:
            return GoalToolResponseV1(status="failed", error_code="GOAL_RECOVERY_MODE_UNSUPPORTED")
        options = {}
        if subjects := self._required_subjects.get(invocation.node_id):
            options["required_subjects"] = subjects
        if invocation.retrieval_mode == "serial_resources":
            options["serial_resources"] = True
            options["cancellation"] = cancellation
        product_identity = None
        if dependencies and any(
            d.typed_payload.payload_kind == "business_records.v1" for d in dependencies.values()
        ):
            if (
                self._product_registry is None
                or self._product_dependency_reader is None
                or self._product_context is None
            ):
                return GoalToolResponseV1(status="failed", error_code="PRODUCT_LINKAGE_DISABLED")
            from app.application.execution.product_result_binding import bound_order_grade

            context, handoff = self._product_context
            node = next(
                n for n in context.compilation.plan.nodes if n.node_id == invocation.node_id
            )
            try:
                grade = await anyio.to_thread.run_sync(
                    lambda: bound_order_grade(
                        context, handoff, node, dependencies, self._product_dependency_reader()
                    )
                )
                product_identity = self._product_registry.resolve_source_exact(grade)
            except ExecutionScopeViolation:
                raise
            except ValueError as exc:
                return GoalToolResponseV1(status="failed", error_code=str(exc))
            if not set(product_identity.knowledge_base_ids) <= set(
                invocation.scope.goal_grant.knowledge_base_ids
            ):
                return GoalToolResponseV1(
                    status="failed", error_code="PRODUCT_KNOWLEDGE_SCOPE_DENIED"
                )
            options["product_identity"] = product_identity
        elif dependencies:
            try:
                options["document_selection"] = self._dependency_documents(invocation, dependencies)
            except ValueError as exc:
                return GoalToolResponseV1(status="failed", error_code=str(exc))
        start, end = self._periods[invocation.node_id]
        record_goal = invocation.node_id in self._record_nodes
        try:
            pack = await self._tool.retrieve_scoped(
                scope=scope,
                query=(
                    f"{product_identity.canonical_name}：{invocation.query}"
                    if product_identity
                    else invocation.query
                ),
                period_start=None if record_goal else start,
                period_end=None if record_goal else end,
                trace_id=scope.grant.trace_id,
                release_id=scope.grant.release_id,
                **options,
            )
        except _KNOWLEDGE_DENIALS as exc:
            raise _knowledge_denial(exc, scope.grant.request_id, invocation.node_id) from exc
        except ExceptionGroup as exc:
            denied = exc.subgroup((ExecutionScopeViolation, *_KNOWLEDGE_DENIALS))
            if denied is not None:
                raise _knowledge_denial(denied, scope.grant.request_id, invocation.node_id) from exc
            raise
        if record_goal:
            from app.domain.retrieval.record_query import filter_record_rows, RecordQueryUnavailable

            try:
                selected = filter_record_rows(invocation.query, pack.items, start=start, end=end)
            except RecordQueryUnavailable as exc:
                return GoalToolResponseV1(status="failed", error_code=exc.code)
            pack = pack.model_copy(update={"items": list(selected)})
        allowed = {source.kb_id: source.document_ids for source in scope.sources}
        if any(
            item.kb_id not in allowed
            or (allowed[item.kb_id] and item.file_id not in allowed[item.kb_id])
            or "document_selection" in options
            and options["document_selection"].get(item.kb_id) != item.file_id
            or product_identity is not None
            and item.kb_id not in product_identity.knowledge_base_ids
            for item in pack.items
        ):
            raise ExecutionScopeViolation("GOAL_RETRIEVAL_RESULT_OUTSIDE_SCOPE")
        if product_identity is not None:
            # Revalidate the predecessor as well as the independently authorized KB after the read.
            await anyio.to_thread.run_sync(
                lambda: bound_order_grade(
                    context, handoff, node, dependencies, self._product_dependency_reader()
                )
            )
        # retrieve_scoped has just completed the exact membership check. Keep
        # its verified lineage set only on this request-bound adapter instance.
        logging.getLogger(__name__).info(
            "knowledge recall request_id=%s kb_ids=%s selected_chunks=%s",
            scope.grant.request_id,
            tuple(allowed),
            [
                (item.file_id, item.knowledge_base_lineage.chunk_id)
                for item in pack.items
                if item.knowledge_base_lineage
            ],
        )
        if pack.items:
            lineages = tuple(item.knowledge_base_lineage for item in pack.items)
            if any(lineage is None for lineage in lineages):
                raise ExecutionScopeViolation("GOAL_MEMBERSHIP_RECEIPT_MISSING")
            self._membership_checks[invocation.node_id] = (
                canonical_sha256([lineage.model_dump(mode="json") for lineage in lineages]),
                self._clock(),
            )
        return GoalToolResponseV1(
            status="ok" if pack.items else "empty",
            typed_payload=evidence_pack_to_multi_kb_document_excerpts(
                pack,
                snapshot_refs=scope.snapshot.knowledge_bases,
            )
            if pack.items
            else None,
            source_versions={
                f"kb:{ref.kb_id}": ref.ref_hash for ref in scope.snapshot.knowledge_bases
            },
        )


class GoalKnowledgeCatalogTool(GoalKnowledgeSearchTool):
    """Read the authorized active Release manifest through the original scheduler."""

    tool_name = "knowledge_catalog"
    capability_id = "knowledge_catalog"
    output_type = "document_catalog.v1"
    connector_id = "goal-knowledge-catalog-tool"

    async def execute_goal(
        self,
        invocation: GoalNodeInvocation,
        dependencies: Mapping[str, BoundGoalDependency],
        cancellation: ExecutionCancellation,
    ) -> GoalToolResponseV1:
        scope = self._scopes.get(invocation.node_id)
        identities = self._catalog_identities.get(invocation.node_id)
        if scope is None or scope.node_scope != invocation.scope or identities is None:
            raise ExecutionScopeViolation("GOAL_CATALOG_REQUEST_BINDING_MISSING")
        if dependencies:
            return GoalToolResponseV1(
                status="failed", error_code="GOAL_CATALOG_DEPENDENCY_UNSUPPORTED"
            )
        if cancellation.is_cancelled:
            return GoalToolResponseV1(status="failed", error_code="EXECUTION_CANCELLED")
        if self._topic_review_reader is None:
            raise ExecutionScopeViolation("GOAL_CATALOG_TOPIC_REVIEW_UNAVAILABLE")
        try:
            self._tool.revalidate_scope(scope)
            current = await anyio.to_thread.run_sync(
                lambda: self._snapshots.capture(
                    request_id=scope.grant.request_id,
                    trace_id=scope.grant.trace_id,
                    grant=scope.grant,
                    retrieval_target_ids=tuple(ref.kb_id for ref in scope.snapshot.knowledge_bases),
                    include_document_identities=True,
                )
            )
        except Exception as exc:
            raise ExecutionScopeViolation("GOAL_CATALOG_ACCESS_OR_RELEASE_INVALID") from exc
        source_docs = {source.kb_id: source.document_ids for source in scope.sources}
        if {ref.kb_id: ref.ref_hash for ref in current.snapshot.knowledge_bases} != {
            ref.kb_id: ref.ref_hash for ref in scope.snapshot.knowledge_bases
        } or tuple(
            sorted(
                (
                    item
                    for item in current.document_identities
                    if item.kb_id in source_docs
                    and (not source_docs[item.kb_id] or item.document_id in source_docs[item.kb_id])
                ),
                key=lambda item: (item.kb_id, item.document_id),
            )
        ) != identities:
            raise ExecutionScopeViolation("GOAL_DOCUMENT_CATALOG_RELEASE_CHANGED")
        refs = {ref.kb_id: ref for ref in scope.snapshot.knowledge_bases}
        items = []
        for identity in identities:
            try:
                reviewed = self._topic_review_reader.active_topic_review_for_identity(
                    identity,
                    refs[identity.kb_id],
                )
            except Exception as exc:
                raise ExecutionScopeViolation("GOAL_CATALOG_TOPIC_REVIEW_INVALID") from exc
            if reviewed is not None and (
                reviewed[0].document_id,
                reviewed[0].revision_id,
                reviewed[0].content_hash,
            ) != (identity.document_id, identity.revision_id, identity.content_hash):
                raise ExecutionScopeViolation("GOAL_CATALOG_TOPIC_REVIEW_MISMATCH")
            items.append(
                DocumentCatalogItemV1(
                    identity=identity,
                    reviewed_topics=reviewed[0].topics if reviewed is not None else (),
                    topic_review_hash=reviewed[1] if reviewed is not None else None,
                )
            )
        return GoalToolResponseV1(
            status="ok",
            typed_payload=DocumentCatalogPayloadV1(
                snapshot_hash=scope.snapshot.snapshot_hash,
                items=tuple(items),
                total_count=len(items),
            ),
            source_versions={
                f"kb:{ref.kb_id}": ref.ref_hash for ref in scope.snapshot.knowledge_bases
            },
        )
