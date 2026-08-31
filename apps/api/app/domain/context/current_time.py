"""Deterministic replies for narrow, trusted current-time questions.

This module deliberately has no model, retrieval, or persistence dependency.
The caller supplies the request timestamp captured at the server boundary so a
reply remains deterministic during replay and cannot drift across midnight.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Asia/Shanghai"
_SHANGHAI = timezone(timedelta(hours=8), name=DEFAULT_TIMEZONE)
_WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")

_DATE_QUESTION_RE = re.compile(
    r"^(?:(?:请问|麻烦(?:问)?|想问(?:一下)?|我想知道|帮我(?:看)?(?:一下)?)?)(?:今天|今日)(?:是)?(?:几号|几日|日期|什么日期)(?:啊|呀|呢)?$"
)
_WEEKDAY_QUESTION_RE = re.compile(
    r"^(?:(?:请问|麻烦(?:问)?|想问(?:一下)?|我想知道|帮我(?:看)?(?:一下)?)?)(?:今天|今日)(?:是)?(?:星期几|周几|礼拜几)(?:啊|呀|呢)?$"
)
_TIME_QUESTION_RE = re.compile(
    r"^(?:(?:请问|麻烦(?:问)?|想问(?:一下)?|我想知道|帮我(?:看)?(?:一下)?)?)(?:现在|当前|此刻)(?:是)?(?:几点|几时|时间)(?:了)?(?:啊|呀|呢)?$"
)


def render_current_time_reply(
    query: str,
    *,
    received_at: datetime,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> str | None:
    """Answer only an unambiguous current date, weekday, or time question.

    ``received_at`` must be captured before routing.  This prevents a retry or
    delayed model invocation from changing the answer for the same request.
    Unknown timezones fail closed and let the normal chat path handle the turn.
    """

    question_kind = _current_time_question_kind(query)
    if question_kind is None or received_at.tzinfo is None or received_at.utcoffset() is None:
        return None
    request_timezone = _resolve_timezone(timezone_name)
    if request_timezone is None:
        return None

    local_time = received_at.astimezone(request_timezone)
    date_text = (
        f"{local_time.year}年{local_time.month}月{local_time.day}日，"
        f"星期{_WEEKDAYS[local_time.weekday()]}"
    )
    if question_kind == "time":
        return f"当前时间是{date_text} {local_time:%H:%M}（中国标准时间）。"
    return f"今天是{date_text}（中国标准时间）。"


def _current_time_question_kind(query: str) -> str | None:
    normalized = re.sub(r"[\s。！!？?，,]+", "", query)
    if _DATE_QUESTION_RE.fullmatch(normalized):
        return "date"
    if _WEEKDAY_QUESTION_RE.fullmatch(normalized):
        return "weekday"
    if _TIME_QUESTION_RE.fullmatch(normalized):
        return "time"
    return None


def _resolve_timezone(name: str) -> tzinfo | None:
    if name == DEFAULT_TIMEZONE:
        # China has no daylight-saving transition.  The fixed offset keeps
        # this answer available in minimal containers without IANA tzdata.
        return _SHANGHAI
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return None
