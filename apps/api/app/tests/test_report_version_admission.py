"""Unsupported historical report versions stop before authorization or execution."""

from app.application.reporting.report_request_resolver import (
    AD_HOC_REPORT_VERSION_UNSUPPORTED,
    REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,
    ReportRequestResolver,
)
from app.domain.agent_run.analysis_output_v2 import ANALYSIS_OUTPUT_ENVELOPE_V2
from app.domain.query_routing.query_envelope import (
    AnalysisOutputArtifactRefV2,
    DeliveryPreference,
    QueryEnvelopeV2,
    QueryEnvelopeV3,
)
from app.tests.test_goal_routing_service import _Model, _packet, _service
from app.tests.test_governed_analytics_network_v3 import _network_envelope


def historical_envelope():
    base = _network_envelope("把这个分析生成报告")
    return QueryEnvelopeV3.model_validate(
        {
            **base.model_dump(mode="json"),
            "delivery_preference": {"mode": "report", "stream": True},
            "requested_analysis_output_ref": AnalysisOutputArtifactRefV2(
                artifact_id="analysis",
                artifact_schema_version=ANALYSIS_OUTPUT_ENVELOPE_V2,
                revision=1,
                artifact_hash="a" * 64,
            ).model_dump(mode="json"),
        }
    )


def test_network_historical_report_is_typed_unsupported_before_any_model_or_scope_lookup():
    envelope = historical_envelope()
    result = ReportRequestResolver().resolve(envelope=envelope)
    assert (result.status, result.reason_code) == ("unsupported", AD_HOC_REPORT_VERSION_UNSUPPORTED)
    model = _Model(AssertionError("Unsupported versions must not reach model understanding"))
    routed = _service(model, governed_standard_reports_v1_enabled=True).route(
        packet=_packet(envelope.query_input.raw_query), envelope=envelope
    )
    assert routed.status == "reject" and routed.handling_action == "unsupported"
    assert routed.reason_codes == (AD_HOC_REPORT_VERSION_UNSUPPORTED,)
    assert routed.grant is None and not model.calls
    assert envelope.network_context == historical_envelope().network_context


def test_exact_v2_historical_report_still_requires_its_existing_authorization():
    envelope = QueryEnvelopeV2.model_validate(
        {
            **historical_envelope().model_dump(
                mode="json", exclude={"schema_version", "network_context"}
            ),
            "schema_version": "query-envelope.v2",
        }
    )
    result = ReportRequestResolver().resolve(envelope=envelope)
    assert (result.status, result.reason_code) == (
        "deferred",
        REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,
    )


def test_network_standard_report_does_not_inherit_historical_version_restriction():
    envelope = _network_envelope("生成2025年6月销售月报").model_copy(
        update={"delivery_preference": DeliveryPreference(mode="report", stream=True)}
    )
    result = ReportRequestResolver().resolve(envelope=envelope)
    assert result.status == "resolved" and result.request.kind == "standard"
