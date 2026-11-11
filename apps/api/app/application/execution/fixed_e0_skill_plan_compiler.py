"""P2 deterministic compilation of one reviewed E0 Skill into ExecutionPlan.

This compiler is intentionally not a model selector, Skill resolver, Tool, or
executor. It produces a pre-bound existing ``ExecutionPlan`` only after the
current Catalog, ScopeGrant, and plan-validation seams accept the request.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Final, Protocol

from app.application.execution.execution_control_context import (
    ExecutionScopeViolation,
    bind_execution_plan,
)
from app.application.skills.skill_catalog_provider import BuiltInSkillCatalogProvider
from app.core.config import FeatureFlags
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.plan_validator import PlanValidationError, PlanValidator
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.fixed_e0_compile import (
    FixedE0SkillCompileRequestV1,
    FixedE0SkillPlanCompilationV1,
    KnowledgeSkillCompileRequestV2,
)
from app.domain.skill_runtime.knowledge_retrieval_contract import (
    KNOWLEDGE_MULTI_KB_RETRIEVAL_V1,
    ranking_stage_for_strategy,
    require_exact_multi_kb_node_scope,
)
from app.domain.skill_runtime.manifest import SkillManifestV1


class FixedE0SkillCompileError(ValueError):
    """Stable P2 refusal; compilation always stops before any Tool call."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class SourceBindingCapabilityReader(Protocol):
    """Read only server-owned binding-to-source-capability projection."""

    def capability_ids_for(self, source_binding_id: str) -> frozenset[str] | None: ...


@dataclass(frozen=True, slots=True)
class _FixedE0SkillPlanTemplate:
    skill_id: str
    route_goal_type: str
    execution_capability_id: str
    tool_name: str
    evidence_requirement_id: str
    evidence_requirement_type: str


_KNOWLEDGE_ANSWER_TEMPLATE: Final[_FixedE0SkillPlanTemplate] = _FixedE0SkillPlanTemplate(
    skill_id="knowledge.answer-policy",
    route_goal_type="knowledge.question_answer",
    execution_capability_id="knowledge_search",
    tool_name="knowledge_search",
    evidence_requirement_id="knowledge-evidence",
    evidence_requirement_type="knowledge_evidence",
)
_FIXED_TEMPLATES: Final[dict[str, _FixedE0SkillPlanTemplate]] = {
    _KNOWLEDGE_ANSWER_TEMPLATE.skill_id: _KNOWLEDGE_ANSWER_TEMPLATE
}


@dataclass(frozen=True, slots=True)
class FixedE0SkillPlanCompiler:
    """Compile only exact reviewed P1 pins; no fallback or discovery exists."""

    catalog_provider: BuiltInSkillCatalogProvider
    source_capability_reader: SourceBindingCapabilityReader
    enabled: bool
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    multi_kb_connection_enabled: bool = False
    multi_kb_rerank_strategy: str = "per_resource"

    def compile(
        self, request: FixedE0SkillCompileRequestV1 | KnowledgeSkillCompileRequestV2
    ) -> FixedE0SkillPlanCompilationV1:
        if not self.enabled:
            raise FixedE0SkillCompileError("SKILL_FIXED_E0_COMPILATION_DISABLED")

        request_type = (
            KnowledgeSkillCompileRequestV2
            if isinstance(request, KnowledgeSkillCompileRequestV2)
            else FixedE0SkillCompileRequestV1
        )
        resolved_request = request_type.model_validate(request.model_dump())
        now = _aware(self.clock())
        release = self.catalog_provider.get_release()
        if resolved_request.catalog_release_ref != release.to_ref():
            raise FixedE0SkillCompileError("SKILL_CATALOG_RELEASE_MISMATCH")
        try:
            manifest = self.catalog_provider.resolve_manifest(resolved_request.skill_pin)
        except ValueError as exc:
            raise FixedE0SkillCompileError("SKILL_PIN_NOT_PUBLISHED") from exc
        if manifest.to_pin() != resolved_request.skill_pin:
            raise FixedE0SkillCompileError("SKILL_PIN_NOT_PUBLISHED")

        template = _FIXED_TEMPLATES.get(manifest.skill_id)
        if template is None:
            raise FixedE0SkillCompileError("SKILL_FIXED_TEMPLATE_NOT_APPROVED")
        self._validate_request_and_authorization(
            request=resolved_request,
            manifest=manifest,
            template=template,
            now=now,
        )
        plan = self._compile_plan(resolved_request, manifest, template)
        try:
            PlanValidator(
                approved_capabilities=set(resolved_request.scope_grant.authorized_capability_ids),
                approved_source_bindings={resolved_request.source_binding_id},
            ).validate(plan)
        except PlanValidationError as exc:
            raise FixedE0SkillCompileError("SKILL_PLAN_VALIDATION_FAILED") from exc
        try:
            bound_plan = bind_execution_plan(
                plan,
                grant=resolved_request.scope_grant,
                request_ref=resolved_request.request_ref,
                runtime_ref=resolved_request.runtime_ref,
                route_plan_id=resolved_request.route_plan_id,
                route_plan_revision=resolved_request.route_plan_revision,
                route_plan_hash=resolved_request.route_plan_hash,
            )
        except ExecutionScopeViolation as exc:
            raise FixedE0SkillCompileError("SKILL_SCOPE_BINDING_FAILED") from exc
        return FixedE0SkillPlanCompilationV1.build(
            compilation_id=f"fixed-e0-compilation:{resolved_request.content_hash[:24]}",
            compile_request_hash=resolved_request.content_hash,
            catalog_release_ref=release.to_ref(),
            skill_pin=manifest.to_pin(),
            execution_plan=bound_plan,
            compiled_at=now,
        )

    def _validate_request_and_authorization(
        self,
        *,
        request: FixedE0SkillCompileRequestV1 | KnowledgeSkillCompileRequestV2,
        manifest: SkillManifestV1,
        template: _FixedE0SkillPlanTemplate,
        now: datetime,
    ) -> None:
        grant = request.scope_grant
        if grant.scope_outcome == "denied":
            raise FixedE0SkillCompileError("SCOPE_NOT_AVAILABLE")
        if not grant.issued_at <= now < grant.expires_at:
            raise FixedE0SkillCompileError("SCOPE_GRANT_EXPIRED")
        if request.route_goal_type != template.route_goal_type:
            raise FixedE0SkillCompileError("SKILL_ROUTE_GOAL_MISMATCH")
        if request.route_goal_type not in grant.authorized_goal_types:
            raise FixedE0SkillCompileError("SKILL_ROUTE_GOAL_NOT_AUTHORIZED")
        if template.execution_capability_id not in manifest.required_execution_capability_ids:
            raise FixedE0SkillCompileError("SKILL_TEMPLATE_CAPABILITY_MISMATCH")
        if set(manifest.required_execution_capability_ids) != {template.execution_capability_id}:
            raise FixedE0SkillCompileError("SKILL_TEMPLATE_CAPABILITY_MISMATCH")
        if template.execution_capability_id not in grant.authorized_capability_ids:
            raise FixedE0SkillCompileError("SKILL_EXECUTION_CAPABILITY_NOT_AUTHORIZED")
        if (
            manifest.required_functional_permission_ids != ("knowledge.query.execute",)
            or not grant.knowledge_query_capability_granted
        ):
            raise FixedE0SkillCompileError("SKILL_FUNCTIONAL_PERMISSION_NOT_AUTHORIZED")
        if request.source_binding_id not in grant.authorized_source_ids:
            raise FixedE0SkillCompileError("SKILL_SOURCE_BINDING_NOT_AUTHORIZED")
        sources = (request.source_binding_id,)
        if isinstance(request, KnowledgeSkillCompileRequestV2):
            request.knowledge_scope.require_current(now)
            sources = tuple(source.source_id for source in request.knowledge_scope.sources)
        for source_id in sources:
            source_capabilities = self.source_capability_reader.capability_ids_for(source_id)
            if source_capabilities is None or not set(
                manifest.required_source_capability_ids
            ) <= set(source_capabilities):
                raise FixedE0SkillCompileError("SKILL_SOURCE_CAPABILITY_NOT_BOUND")

    def _compile_plan(
        self,
        request: FixedE0SkillCompileRequestV1 | KnowledgeSkillCompileRequestV2,
        manifest: SkillManifestV1,
        template: _FixedE0SkillPlanTemplate,
    ) -> ExecutionPlan:
        identity = canonical_sha256(
            {
                "compile_request_hash": request.content_hash,
                "skill_pin": manifest.to_pin().model_dump(mode="json"),
                "catalog_release_ref": request.catalog_release_ref.model_dump(mode="json"),
                "template": asdict(template),
            }
        )
        node_id = f"node:fixed-e0-skill:{identity[:24]}"
        if isinstance(request, KnowledgeSkillCompileRequestV2):
            scope = request.knowledge_scope
            if self.multi_kb_connection_enabled and len(scope.sources) > 1:
                if (
                    request.scope_grant.document_ids
                    or request.scope_grant.attachment_refs
                    or any(source.document_ids for source in scope.sources)
                ):
                    raise FixedE0SkillCompileError("MULTI_KB_DOCUMENT_FILTER_UNSUPPORTED")
                try:
                    ranking_stage = ranking_stage_for_strategy(self.multi_kb_rerank_strategy)
                except ValueError as exc:
                    raise FixedE0SkillCompileError("MULTI_KB_RERANK_STRATEGY_INVALID") from exc
                node = ExecutionNode(
                    node_id=node_id,
                    tool_name=template.tool_name,
                    capability_id=template.execution_capability_id,
                    inputs={
                        "knowledge_retrieval_contract": KNOWLEDGE_MULTI_KB_RETRIEVAL_V1,
                        "ranking_stage": ranking_stage,
                    },
                    requirement_ids=[template.evidence_requirement_id],
                    source_ids=tuple(sorted({source.source_id for source in scope.sources})),
                    knowledge_base_ids=tuple(sorted(source.kb_id for source in scope.sources)),
                )
                try:
                    require_exact_multi_kb_node_scope(node, scope)
                except ValueError as exc:
                    raise FixedE0SkillCompileError("MULTI_KB_NODE_SCOPE_MISMATCH") from exc
                nodes = [node]
            else:
                nodes = [
                    ExecutionNode(
                        node_id=f"{node_id}:{index}",
                        tool_name=template.tool_name,
                        capability_id=template.execution_capability_id,
                        requirement_ids=[template.evidence_requirement_id],
                        source_ids=(source.source_id,),
                        knowledge_base_ids=(source.kb_id,),
                        document_ids=source.document_ids or request.scope_grant.document_ids,
                        attachment_refs=request.scope_grant.attachment_refs,
                    )
                    for index, source in enumerate(scope.sources)
                ]
            if len(nodes) > manifest.budget_ceiling.max_calls:
                raise FixedE0SkillCompileError("SKILL_CALL_BUDGET_EXCEEDED")
        else:
            nodes = [
                ExecutionNode(
                    node_id=node_id,
                    tool_name=template.tool_name,
                    capability_id=template.execution_capability_id,
                    requirement_ids=[template.evidence_requirement_id],
                    source_ids=(request.source_binding_id,),
                    knowledge_base_ids=request.scope_grant.knowledge_base_ids,
                    document_ids=request.scope_grant.document_ids,
                    attachment_refs=request.scope_grant.attachment_refs,
                )
            ]
        return ExecutionPlan(
            execution_id=f"execution:fixed-e0-skill:{identity[:24]}",
            revision=1,
            shape="single" if len(nodes) == 1 else "composite",
            nodes=nodes,
            dependencies={node.node_id: [] for node in nodes},
            approved_capabilities=[template.execution_capability_id],
            source_binding_id=request.source_binding_id,
            required_evidence_ids=[template.evidence_requirement_id],
            requirement_types={
                template.evidence_requirement_id: template.evidence_requirement_type
            },
            max_calls=len(nodes),
            max_elapsed_ms=manifest.budget_ceiling.max_elapsed_ms,
        )


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise FixedE0SkillCompileError("SKILL_COMPILATION_CLOCK_INVALID")
    return value


def build_fixed_e0_skill_plan_compiler(
    *,
    catalog_provider: BuiltInSkillCatalogProvider,
    source_capability_reader: SourceBindingCapabilityReader,
    flags: FeatureFlags,
    multi_kb_rerank_strategy: str = "per_resource",
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> FixedE0SkillPlanCompiler:
    """Build the P2 entrypoint from the typed feature-flag boundary.

    The caller must still supply a server-owned source-binding projection.  No
    request payload can supply that projection, and this factory deliberately
    provides neither a Tool nor a PlanExecutor.
    """

    return FixedE0SkillPlanCompiler(
        catalog_provider=catalog_provider,
        source_capability_reader=source_capability_reader,
        enabled=flags.skill_fixed_e0_compilation_v1,
        clock=clock,
        multi_kb_connection_enabled=flags.skill_multi_kb_retrieval_v1,
        multi_kb_rerank_strategy=multi_kb_rerank_strategy,
    )
