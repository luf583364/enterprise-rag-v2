"""Deterministic order reference for a single requested sales grade."""

import re

from app.domain.db.slots import extract_order_identifiers, mask_order_identifiers

ORDER_GRADE_REFERENCE = "lf_order_grade_reference"
_GRADE_QUESTION = re.compile(
    r"(?:那(?:么)?[，,]?)?(?:请)?(?:帮我)?(?:查询|查一下|查|告诉我)?"
    r"(?P<subject>它|这笔订单|这张订单|该订单|此订单|这个订单|订单号?|销售订单)?"
    r"[：:，,]?(?:的)?(?:是)?(?:什么|哪个|哪种)?(?:产品)?牌号(?:是什么|是哪个)?(?:的|呢|吗)?[？?。！!]*"
)
_ORDER_TOPIC = re.compile(
    r"(?:请)?(?:帮我)?(?:查询|查一下|查|查看|查查)?(?:销售)?订单号?[：:，,]?"
    r"(?:的?(?:关联)?(?:全部)?(?:运单(?:号)?|物流(?:信息|状态)?|销售明细))?[？?。！!]*"
)


def _last_user_query(history) -> str:
    return next(
        (
            turn.content
            for turn in reversed(history)
            if turn.role == "user" and turn.content.strip()
        ),
        "",
    )


def is_order_grade_request(query: str, history=()) -> bool:
    match = _GRADE_QUESTION.fullmatch(re.sub(r"\s+", "", mask_order_identifiers(query)))
    if not match:
        return False
    subject = match.group("subject") or ""
    return bool(
        extract_order_identifiers(query)
        or "订单" in subject
        or extract_order_identifiers(_last_user_query(history))
    )


def order_grade_identifiers(query: str, history=()) -> tuple[str, ...]:
    explicit = extract_order_identifiers(query)
    previous = _last_user_query(history)
    prior_orders = (
        extract_order_identifiers(previous)
        if (
            _ORDER_TOPIC.fullmatch(re.sub(r"\s+", "", mask_order_identifiers(previous)))
            or is_order_grade_request(previous)
        )
        else ()
    )
    candidates = explicit or prior_orders
    return candidates if all(key.startswith("RD") for key in candidates) else ()
