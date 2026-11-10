import pytest
from app.domain.agent_run.extracted_table import ExtractedTable


def table(**updates):
    return ExtractedTable.model_validate(
        {
            "sheet_name": "任务",
            "columns": ["事项", "负责人"],
            "rows": [
                {
                    "source_ref": "owned",
                    "quote": "整理清单，负责人待定。",
                    "values": ["整理清单", None],
                }
            ],
            **updates,
        }
    )


def test_exact_excerpt_and_unknown():
    assert table().verified_rows({"owned": "整理清单，负责人待定。"}) == [["整理清单", "待确认"]]


def test_existing_explicit_unknown_marker_is_not_a_factual_claim():
    candidate = table(
        rows=[
            {
                "source_ref": "owned",
                "quote": "整理清单，负责人待定。",
                "values": ["整理清单", "待确认"],
            }
        ]
    )
    assert candidate.verified_rows({"owned": "整理清单，负责人待定。"}) == [["整理清单", "待确认"]]


@pytest.mark.parametrize(
    "mutation",
    [
        {"sheet_name": "bad/name"},
        {"columns": ["事项", "事项"]},
        {
            "rows": [
                {
                    "source_ref": "another",
                    "quote": "整理清单，负责人待定。",
                    "values": ["整理清单", None],
                }
            ]
        },
        {
            "rows": [
                {
                    "source_ref": "owned",
                    "quote": "整理清单，负责人待定。",
                    "values": ["整理清单", "张三"],
                }
            ]
        },
        {
            "rows": [
                {"source_ref": "owned", "quote": "整理清单，负责人待定。", "values": ["整理清单"]}
            ]
        },
    ],
)
def test_reject_before_writing(mutation):
    with pytest.raises(ValueError):
        table(**mutation).verified_rows({"owned": "整理清单，负责人待定。"})
