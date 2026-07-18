from app.domain.agent_run.delivery import DeliveryBundle, InlinePresentation, ReportReference


def test_report_failure_leaves_inline_analysis_as_partial_ready() -> None:
    bundle = DeliveryBundle(
        status="partial_ready",
        inline=InlinePresentation(summary="已验证分析", claim_texts=[]),
        report=ReportReference(job_id="job-1", status="failed", error_code="RENDER_FAILED"),
    )

    assert bundle.status == "partial_ready"
    assert bundle.inline.summary == "已验证分析"
    assert bundle.report.status == "failed"
