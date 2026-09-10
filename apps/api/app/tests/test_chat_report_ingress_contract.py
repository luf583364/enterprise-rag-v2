from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.chat import ChatRequest


def _historical_ref() -> dict[str, object]:
    return {
        "artifact_id": "analysis-output-42",
        "artifact_schema_version": "analysis-output-envelope.v2",
        "revision": 3,
        "artifact_hash": "a" * 64,
    }


def test_legacy_chat_request_defaults_to_answer_without_historical_ref() -> None:
    request = ChatRequest(message="普通问题")

    assert request.delivery_preference == "answer"
    assert request.requested_analysis_output_ref is None


@pytest.mark.parametrize("preference", ["answer", "analysis", "report"])
def test_chat_request_accepts_only_explicit_delivery_preferences(preference: str) -> None:
    request = ChatRequest(message="生成内容", delivery_preference=preference)

    assert request.delivery_preference == preference

    with pytest.raises(ValidationError):
        ChatRequest(message="生成内容", delivery_preference="pdf")


def test_report_request_accepts_one_untrusted_exact_historical_analysis_ref() -> None:
    request = ChatRequest(
        message="把这个历史分析做成报告",
        delivery_preference="report",
        requested_analysis_output_ref=_historical_ref(),
    )

    assert request.requested_analysis_output_ref is not None
    assert request.requested_analysis_output_ref.artifact_id == "analysis-output-42"
    assert request.requested_analysis_output_ref.revision == 3
    assert request.requested_analysis_output_ref.artifact_hash == "a" * 64


@pytest.mark.parametrize("preference", ["answer", "analysis"])
def test_historical_analysis_ref_requires_report_delivery(preference: str) -> None:
    with pytest.raises(
        ValidationError,
        match="historical AnalysisOutput selection requires report delivery",
    ):
        ChatRequest(
            message="使用历史分析",
            delivery_preference=preference,
            requested_analysis_output_ref=_historical_ref(),
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [("revision", 0), ("artifact_hash", "not-a-sha256"), ("artifact_schema_version", "")],
)
def test_historical_analysis_ref_rejects_invalid_versioned_identity(
    field: str,
    value: object,
) -> None:
    ref = {**_historical_ref(), field: value}
    with pytest.raises(ValidationError):
        ChatRequest(
            message="使用历史分析",
            delivery_preference="report",
            requested_analysis_output_ref=ref,
        )


def test_chat_ingress_has_no_export_format_field() -> None:
    assert "format" not in ChatRequest.model_fields
    assert "export_formats" not in ChatRequest.model_fields
