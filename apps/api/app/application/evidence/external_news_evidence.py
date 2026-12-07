"""Current control-plane admission; Evidence never invokes a news Tool."""

from collections.abc import Callable
from datetime import datetime

from app.application.execution.agent_tools import ReadOnlySkillToolExecutionContextV1
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.skills.published_skill_catalog_provider import PublishedSkillCatalogProvider
from app.application.execution.fixed_e0_skill_plan_compiler import SourceBindingCapabilityReader
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.evidence.external_news import NewsEvidenceBundleV1, admit_external_news
from app.domain.skill_runtime.external_news import NEWS_PERMISSION, NEWS_SOURCE_CAPABILITY


def build_external_news_evidence(
    batch: ExecutionResultBatchV2,
    context: ReadOnlySkillToolExecutionContextV1,
    provider: PublishedSkillCatalogProvider,
    *,
    assessed_at: datetime,
    sources: SourceBindingCapabilityReader,
    enabled: Callable[[], bool],
    require_permission: Callable[[str, str], None],
) -> NewsEvidenceBundleV1:
    if not enabled():
        raise ExecutionScopeViolation("AIHOT_READ_DISABLED")
    context = type(context).model_validate(context.model_dump())
    binding = context.control.binding
    if NEWS_SOURCE_CAPABILITY not in (
        sources.capability_ids_for(binding.authorized_source_ids[0]) or ()
    ):
        raise ExecutionScopeViolation("EXTERNAL_NEWS_SOURCE_DENIED")
    require_permission(binding.actor_id, NEWS_PERMISSION)
    context.assert_node_authorized(context.control.plan.nodes[0], at=assessed_at)
    if provider.get_release().to_ref() != binding.catalog_release_ref:
        raise ExecutionScopeViolation("SKILL_RELEASE_INACTIVE")
    manifest = provider.resolve_manifest(binding.skill_pin)
    if (
        manifest.reviewed_binding_ref != binding.reviewed_binding_ref
        or manifest.source_package_ref != binding.source_package_ref
    ):
        raise ExecutionScopeViolation("SKILL_BINDING_MANIFEST_MISMATCH")
    return admit_external_news(
        batch,
        binding,
        context.control.plan,
        context.control.legacy_control.binding.runtime_ref,
        assessed_at=assessed_at,
    )
