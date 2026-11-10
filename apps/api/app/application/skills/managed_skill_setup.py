"""Wire managed Skills to existing identity, storage and pinned Office containers."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.application.access.identity_service import IdentityService
from app.application.skills.managed_skill_catalog_service import ManagedSkillCatalogService
from app.application.skills.managed_skill_run_service import ManagedSkillRunService
from app.application.conversation.office_skill_chat import OfficeSkillChat
from app.application.conversation.server_memory_service import (
    ServerMemoryConfigurationError,
    effective_server_memory_mode,
)
from app.core.config import get_settings
from app.infrastructure.office_dsh_executor import DshOfficeRuntime
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_managed_skill_store import SqliteManagedSkillStore
from app.infrastructure.persistence.tables import DepartmentRow, RoleRow, UserRow
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.storage.office_artifacts import OfficeArtifactStore


def instruction_runtime_health(container, settings) -> tuple[str, ...]:
    """Installation readiness uses the same dependencies as instruction chat."""
    if not settings.flags.managed_instruction_skills_v1:
        return ("skill_instruction_disabled",)
    if (
        container.session_message_store is None
        or container.resource_authorization_runtime_mode != "enforce"
    ):
        return ("skill_authorization_unavailable",)
    reasons = [
        f"skill_instruction_{name}_required"
        for name in (
            "chat_api",
            "model_access_v1",
            "query_envelope_v1",
            "network_modes_v1",
            "shared_context_tool",
        )
        if not getattr(settings.flags, name, False)
    ]
    try:
        memory_ready = effective_server_memory_mode(settings) == "primary"
    except ServerMemoryConfigurationError:
        memory_ready = False
    if not memory_ready:
        reasons.append("skill_instruction_primary_memory_required")
    if getattr(container, "route_plan_service", None) is None:
        reasons.append("skill_instruction_route_plan_required")
    return tuple(reasons)


def configure_managed_skills(container, settings, app_config):
    container.managed_skill_catalog_service = None
    container.managed_skill_run_service = None
    container.office_skill_chat = None
    if not settings.flags.managed_skills_v1 or container.state_sessions is None:
        return
    identity = IdentityService(IdentityStore(container.state_sessions))
    membership = DepartmentMembershipStore(container.state_sessions)
    store = SqliteManagedSkillStore(container.state_sessions)
    artifacts = OfficeArtifactStore(settings.office_artifact_root / "artifacts")
    agent_runtime = DshOfficeRuntime(
        getattr(settings, "office_agent_image", "enterprise-rag-dsh:0.2.1rc2"),
        namespace=str(settings.office_artifact_root.resolve()),
    )

    def enabled():
        flags = get_settings().flags
        return (
            not getattr(container, "office_skill_recovery_error", False)
            and flags.managed_skills_v1
            and flags.office_skill_execution_v1
        )

    def subject_exists(kind, identifier):
        model, key = {
            "USER": (UserRow, UserRow.user_id),
            "ROLE": (RoleRow, RoleRow.role_key),
            "DEPARTMENT": (DepartmentRow, DepartmentRow.department_id),
        }[kind]
        with container.state_sessions() as session:
            return (
                session.scalar(select(key).where(key == identifier, model.status == "ACTIVE"))
                is not None
            )

    def resources():
        try:
            return agent_runtime.resources()
        except Exception:
            return {}

    def health(version):
        if version.adapter_kind == "instruction":
            return instruction_runtime_health(container, get_settings())
        if version.origin != "dsh_official":
            return ("skill_package_model_scope_unavailable",)
        if getattr(container, "office_skill_recovery_error", False):
            return ("skill_cleanup_unavailable",)
        if not enabled():
            return ("skill_execution_unavailable",)
        if (
            container.session_message_store is None
            or container.resource_authorization_runtime_mode != "enforce"
        ):
            return ("skill_authorization_unavailable",)
        return (
            ()
            if agent_runtime.resolved_resources(version) == version.resource_hashes
            else ("skill_office_resources_unavailable",)
        )

    catalog = ManagedSkillCatalogService(
        store,
        enabled=lambda: get_settings().flags.managed_skills_v1,
        resolve_actor=identity.authorization.resolve_actor,
        effective_departments=lambda actor_id: frozenset(
            item.department_id
            for item in membership.list_effective_memberships(actor_id, now=datetime.now(UTC))
        ),
        subject_exists=subject_exists,
        health=health,
        official_resources=resources,
        official_skill_files=lambda: agent_runtime.official_skill_files() if resources() else (),
        resolve_version_resources=agent_runtime.resolved_resources,
        instruction_enabled=lambda: getattr(
            get_settings().flags, "managed_instruction_skills_v1", False
        ),
        acceptance_enabled=lambda: get_settings().flags.office_trial_acceptance_v1,
    )
    bridge = OfficeSkillChat(
        container,
        settings,
        identity=identity,
        catalog=catalog,
        operations=None,
        artifacts=artifacts,
        enabled=enabled,
        runtime_data_profile_id=str(app_config.analytics.get("source_profile") or "smoke"),
    )
    runs = ManagedSkillRunService(
        store,
        catalog,
        artifacts,
        FileStore(settings.office_artifact_root / "inputs"),
        enabled=enabled,
        require_inputs=bridge.require_inputs,
        cleanup_interrupted=agent_runtime.cleanup_interrupted,
    )
    bridge.runs = runs
    bridge.agent_runtime = agent_runtime
    catalog._trial_runner, catalog._cancel_run = bridge.trial, runs.cancel
    catalog._inspect_trial = runs.inspect_trial_review
    container.managed_skill_catalog_service = catalog
    container.managed_skill_run_service = runs
    container.office_skill_chat = bridge
