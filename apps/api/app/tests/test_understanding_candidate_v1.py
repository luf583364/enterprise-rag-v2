import pytest
from pydantic import ValidationError

from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.query_routing.intent_taxonomy import IntentFamily, IntentSubtype


def _candidate(**updates) -> UnderstandingCandidate:
    payload = {
        "workspace_candidate": "business",
        "task_candidate": "sales_analysis",
        "intent_families": ["descriptive_analysis"],
        "intent_subtypes": [],
        "deliverable_spec": {"response_mode": "inline_analysis"},
        "confidence": 0.91,
    }
    payload.update(updates)
    return UnderstandingCandidate.model_validate(payload)


def test_candidate_accepts_six_family_classification_and_compound_intents() -> None:
    candidate = _candidate(
        intent_families=["descriptive_analysis", "analytical_delivery"],
        intent_subtypes=["report_delivery"],
    )

    assert candidate.intent_families == (
        IntentFamily.DESCRIPTIVE_ANALYSIS,
        IntentFamily.ANALYTICAL_DELIVERY,
    )
    assert candidate.intent_subtypes == (IntentSubtype.REPORT_DELIVERY,)


def test_candidate_requires_delivery_subtype_for_the_sixth_family() -> None:
    with pytest.raises(ValidationError, match="analytical delivery requires a subtype"):
        _candidate(intent_families=["analytical_delivery"], intent_subtypes=[])


def test_candidate_rejects_delivery_subtype_without_the_sixth_family() -> None:
    with pytest.raises(ValidationError, match="intent subtype requires analytical delivery"):
        _candidate(
            intent_families=["descriptive_analysis"],
            intent_subtypes=["causal_explanation"],
        )


@pytest.mark.parametrize("field", ["intent_families", "intent_subtypes"])
def test_candidate_rejects_duplicate_classification_values(field: str) -> None:
    updates = {
        "intent_families": ["analytical_delivery"],
        "intent_subtypes": ["report_delivery"],
    }
    updates[field] = [updates[field][0], updates[field][0]]

    with pytest.raises(ValidationError, match="must be unique"):
        _candidate(**updates)


def test_candidate_rejects_unknown_intent_and_executable_fields() -> None:
    with pytest.raises(ValidationError):
        _candidate(intent_families=["sql_query"])
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _candidate(tool_parameters={"database": "customer-production"})


def test_other_intent_family_is_an_exclusive_open_class() -> None:
    candidate = _candidate(
        intent_families=["other"],
        task_candidate="understood_new_request",
    )
    assert candidate.intent_families == (IntentFamily.OTHER,)

    with pytest.raises(ValidationError, match="other intent family must be exclusive"):
        _candidate(intent_families=["other", "business_lookup"])


def test_existing_candidate_payloads_remain_compatible_during_flag_off() -> None:
    candidate = UnderstandingCandidate(
        workspace_candidate="knowledge",
        task_candidate="knowledge.question_answer",
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=0.9,
    )

    assert candidate.intent_families == ()
    assert candidate.intent_subtypes == ()


def test_empty_candidate_has_no_invented_intent() -> None:
    candidate = UnderstandingCandidate.empty()

    assert candidate.intent_families == ()
    assert candidate.intent_subtypes == ()


@pytest.mark.parametrize(
    ("report_fields", "expected_kind"),
    (
        (
            {
                "report_kind": "standard",
                "report_family": "sales",
                "report_period": "2026年8月",
                "period_mode": "completed",
            },
            "standard",
        ),
        (
            {
                "report_kind": "ad_hoc",
                "analysis_reference_candidate": "当前分析",
            },
            "ad_hoc",
        ),
    ),
)
def test_report_fields_are_bounded_untrusted_candidates(
    report_fields: dict[str, str], expected_kind: str
) -> None:
    candidate = _candidate(
        intent_families=["analytical_delivery"],
        intent_subtypes=["report_delivery"],
        desired_output="report",
        deliverable_spec={"response_mode": "report_only"},
        **report_fields,
    )

    assert candidate.report_kind == expected_kind
    assert not any(field.startswith("authorized") for field in UnderstandingCandidate.model_fields)


@pytest.mark.parametrize(
    "forbidden_field",
    (
        "report_template",
        "authorized_analysis_output_ref",
        "authorization_granted",
    ),
)
def test_report_candidate_rejects_template_and_authorization_claims(
    forbidden_field: str,
) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _candidate(
            intent_families=["analytical_delivery"],
            intent_subtypes=["report_delivery"],
            **{forbidden_field: "model-controlled"},
        )


def test_report_candidate_rejects_invalid_kind_mode_and_blank_values() -> None:
    with pytest.raises(ValidationError):
        _candidate(report_kind="custom")
    with pytest.raises(ValidationError):
        _candidate(period_mode="rolling")
    with pytest.raises(ValidationError):
        _candidate(report_family="   ")
