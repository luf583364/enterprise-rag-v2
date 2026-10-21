from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.domain.reporting.request_plan_v2 import (
    ReportingPeriodRequestV2,
    resolve_period_selection_v2,
)


@pytest.mark.parametrize(
    ("query", "start", "end", "grain"),
    [
        ("最近一周销售报表", "2026-10-12", "2026-10-19", "day"),
        ("最近一个月销售报告", "2026-09-19", "2026-10-19", "day"),
        ("近一个季度的销售报告", "2026-07-19", "2026-10-19", "month"),
        ("最近半年销售报表", "2026-04-19", "2026-10-19", "month"),
        ("过去一年销售报告", "2025-10-19", "2026-10-19", "month"),
        ("上季度销售报告", "2026-07-01", "2026-10-01", "month"),
        ("上个月销售报告", "2026-09-01", "2026-10-01", "day"),
        ("2025年6月销售月报", "2025-06-01", "2025-07-01", "day"),
        ("本月销售报表", "2026-10-01", "2026-10-19", "day"),
        ("2025年3月销售报告", "2025-03-01", "2025-04-01", "day"),
        ("2025年第二季度销售报告", "2025-04-01", "2025-07-01", "month"),
        ("2025年下半年销售报表", "2025-07-01", "2026-01-01", "month"),
        ("2025年度销售报告", "2025-01-01", "2026-01-01", "month"),
        ("2025-06-03至2025-06-06销售报告", "2025-06-03", "2025-06-07", "day"),
    ],
)
def test_exact_server_anchored_windows(query, start, end, grain):
    period = resolve_period_selection_v2(
        query,
        as_of=datetime(2026, 10, 19, 12, tzinfo=ZoneInfo("Asia/Shanghai")),
        timezone="Asia/Shanghai",
    )
    assert period.period_start == date.fromisoformat(start)
    assert period.period_end_exclusive == date.fromisoformat(end)
    assert period.granularity == grain


def test_calendar_month_clamps_at_month_end_and_never_uses_source_as_of():
    period = resolve_period_selection_v2(
        "最近一个月销售报告",
        as_of=datetime(2024, 3, 31, tzinfo=ZoneInfo("Asia/Shanghai")),
        timezone="Asia/Shanghai",
    )
    assert period.period_start == date(2024, 2, 29)
    assert period.period_end_exclusive == date(2024, 3, 31)


def test_period_contract_rejects_empty_unbounded_or_unversioned_payloads():
    period = resolve_period_selection_v2(
        "最近一周销售报表",
        as_of=datetime(2026, 10, 19, tzinfo=ZoneInfo("Asia/Shanghai")),
        timezone="Asia/Shanghai",
    )
    for updates in (
        {"period_end_exclusive": period.period_start},
        {"period_start": date(2020, 1, 1)},
        {"schema_version": "reporting-period-request.v3"},
    ):
        with pytest.raises(ValidationError):
            ReportingPeriodRequestV2.model_validate({**period.model_dump(), **updates})


def test_explicit_as_of_freezes_the_request_instant_and_default_excludes_today():
    now = datetime(2026, 10, 19, 13, 26, tzinfo=ZoneInfo("Asia/Shanghai"))
    default = resolve_period_selection_v2("本月销售报告", as_of=now, timezone="Asia/Shanghai")
    explicit = resolve_period_selection_v2(
        "本月销售报告，截至目前", as_of=now, timezone="Asia/Shanghai"
    )
    assert default.cutoff_at is None
    assert default.period_end_exclusive == date(2026, 10, 19)
    assert explicit.cutoff_at == now
    assert explicit.period_end_exclusive == date(2026, 10, 20)


def test_weekly_as_of_keeps_current_week_and_rejects_conflicting_completed_week():
    now = datetime(2026, 10, 21, 13, 26, tzinfo=ZoneInfo("Asia/Shanghai"))
    period = resolve_period_selection_v2("销售周报，截至目前", as_of=now, timezone="Asia/Shanghai")
    assert period.period_start == date(2026, 10, 19)
    assert period.cutoff_at == now
    with pytest.raises(ValueError, match="completed period"):
        resolve_period_selection_v2("上周销售报表，截至目前", as_of=now, timezone="Asia/Shanghai")
