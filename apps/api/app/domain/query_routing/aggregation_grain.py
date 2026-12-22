"""Explicit grouping grain, distinct from the requested calendar date range."""

import re

_GRAINS = {
    "day": re.compile(r"(?:按|每|逐)(?:天|日)|\bdaily\b", re.I),
    "week": re.compile(r"(?:按|每|逐)(?:周|星期)|\bweekly\b", re.I),
    "month": re.compile(r"(?:按|每|逐)(?:个月|月)|\bmonthly\b", re.I),
    "quarter": re.compile(r"(?:按|每|逐)(?:个季度|季度|季)|\bquarterly\b", re.I),
    "year": re.compile(r"(?:按|每|逐)(?:年|年度)|\b(?:yearly|annually)\b", re.I),
}


def requested_time_grains(query: str) -> frozenset[str]:
    return frozenset(grain for grain, pattern in _GRAINS.items() if pattern.search(query))
