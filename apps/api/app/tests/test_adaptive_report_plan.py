"""Owner deferred derived report Plans; retain the current non-empty narrative gate."""

import pytest
from pydantic import ValidationError

from app.tests.test_execution_loop_delivery_compat_v3 import _report


def test_direct_adaptive_report_remains_refused_until_plan_compatibility_is_approved(monkeypatch):
    with pytest.raises(ValidationError) as rejected:
        _report(monkeypatch, output_shapes=("answer",))
    assert {tuple(error["loc"]) for error in rejected.value.errors()} == {
        ("narratives",),
        ("citation_ids",),
    }
    assert all(error["type"] == "too_short" for error in rejected.value.errors())
