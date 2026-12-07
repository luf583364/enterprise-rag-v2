"""Compile reviewed external E0 use into the existing ExecutionPlan boundary."""

from collections.abc import Callable
from datetime import UTC, datetime

from app.application.execution.agent_tools import ReadOnlySkillToolExecutionContextV1
from app.application.execution.execution_control_context import (
    bind_execution_plan,
    build_execution_control_context,
    ExecutionScopeViolation,
)
from app.application.execution.fixed_e0_skill_plan_compiler import SourceBindingCapabilityReader
from app.application.skills.published_skill_catalog_provider import PublishedSkillCatalogProvider
from app.application.execution.read_only_skill_execution_control import (
    ReadOnlySkillExecutionControlV1,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.plan_validator import PlanValidator
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import GoalSpec, RoutePlan
from app.domain.query_routing.analysis_directive import AnalysisDirective, AnalysisDirectiveDecision
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.external_news import (
    AIHotReadInputV1,
    ExternalNewsResultsPayloadV1,
    NEWS_CAPABILITY,
    NEWS_GOAL,
    NEWS_MAX_ELAPSED_MS,
    NEWS_PERMISSION,
    NEWS_SOURCE_CAPABILITY,
)
from app.domain.skill_runtime.manifest import SkillManifestV2, SkillPinV1
from app.domain.skill_runtime.execution import (
    ReadOnlySkillScopeBindingV1,
    SkillInvocationAuthorityV1,
)

AIHOT_PLAN_TEMPLATE_V1 = {
    "schema_version": "reviewed-skill-plan-template.v1",
    "template_id": "aihot-read.v1",
    "skill_id": "external.aihot.read",
    "goal_type": NEWS_GOAL,
    "tool_name": NEWS_CAPABILITY,
    "capability_id": NEWS_CAPABILITY,
    "effect_class": "E0_READ_ONLY",
    "max_calls": 1,
    "max_elapsed_ms": NEWS_MAX_ELAPSED_MS,
}


class ReviewedSkillPlanCompiler:
    def __init__(
        self,
        provider: PublishedSkillCatalogProvider,
        sources: SourceBindingCapabilityReader,
        *,
        enabled: Callable[[], bool],
        require_permission: Callable[[str, str], None],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.provider, self.sources = provider, sources
        self.enabled, self.require_permission, self.clock = enabled, require_permission, clock

    def compile_aihot(
        self,
        *,
        pin: SkillPinV1,
        catalog_ref: VersionedArtifactRefV1,
        goal: GoalSpec,
        typed_input: AIHotReadInputV1,
        grant: AuthorizedScopeGrant,
        request_ref: RequestRef,
        runtime_ref: RuntimeRef,
        runtime_lineage: RuntimeLineageRefV1,
        source_id: str,
        route_plan: RoutePlan,
        analysis_directive: AnalysisDirective,
        analysis_decision: AnalysisDirectiveDecision,
        session_id: str,
    ) -> ReadOnlySkillToolExecutionContextV1:
        if not self.enabled():
            raise ExecutionScopeViolation("AIHOT_READ_DISABLED")
        grant = AuthorizedScopeGrant.model_validate(grant.model_dump())
        typed_input = AIHotReadInputV1.model_validate(typed_input.model_dump())
        goal = GoalSpec.model_validate(goal.model_dump())
        route_plan = RoutePlan.model_validate(route_plan.model_dump())
        analysis_directive = AnalysisDirective.model_validate(analysis_directive.model_dump())
        analysis_decision = AnalysisDirectiveDecision.model_validate(analysis_decision.model_dump())
        if (
            route_plan.disposition != "proceed"
            or route_plan.goals != (goal,)
            or route_plan.scope.authorized_scope_grant_ref != grant.to_ref()
            or any(
                getattr(route_plan.request_ref, f) != getattr(request_ref, f)
                for f in type(route_plan.request_ref).model_fields
            )
            or analysis_directive.goal_refs != (goal.goal_id,)
            or analysis_directive.resolved_query != route_plan.query_resolution.effective_query
            or goal.depends_on_goal_ids
            or goal.entity_refs
            or goal.resolved_slot_refs
            or route_plan.delivery_intent.mode != "answer"
            or route_plan.delivery_intent.export_formats
        ):
            raise ExecutionScopeViolation("SKILL_ROUTING_AUTHORITY_MISMATCH")
        now = self.clock()
        if now.tzinfo is None or not grant.issued_at <= now < grant.expires_at:
            raise ExecutionScopeViolation("SCOPE_GRANT_EXPIRED")
        self.require_permission(grant.actor_id, NEWS_PERMISSION)
        release = self.provider.get_release()
        manifest = self.provider.resolve_manifest(pin)
        if (
            catalog_ref != release.to_ref()
            or not isinstance(manifest, SkillManifestV2)
            or release.application_release_id != runtime_ref.release_id
            or release.policy_snapshot_version != runtime_ref.policy_snapshot_version
        ):
            raise ExecutionScopeViolation("SKILL_CATALOG_RELEASE_MISMATCH")
        if (
            manifest.skill_id != AIHOT_PLAN_TEMPLATE_V1["skill_id"]
            or manifest.required_execution_capability_ids != (NEWS_CAPABILITY,)
            or manifest.required_functional_permission_ids != (NEWS_PERMISSION,)
            or manifest.required_source_capability_ids != (NEWS_SOURCE_CAPABILITY,)
            or manifest.supported_goal_types != (NEWS_GOAL,)
            or len(manifest.tool_contract_refs) != 1
            or self.provider.resolve_artifact(manifest.tool_contract_refs[0])
            != {"adapter": "aihot-read", "version": "v1"}
            or self.provider.resolve_artifact(manifest.plan_template_ref) != AIHOT_PLAN_TEMPLATE_V1
            or self.provider.resolve_artifact(manifest.input_schema_ref)
            != AIHotReadInputV1.model_json_schema()
            or self.provider.resolve_artifact(manifest.output_schema_ref)
            != ExternalNewsResultsPayloadV1.model_json_schema()
        ):
            raise ExecutionScopeViolation("SKILL_ADAPTER_NOT_REGISTERED")
        if (
            goal.goal_type != NEWS_GOAL
            or goal.domain != "knowledge"
            or NEWS_GOAL not in grant.authorized_goal_types
            or NEWS_CAPABILITY not in grant.authorized_capability_ids
            or grant.authorized_source_ids != (source_id,)
            or NEWS_SOURCE_CAPABILITY not in (self.sources.capability_ids_for(source_id) or ())
            or grant.authorization_mode != "enforce"
            or not goal.evidence_requirements
            or any(
                r.evidence_kind != "public_web" or r.subject_refs != (source_id,)
                for r in goal.evidence_requirements
            )
        ):
            raise ExecutionScopeViolation("EXTERNAL_NEWS_SOURCE_DENIED")
        identity = canonical_sha256(
            {
                "pin": pin.model_dump(mode="json"),
                "input": typed_input.model_dump(mode="json"),
                "goal": goal.model_dump(mode="json"),
                "grant": grant.grant_hash,
            }
        )[:24]
        authority = SkillInvocationAuthorityV1(
            catalog_release_ref=catalog_ref,
            skill_pin=pin,
            reviewed_binding_ref=manifest.reviewed_binding_ref,
            source_package_ref=manifest.source_package_ref,
            input_hash=canonical_sha256(typed_input),
            analysis_directive=analysis_directive,
            analysis_directive_decision=analysis_decision,
        )
        requirements = [r.requirement_id for r in goal.evidence_requirements]
        node = ExecutionNode(
            node_id=f"news-node:{identity}",
            tool_name=NEWS_CAPABILITY,
            capability_id=NEWS_CAPABILITY,
            inputs=authority.to_node_inputs(),
            requirement_ids=requirements,
            source_ids=(source_id,),
        )
        plan = ExecutionPlan(
            execution_id=f"news-execution:{identity}",
            revision=1,
            shape="single",
            nodes=[node],
            dependencies={node.node_id: []},
            approved_capabilities=[NEWS_CAPABILITY],
            source_binding_id=source_id,
            required_evidence_ids=requirements,
            requirement_types={r: "public_web" for r in requirements},
            max_calls=1,
            max_elapsed_ms=min(NEWS_MAX_ELAPSED_MS, manifest.budget_ceiling.max_elapsed_ms),
        )
        PlanValidator(
            approved_capabilities=set(grant.authorized_capability_ids),
            approved_source_bindings={source_id},
        ).validate(plan)
        plan = bind_execution_plan(
            plan,
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
            route_plan_id=route_plan.route_plan_id,
            route_plan_revision=route_plan.revision,
            route_plan_hash=canonical_sha256(route_plan),
        )
        legacy = build_execution_control_context(plan, validated_at=now)
        binding = ReadOnlySkillScopeBindingV1(
            **legacy.binding.model_dump(exclude={"runtime_ref"}),
            plan_ref=legacy.plan_ref,
            runtime_ref=runtime_lineage,
            **authority.model_dump(exclude={"schema_version"}),
        )
        control = ReadOnlySkillExecutionControlV1(
            legacy_control=legacy, grant=grant, binding=binding, validated_at=now
        )
        return ReadOnlySkillToolExecutionContextV1(
            control=control,
            session_id=session_id,
            effective_query=typed_input.q or typed_input.operation,
            source_ids=(source_id,),
        )
