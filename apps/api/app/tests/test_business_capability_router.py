from app.application.data_services.business_service import BusinessCapabilityRouter


def test_report_generation_requires_explicit_generation_action():
    router = BusinessCapabilityRouter()

    assert router.resolve("生成上个月销售月报") == "report_generation"
    assert router.resolve("导出本季度经营报告") == "report_generation"


def test_report_document_reference_is_not_a_report_generation_command():
    router = BusinessCapabilityRouter()

    assert router.resolve("聚丙烯20250316周报的内容") == "general_chat"
    assert router.resolve("总结2025年销售周报") == "general_chat"


def test_workspace_and_compatibility_routes_share_identifier_boundaries():
    from app.domain.workspace.intent_router import WorkspaceIntentRouter

    workspace = WorkspaceIntentRouter()
    business = BusinessCapabilityRouter()
    for reference in ("rd12345678", "SM0123456789", "RD1234567890123456"):
        assert workspace.resolve(reference).route == "analytics"
        assert business.resolve(reference) == "business_lookup"
    for invalid in ("RD1234567", "SM123456789", "RD12345678901234567", "XRD12345678"):
        assert "BUSINESS_IDENTIFIER_SIGNAL" not in workspace.resolve(invalid).reason_codes
        assert business.resolve(invalid) == "general_chat"
