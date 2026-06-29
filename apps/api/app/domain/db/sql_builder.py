"""SQL builder (P3, fix package 五).

Builds a *parameterized* query from slots — values bind as params (`%s`), never
f-string interpolation (no injection). Returns None when there is no valid slot
(the guard: the caller refuses instead of scanning). The templates below are
ported from V1's `query_templates` as a STARTING POINT; the table/column names
are business truth — **the owner must confirm the field mapping** before this is
trusted (E1/E3). Target-aware column trimming is per query_type, like V1.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.domain.db.slots import DbQueryType, DbSlots


class SqlQuery(BaseModel):
    sql: str
    params: tuple[str, ...] = ()
    columns: list[str] = Field(default_factory=list)
    query_type: DbQueryType = "unknown"


# Ported from V1 db_qa.py::query_templates — OWNER MUST CONFIRM field mapping.
_TEMPLATES: dict[DbQueryType, dict] = {
    "order_info": {
        "sql": (
            "SELECT `订单号`,`商品分类`,`商品牌号`,`销售价格`,"
            "`客户名称`,`配送量(吨)`,`提货时间` FROM testlink WHERE `订单号`=%s"
        ),
        "columns": [
            "订单号",
            "商品分类",
            "商品牌号",
            "销售价格",
            "客户名称",
            "配送量(吨)",
            "提货时间",
        ],
        "filter_column": "订单号",
    },
    "brand_info": {
        "sql": (
            "SELECT `商品牌号`,`商品分类`,`销售价格`,`库存数量`,"
            "`产地`,`规格`,`质量等级` FROM products WHERE `商品牌号`=%s"
        ),
        "columns": ["商品牌号", "商品分类", "销售价格", "库存数量", "产地", "规格", "质量等级"],
        "filter_column": "商品牌号",
    },
    "order_by_brand": {
        "sql": (
            "SELECT `订单号`,`客户名称`,`配送量(吨)`,`提货时间` FROM testlink "
            "WHERE `商品牌号`=%s ORDER BY `提货时间` DESC LIMIT 10"
        ),
        "columns": ["订单号", "客户名称", "配送量(吨)", "提货时间"],
        "filter_column": "商品牌号",
    },
}


def build_query(slots: DbSlots) -> SqlQuery | None:
    if not slots.has_valid_slot:
        return None  # the no_db_slots guard — never an unfiltered scan
    template = _TEMPLATES.get(slots.query_type)
    if template is None:
        return None
    value = next((v for col, v in slots.filters if col == template["filter_column"]), None)
    if value is None:
        return None
    return SqlQuery(
        sql=template["sql"],
        params=(value,),
        columns=list(template["columns"]),
        query_type=slots.query_type,
    )
