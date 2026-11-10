import pytest
from pydantic import ValidationError

from app.domain.skill_runtime.workbook_copy import CopyCheckV1, CopyCoordinateV1


def check():
    digest = "a" * 64
    return CopyCheckV1(
        original_sha256=digest,
        candidate_sha256=digest,
        plan_sha256=digest,
        change_set_sha256=digest,
        status="no_changes",
        formula_count=0,
        cache_result_state="not_applicable",
        regions=[
            dict(
                sheet="A",
                first_row=1,
                last_row=2,
                first_column=1,
                last_column=2,
                materialized_cell_count=4,
                unchanged_values_sha256=digest,
                unchanged_types_sha256=digest,
                unchanged_formulas_sha256=digest,
                unchanged_styles_sha256=digest,
            )
        ],
        package_parts=[
            dict(
                name="xl/worksheets/sheet1.xml",
                before_sha256=digest,
                after_sha256=digest,
                unchanged_structure_sha256=digest,
            )
        ],
    )


def test_no_changes_and_separate_cache_status_contract():
    value = check()
    assert value.status == "no_changes"
    assert value.cache_changes == ()
    assert value.recalculated is False


@pytest.mark.parametrize(
    "case", ["overlap", "excluded_without_write", "hash_drift", "recalculated"]
)
def test_copy_contract_rejects_false_coverage_and_status(case):
    value = check().model_dump()
    if case == "overlap":
        value["regions"] = value["regions"] * 2
    elif case == "excluded_without_write":
        value["regions"][0]["excluded_writes"] = [
            CopyCoordinateV1(sheet="A", row=2, column=2).model_dump()
        ]
    elif case == "hash_drift":
        value["candidate_sha256"] = "b" * 64
    else:
        value["recalculated"] = True
    with pytest.raises(ValidationError):
        CopyCheckV1.model_validate(value)
