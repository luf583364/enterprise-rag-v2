"""DB slot extraction (P3, fix package 五 — splits V1's `_parse_flexible_query`).

The slot guard in DTO form: `has_valid_slot` is False unless a real filter was
found (order number / brand). The DB service refuses (`no_db_slots`) when False,
never a full-table scan (V1's db_query_guard). Order-number extraction is the
clean deterministic case (`RD\\d{8,16}`); robust CJK 牌号 extraction + an LLM
fallback are the Codex/seam part (承接 E4) — this layer never guesses a value.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

DbQueryType = Literal["order_info", "brand_info", "order_by_brand", "unknown"]

# order number, e.g. RD0792504250068 (V1 RD\d{8,16}) — never overridden by model
_ORDER_RE = re.compile(r"RD\d{8,16}", re.IGNORECASE)
# Product model / brand tokens. Order numbers stay above this guard and win.
_BRAND_KEYWORD_RE = re.compile(
    r"(?:\u724c\u53f7|\u4ea7\u54c1\u724c\u53f7|\u5546\u54c1\u724c\u53f7|"
    r"\u578b\u53f7|\u4ea7\u54c1\u578b\u53f7)[:\uff1a\s]*"
    r"(?P<brand>[\u4e00-\u9fffA-Z]{1,8}[-\uff0d]?\d{1,6}[A-Z]?)",
    re.IGNORECASE,
)
_BRAND_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Z]{1,4}|[\u4e00-\u9fff]{1,6})[-\uff0d]?"
    r"\d{2,5}[A-Z]?(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_ORDER_KEYWORDS = ("订单", "提货", "配送", "客户")
_BRAND_KEYWORDS = ("牌号", "产品牌号", "商品牌号", "型号", "产品型号", "库存")


class DbSlots(BaseModel):
    raw_query: str
    order_number: str | None = None
    brand_number: str | None = None
    query_type: DbQueryType = "unknown"
    # (column, value) — parameterized; the SQL builder binds these, never f-strings
    filters: list[tuple[str, str]] = Field(default_factory=list)

    @property
    def has_valid_slot(self) -> bool:
        return bool(self.filters)


def extract_slots(query: str) -> DbSlots:
    text = query.strip()
    order_match = _ORDER_RE.search(text)
    if order_match:
        order = order_match.group(0).upper()
        return DbSlots(
            raw_query=text,
            order_number=order,
            query_type="order_info",
            filters=[("订单号", order)],
        )

    brand_match = _BRAND_KEYWORD_RE.search(text) or _BRAND_RE.search(text)
    if brand_match:
        brand = (brand_match.groupdict().get("brand") or brand_match.group(0)).upper()
        brand = brand.replace("－", "-")
        wants_orders = any(k in text for k in _ORDER_KEYWORDS)
        return DbSlots(
            raw_query=text,
            brand_number=brand,
            query_type="order_by_brand" if wants_orders else "brand_info",
            filters=[("商品牌号", brand)],
        )

    if any(k in text for k in _ORDER_KEYWORDS):
        return DbSlots(raw_query=text, query_type="order_info")
    if any(k in text for k in _BRAND_KEYWORDS):
        return DbSlots(raw_query=text, query_type="brand_info")

    return DbSlots(raw_query=text, query_type="unknown")
