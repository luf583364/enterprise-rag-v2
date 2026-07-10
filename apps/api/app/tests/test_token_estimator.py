from app.domain.tokens import estimator
from app.domain.tokens.estimator import estimate_messages_tokens, estimate_tokens


def test_estimate_tokens_covers_text_families_and_empty_values() -> None:
    chinese = estimate_tokens("东华能源碳纤维")
    ascii_text = estimate_tokens("Donghua Energy 2026")
    mixed = estimate_tokens("东华 Energy 2026")

    assert chinese > 0
    assert ascii_text > 0
    assert mixed > 0
    assert estimate_tokens("") == 0
    assert estimate_tokens(None) == 0  # type: ignore[arg-type]
    assert estimate_tokens("    ") == 1


def test_estimate_tokens_is_monotonic() -> None:
    assert estimate_tokens("东华能源碳纤维产品规格") >= estimate_tokens("东华能源")
    assert estimate_tokens("a longer ASCII sentence") >= estimate_tokens("ASCII")


def test_estimate_messages_tokens_adds_fixed_overhead_per_part() -> None:
    parts = ["东华能源", "SCF35 120K"]

    assert estimate_messages_tokens(parts) == sum(estimate_tokens(part) for part in parts) + (
        len(parts) * estimator._MESSAGE_OVERHEAD_TOKENS
    )
    assert estimate_messages_tokens([]) == 0
    assert estimate_messages_tokens(None) == 0  # type: ignore[arg-type]


def test_estimator_documents_calibration_and_named_ratios() -> None:
    module_doc = estimator.__doc__ or ""

    assert estimator._CJK_TOKENS_PER_CHAR > 0
    assert estimator._OTHER_TOKENS_PER_CHAR > 0
    assert "误差约 ±25%" in module_doc
    assert "estimate" in module_doc.lower()
    assert "校准" in module_doc
