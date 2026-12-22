"""Synthetic rollout surfaces, separate from the default-off runtime fixture.

Only tracked safe templates are read. Private developer configuration is never
consulted; the enabled profile is explicit and remains inside a temporary tree.
"""

from __future__ import annotations

from copy import deepcopy
import base64
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import yaml

from app.core.config import FeatureFlags


# Intent under test, not a snapshot of an owner's private deployment. Unlisted
# capabilities keep their code defaults, including unsupported rollout seams.
_ENABLED_FLAGS = (
    "model_access_v1",
    "cloud_catalog_metadata_v1",
    "network_modes_v1",
    "model_environment_sync_v1",
    "subject_clarification_v1",
    "goal_fact_partial_delivery_v1",
    "goal_analysis_quality_v1",
    "goal_document_synthesis_v1",
    "kb_document_binary_full_text_v1",
    "knowledge_undated_content_v1",
    "knowledge_content_topic_match_v1",
    "mcp_readonly_v1",
    "mcp_document_operations_v1",
    "chat_api",
    "bounded_chat_agent_v1",
    "bounded_supervisor_v1",
    "message_feedback_v1",
    "operation_snapshot_export_v1",
    "context",
    "shared_context_tool",
    "conversation_memory_actions",
    "server_session_memory",
    "query_envelope_v1",
    "unified_chat_ingress_v1",
    "knowledge_base_release_pipeline",
    "goal_routing_v1",
    "query_understanding_brain_v1",
    "entity_registry_v1",
    "authorized_scope_grant",
    "dynamic_kb_scope_catalog",
    "pending_route_state",
    "route_plan_v1",
    "authorized_resource_routing",
    "knowledge_base_snapshot_pinning",
    "knowledge_base_semantic_routing_v1",
    "resource_authorization_v2",
    "enterprise_resource_authorization_v1",
    "knowledge_base_read_view",
    "platform_manager_all_published_kb_read",
    "knowledge_base_profile_autodraft",
    "kb_runtime_console",
    "enhanced_xlsx_normalization",
    "compact_date_range_v1",
    "relative_time_v1",
    "driver_waybill_lookup_v1",
    "identifier_hybrid_retrieval",
    "markdown_structural_ingestion",
    "global_kb_rerank_v1",
    "chat_attachments_v1",
    "chat_attachment_async_jobs",
    "chat_attachment_catalog",
    "chat_attachment_full_text_analysis_v1",
    "chat_attachment_targeted_retrieval_v1",
    "restricted_replay",
    "trace_lineage",
    "table_presentation_v1",
    "skill_catalog_v1",
    "chat_skill_shortcuts_v1",
    "office_table_processing_v1",
    "office_workbook_copy_v1",
    "office_structured_meeting_v1",
    "sales_logistics_analytics_v1",
    "sales_provider_v1",
    "controlled_data_api_v1",
    "period_data_snapshots_v1",
    "controlled_logistics_data_v1",
    "foreign_trade_dashboard_v1",
    "sales_bi_summary_v1",
    "analysis_delivery_composition_v1",
    "analytics_explanation_v1",
    "analytics_summary_egress_v1",
    "dynamic_analysis_execution_v1",
    "data_query_rule_access_v1",
    "role_archive_v1",
    "governed_standard_reports_v1",
    "sales_report_interaction_v1",
    "governed_report_schedules_v1",
    "governed_report_narratives_v1",
    "analysis_directive_v1",
    "document_rag_primary_v1",
    "delivery_view_model_v1",
    "goal_execution_resolution_v1",
    "knowledge_semantic_analysis_v1",
    "governed_record_lookup_v1",
    "governed_knowledge_record_composite_v1",
    "automatic_record_source_binding_v1",
    "record_range_lookup_v1",
    "governed_order_range_lookup_v1",
    "semantic_task_context_v1",
    "pending_task_recovery_v1",
    "kb_business_date_review_v1",
    "multi_goal_route_entry_v1",
    "multi_goal_execution_v1",
    "goal_execution_feedback_v1",
    "goal_execution_adaptive_recovery_v1",
    "goal_result_binding_v1",
    "kb_document_catalog_goal_v1",
    "kb_document_full_text_goal_v1",
    "multi_goal_order_lookup_v1",
    "multi_goal_report_delivery_v1",
    "multi_goal_report_artifact_v1",
    "kb_document_topics_v1",
    "kb_topic_send_confirmation_v1",
    "attachment_order_calculation_v1",
    "attachment_document_template_v1",
    "attachment_analysis_reuse_v1",
    "conversation_title_generation_v1",
    "current_time_direct_answer_v1",
    "skill_fixed_e0_compilation_v1",
    "skill_fixed_e0_primary_v1",
    "skill_fixed_e0_chat_primary_v1",
    "skill_multi_kb_retrieval_v1",
    "skill_knowledge_selected_scope_v1",
    "delivery_view_sse_v1",
    "delivery_incremental_sse_v1",
    "execution_progress_sse_v1",
)
_SURFACE_DIRECTORIES: list[TemporaryDirectory] = []


@lru_cache
def _profile(repo_root: Path) -> TemporaryDirectory:
    flags = {name: field.default for name, field in FeatureFlags.model_fields.items()}
    unknown = set(_ENABLED_FLAGS) - set(flags)
    if unknown:
        raise AssertionError(f"unknown synthetic test flags: {sorted(unknown)}")
    flags.update(dict.fromkeys(_ENABLED_FLAGS, True))
    flags["resource_authorization_runtime_mode"] = "enforce"
    # Validate the same dependency gates used by the actual runtime. Explicit
    # initializer values prevent process environment from deciding this profile.
    FeatureFlags(_env_file=None, **flags)
    template = repo_root / ".env.example"
    config_template = repo_root / "apps/api/config/application.example.yaml"
    yaml_template = config_template.read_text(encoding="utf-8")
    source = yaml.safe_load(yaml_template)
    config = deepcopy(source)
    config["feature_flags"] = flags
    config["resource_authorization_runtime"]["mode"] = "enforce"
    config["server_session_memory"]["mode"] = "primary"
    config["retrieval"]["multi_kb_profile"] = {
        "rerank_strategy": "global",
        "per_resource_recall_top_k": 20,
        "global_rerank_top_n": 30,
    }
    overrides = {
        **{f"FF_V2_{name.upper()}": str(value).lower() for name, value in flags.items()},
        "APP_ENV": "test",
        "SERVER_SESSION_MEMORY_MODE": "primary",
    }
    lines = []
    for line in template.read_text(encoding="utf-8").splitlines():
        key = line.split("=", 1)[0]
        lines.append(f"{key}={overrides[key]}" if key in overrides else line)
    lines += [
        "# 仅临时测试使用的合成32字节回放密钥；不读取或替代部署密钥。",
        "REPLAY_ENCRYPTION_KEY=" + base64.b64encode(bytes(range(32))).decode(),
    ]
    temporary = TemporaryDirectory(prefix="enterprise-rag-test-config-")
    _SURFACE_DIRECTORIES.append(temporary)
    directory = Path(temporary.name)
    (directory / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
    config_dir = directory / "apps/api/config"
    config_dir.mkdir(parents=True)
    comments = {}
    previous = ""
    for line in yaml_template.splitlines():
        field = line.strip().split(":", 1)[0]
        if field in flags and previous.lstrip().startswith("#"):
            comments[field] = previous
        previous = line
    yaml_lines = []
    for line in yaml.safe_dump(config, allow_unicode=True).splitlines():
        field = line.strip().split(":", 1)[0]
        if field in comments:
            yaml_lines.append(comments[field])
        yaml_lines.append(line)
    (config_dir / "application.local.yaml").write_text(
        "\n".join(yaml_lines) + "\n", encoding="utf-8"
    )
    return temporary


def cleanup_configuration_surfaces() -> None:
    for directory in _SURFACE_DIRECTORIES:
        directory.cleanup()
    _SURFACE_DIRECTORIES.clear()
    _profile.cache_clear()


def configuration_surface_path(repo_root: Path, relative: str) -> Path:
    """Resolve safe templates in source and synthetic local surfaces in temp."""
    relative = Path(relative).as_posix()
    if relative in {".env", "apps/api/config/application.local.yaml"}:
        return Path(_profile(repo_root).name) / relative
    return repo_root / relative


def environment_surfaces(repo_root: Path) -> tuple[Path, ...]:
    return (repo_root / ".env.example", configuration_surface_path(repo_root, ".env"))


def local_environment_text(repo_root: Path) -> str:
    return configuration_surface_path(repo_root, ".env").read_text(encoding="utf-8")


def local_application_config(repo_root: Path) -> dict[str, Any]:
    return yaml.safe_load(
        configuration_surface_path(
            repo_root,
            "apps/api/config/application.local.yaml",
        ).read_text(encoding="utf-8")
    )


def application_config_surfaces(repo_root: Path) -> tuple[Path, ...]:
    return (
        repo_root / "apps/api/config/application.example.yaml",
        configuration_surface_path(repo_root, "apps/api/config/application.local.yaml"),
    )
