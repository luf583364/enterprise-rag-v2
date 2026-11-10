import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))
from skills_v1_table_fixtures import deterministic_check


@pytest.mark.parametrize("case", ["concat", "multi_enrich", "reconcile", "reconcile_mixed"])
def test_representative_real_probe_fixture_before_model(case):
    result = deterministic_check(case)
    assert result["summary"]["output_rows"] == (
        13 if case == "concat" else 8 if case == "reconcile_mixed" else 6
    )
