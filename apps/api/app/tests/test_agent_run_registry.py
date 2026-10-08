from pathlib import Path

from app.domain.agent_run.registry import AgentRunRegistry


def test_smoke_registry_enables_only_approved_sources_and_capabilities(tmp_path: Path) -> None:
    path = tmp_path / "agent_run.yaml"
    path.write_text(
        """
roles:
  viewer:
    capabilities: [knowledge_search, descriptive_analytics]
    data_policy: {allow_detail: false, allow_export_detail: false}
  analyst:
    capabilities: [knowledge_search, business_lookup, descriptive_analytics, report_generation, export_report]
    data_policy: {allow_detail: true, allow_export_detail: false}
  admin:
    capabilities: [knowledge_search, business_lookup, descriptive_analytics, report_generation, export_report, audit_console, badcase_review, mapping_config, source_binding_config]
    data_policy: {allow_detail: false, allow_export_detail: false}
sources:
  - source_id: kb_default
    source_type: knowledge
    status: enabled
  - source_id: sales_smoke
    source_type: analytics
    status: enabled
  - source_id: customer_sales_prod
    source_type: analytics
    status: draft
entities:
  - entity_id: company-toray
    entity_type: company
    canonical_name: 日本东丽
    aliases: [东丽, Toray]
    source_ids: {sales_smoke: toray}
    status: enabled
""",
        encoding="utf-8",
    )

    registry = AgentRunRegistry.from_yaml(path)

    assert registry.authorization_for("viewer").allowed_capabilities == {
        "knowledge_search",
        "descriptive_analytics",
    }
    assert "business_lookup" not in registry.authorization_for("viewer").allowed_capabilities
    assert registry.analytics_binding("business") is not None
    assert registry.analytics_binding("business").binding_id == "sales_smoke"
    assert registry.knowledge_source_id() == "kb_default"
    assert registry.resolve(["东丽"])[0].entity_id == "company-toray"
    assert registry.resolve(["请分析日本东丽2020年的销售额"])[0].entity_id == "company-toray"


def test_registry_fails_closed_for_unknown_role_draft_source_and_entity_alias_collision(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agent_run.yaml"
    path.write_text(
        """
roles: {}
sources:
  - source_id: customer_sales_prod
    source_type: analytics
    status: draft
entities:
  - entity_id: company-a
    entity_type: company
    canonical_name: 公司A
    aliases: [同名]
    source_ids: {}
    status: enabled
  - entity_id: company-b
    entity_type: company
    canonical_name: 公司B
    aliases: [同名]
    source_ids: {}
    status: draft
""",
        encoding="utf-8",
    )

    registry = AgentRunRegistry.from_yaml(path)

    assert registry.authorization_for("unknown").allowed_capabilities == set()
    assert registry.analytics_binding("business") is None
    assert registry.resolve(["同名"]) == []


def test_committed_smoke_registry_binds_only_owner_approved_local_kb() -> None:
    config_dir = Path(__file__).resolve().parents[2] / "config"
    registry = AgentRunRegistry.from_yaml(config_dir / "agent_run_registry.smoke.yaml")

    source = registry.enabled_source("kb_default")

    assert source is not None
    assert source.display_name == "企业知识库"
    assert source.knowledge_base_ids == {"kb_default", "pdf"}
    assert "kb1" not in source.knowledge_base_ids


def test_committed_smoke_registry_enables_only_exact_lf_analytics_sources() -> None:
    config_dir = Path(__file__).resolve().parents[2] / "config"
    registry = AgentRunRegistry.from_yaml(config_dir / "agent_run_registry.smoke.yaml")

    enabled_analytics = {source.source_id for source in registry.enabled_sources("analytics")}

    assert enabled_analytics == {
        "sales_lf_2024_2025",
        "logistics_lf_2024_2025",
    }
    assert registry.enabled_source("sales_lf_2024_2025").display_name == "销售订单验收数据源"
    assert registry.enabled_source("sales_smoke") is None


def test_example_registry_keeps_lf_analytics_sources_default_off() -> None:
    config_dir = Path(__file__).resolve().parents[2] / "config"
    registry = AgentRunRegistry.from_yaml(config_dir / "agent_run_registry.example.yaml")

    assert registry.enabled_sources("analytics") == ()


def test_public_web_source_exposes_only_the_search_capability() -> None:
    registry = AgentRunRegistry.model_validate(
        {
            "sources": [
                {
                    "source_id": "published-search-release-1",
                    "display_name": "免费网页搜索",
                    "source_type": "public_web",
                    "status": "enabled",
                }
            ],
        }
    )

    source = registry.enabled_sources("public_web")[0]
    assert source.capability_ids() == frozenset({"web_search"})
    assert source.knowledge_base_ids == frozenset()
    assert source.document_ids == frozenset()


def test_committed_registries_allow_temporary_attachment_analysis_without_static_source() -> None:
    config_dir = Path(__file__).resolve().parents[2] / "config"

    for name in ("agent_run_registry.example.yaml", "agent_run_registry.smoke.yaml"):
        registry = AgentRunRegistry.from_yaml(config_dir / name)
        assert all(
            "attachment_full_text_analysis.v1"
            in registry.authorization_for(role).allowed_capabilities
            for role in ("viewer", "analyst", "admin")
        )
        assert registry.enabled_source("temporary-chat-attachment-store-v1") is None


def test_committed_smoke_registry_has_one_public_web_search_source() -> None:
    config_dir = Path(__file__).resolve().parents[2] / "config"
    registry = AgentRunRegistry.from_yaml(config_dir / "agent_run_registry.smoke.yaml")

    sources = registry.enabled_sources("public_web")
    assert len(sources) == 1
    assert sources[0].capability_ids() == frozenset({"web_search"})
