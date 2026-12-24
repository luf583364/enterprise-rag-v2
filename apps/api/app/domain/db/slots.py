"""Deterministic DB slot extraction for governed queries.

Business identifiers are hard guards (iron law #5): order/express numbers are
never overridden by model output and never interpolated into SQL.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

DbQueryType = Literal[
    "sales_order",
    "express_order",
    "express_by_order",
    "express_by_driver",
    "order_info",
    "brand_info",
    "order_by_brand",
    "unknown",
]

_ORDER_RE = re.compile(r"(?<![A-Za-z0-9])(?:RD|EP)\d{8,16}(?![A-Za-z0-9])", re.IGNORECASE)
_DRIVER_NAME_RE = re.compile(
    r"司机(?:姓名)?(?:为|是|叫|[:：])?\s*"
    r"(?P<driver_name>[A-Za-z\u4e00-\u9fff·]{2,40}?)"
    r"(?=的?(?:运单|运输|配送|记录)|[，,\s]|$)",
    re.IGNORECASE,
)
_LOGISTICS_KEYWORDS = (
    "\u7269\u6d41",  # logistics
    "\u8fd0\u5355",  # express waybill
    "\u53d1\u8d27",  # shipment
    "\u5230\u54ea",  # where is it
    "\u627f\u8fd0",  # carrier
)

# A brand is only a selector. Oracle range use requires the separate approved typed contract.
_BRAND_END = r"(?![A-Za-z0-9]|\s*[年月日])"
_BRAND_KEYWORD_RE = re.compile(
    r"(?:\u724c\u53f7|\u4ea7\u54c1\u724c\u53f7|\u5546\u54c1\u724c\u53f7|"
    r"\u578b\u53f7|\u4ea7\u54c1\u578b\u53f7)[:\uff1a\s]*"
    r"(?P<brand>[\u4e00-\u9fffA-Z]{1,8}[-\uff0d]?\d{1,6}[A-Z]?)" + _BRAND_END,
    re.IGNORECASE,
)
# An implicit Chinese prefix may be the verb immediately before a numeric
# calendar expression. Do not claim its year as a product. Explicit selectors
# above and alphanumeric product codes keep precedence; dates are resolved later.
_BRAND_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Z]{1,4}|[\u4e00-\u9fff]{1,6}"
    r"(?!(?:19|20)\d{2}\s*[-./]\s*\d{1,2}(?![A-Za-z0-9])))[-\uff0d]?"
    r"\d{2,5}[A-Z]?" + _BRAND_END,
    re.IGNORECASE,
)
_ORDER_KEYWORDS = (
    "\u8ba2\u5355",
    "\u63d0\u8d27",
    "\u914d\u9001",
    "\u5ba2\u6237",
)
_SALES_RECORD_TERMS = ("销售记录", "销售明细", "销售流水", "成交记录", "成交明细")
_BRAND_KEYWORDS = (
    "\u724c\u53f7",
    "\u4ea7\u54c1\u724c\u53f7",
    "\u5546\u54c1\u724c\u53f7",
    "\u578b\u53f7",
    "\u4ea7\u54c1\u578b\u53f7",
    "\u5e93\u5b58",
)


def extract_order_identifiers(query: str) -> tuple[str, ...]:
    """Return all order/express identifiers using the same guard as extract_slots."""

    return tuple(dict.fromkeys(match.group(0).upper() for match in _ORDER_RE.finditer(query)))


def mask_order_identifiers(query: str) -> str:
    """Keep non-identifier text in place for independent time parsing."""

    return _ORDER_RE.sub(lambda match: " " * len(match.group(0)), query)


def extract_brand_identifiers(query: str) -> tuple[str, ...]:
    """Reuse the deterministic selector grammar, retaining all explicitly named products."""
    text = mask_order_identifiers(query)
    explicit = tuple(_BRAND_KEYWORD_RE.finditer(text))
    matches = [
        *explicit,
        *(
            m
            for m in _BRAND_RE.finditer(text)
            if not any(e.start() <= m.start() and m.end() <= e.end() for e in explicit)
        ),
    ]
    return tuple(
        dict.fromkeys(
            (m.groupdict().get("brand") or m.group(0)).upper().replace("\uff0d", "-")
            for m in sorted(matches, key=lambda m: m.start())
        )
    )


class DbSlots(BaseModel):
    raw_query: str
    order_number: str | None = None
    express_no: str | None = None
    brand_number: str | None = None
    driver_name: str | None = None
    query_type: DbQueryType = "unknown"
    filters: list[tuple[str, str]] = Field(default_factory=list)

    @property
    def has_valid_slot(self) -> bool:
        return bool(self.filters)

    @property
    def is_record_range(self) -> bool:
        """A grade identifies a set of order rows, not one RD document."""
        return bool(self.brand_number) and (
            self.query_type == "order_by_brand"
            or self.query_type == "brand_info"
            and any(term in self.raw_query for term in _SALES_RECORD_TERMS)
        )


def extract_slots(query: str) -> DbSlots:
    text = query.strip()
    order_match = _ORDER_RE.search(text)
    if order_match:
        identifier = order_match.group(0).upper()
        if identifier.startswith("EP"):
            return DbSlots(
                raw_query=text,
                express_no=identifier,
                query_type="express_order",
                filters=[("EXPRESSNUM", identifier)],
            )

        if _has_logistics_intent(text):
            return DbSlots(
                raw_query=text,
                order_number=identifier,
                query_type="express_by_order",
                filters=[("ORDERNUMS", identifier)],
            )

        return DbSlots(
            raw_query=text,
            order_number=identifier,
            query_type="sales_order",
            filters=[("ORDERNUM", identifier)],
        )

    driver_match = _DRIVER_NAME_RE.search(text)
    if driver_match:
        driver_name = driver_match.group("driver_name").strip()
        return DbSlots(
            raw_query=text,
            driver_name=driver_name,
            query_type="express_by_driver",
            filters=[("DRIVERNAME", driver_name)],
        )
    if "司机" in text:
        return DbSlots(raw_query=text, query_type="express_by_driver")

    brand_match = _BRAND_KEYWORD_RE.search(text) or _BRAND_RE.search(text)
    if brand_match:
        brand = (brand_match.groupdict().get("brand") or brand_match.group(0)).upper()
        brand = brand.replace("\uff0d", "-")
        wants_orders = any(keyword in text for keyword in _ORDER_KEYWORDS)
        return DbSlots(
            raw_query=text,
            brand_number=brand,
            query_type="order_by_brand" if wants_orders else "brand_info",
            filters=[("brand_number", brand)],
        )

    if any(keyword in text for keyword in _LOGISTICS_KEYWORDS):
        return DbSlots(raw_query=text, query_type="express_order")
    if any(keyword in text for keyword in _ORDER_KEYWORDS):
        return DbSlots(raw_query=text, query_type="sales_order")
    if any(keyword in text for keyword in _BRAND_KEYWORDS):
        return DbSlots(raw_query=text, query_type="brand_info")

    return DbSlots(raw_query=text, query_type="unknown")


def _has_logistics_intent(text: str) -> bool:
    return any(keyword in text for keyword in _LOGISTICS_KEYWORDS)
