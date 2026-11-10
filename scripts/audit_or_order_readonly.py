"""Read-only production audit helper for DISSUSER.OR_ORDER.

Credentials are loaded from the repository .env and are never printed. The
Oracle transaction is explicitly marked read-only before any catalog or data
query runs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import oracledb
from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = REPO_ROOT / ".env"
DEFAULT_HOST = "172.16.1.107"
DEFAULT_PORT = 1521
DEFAULT_SERVICE = "diss2"
TABLE_NAME = "OR_ORDER"


def main() -> None:
    args = parse_args()
    if args.action == "runtime":
        payload = asyncio.run(inspect_current_runtime())
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=json_default))
        return

    env = dotenv_values(ENV_FILE)
    user = require_env(env, "SALES_DB_USER")
    password = require_env(env, "SALES_DB_PASSWORD")
    if user.strip().lower() in {"sys", "system"}:
        raise SystemExit("refusing SYS/SYSTEM credentials")

    client_dir = (
        env.get("ORACLE_CLIENT_LIB_DIR") or env.get("ORACLE_INSTANT_CLIENT_PATH") or ""
    ).strip()
    if client_dir:
        oracledb.init_oracle_client(lib_dir=client_dir)
    oracledb.defaults.fetch_decimals = True

    dsn = f"{args.host}:{args.port}/{args.service}"
    connection = oracledb.connect(user=user, password=password, dsn=dsn)
    try:
        cursor = connection.cursor()
        cursor.execute("SET TRANSACTION READ ONLY")
        actions = {
            "probe": probe,
            "schema": inspect_schema,
            "product-schema": inspect_product_schema,
            "related": inspect_related_tables,
            "profile": profile_sales_data,
            "formula": inspect_amount_formulas,
            "dimensions": inspect_dimensions,
            "engine": validate_statistical_engine,
        }
        payload = actions[args.action](cursor)
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=json_default))
    finally:
        connection.rollback()
        connection.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=(
            "probe",
            "schema",
            "product-schema",
            "related",
            "profile",
            "formula",
            "dimensions",
            "engine",
            "runtime",
        ),
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", default=DEFAULT_PORT, type=int)
    parser.add_argument("--service", default=DEFAULT_SERVICE)
    return parser.parse_args()


def require_env(env: dict[str, str | None], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        raise SystemExit(f"missing required environment variable: {key}")
    return value


def probe(cursor: oracledb.Cursor) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'),
               SYS_CONTEXT('USERENV', 'SERVICE_NAME'),
               SYS_CONTEXT('USERENV', 'DB_NAME')
        FROM DUAL
        """
    )
    schema, service, database = cursor.fetchone()
    return {
        "connected": True,
        "transaction": "read_only",
        "schema": schema,
        "service": service,
        "database": database,
        "driver_mode": "thin" if oracledb.is_thin_mode() else "thick",
    }


def inspect_schema(cursor: oracledb.Cursor) -> dict[str, Any]:
    return inspect_table_schema(cursor, TABLE_NAME)


def inspect_product_schema(cursor: oracledb.Cursor) -> dict[str, Any]:
    return inspect_table_schema(cursor, "OR_ORDERPRODUCT")


def inspect_table_schema(cursor: oracledb.Cursor, table_name: str) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT OWNER, NUM_ROWS, LAST_ANALYZED
        FROM ALL_TABLES
        WHERE TABLE_NAME = :table_name
        ORDER BY OWNER
        """,
        table_name=table_name,
    )
    tables = [
        {"owner": owner, "estimated_rows": num_rows, "last_analyzed": last_analyzed}
        for owner, num_rows, last_analyzed in cursor.fetchall()
    ]
    if not tables:
        return {"table": table_name, "found": False, "tables": []}

    owner = next(
        (item["owner"] for item in tables if item["owner"] == "DISSUSER"),
        tables[0]["owner"],
    )
    cursor.execute(
        """
        SELECT COLUMN_ID, COLUMN_NAME, DATA_TYPE, DATA_LENGTH,
               DATA_PRECISION, DATA_SCALE, NULLABLE
        FROM ALL_TAB_COLUMNS
        WHERE OWNER = :owner AND TABLE_NAME = :table_name
        ORDER BY COLUMN_ID
        """,
        owner=owner,
        table_name=table_name,
    )
    columns = [
        {
            "position": position,
            "name": name,
            "type": data_type,
            "length": length,
            "precision": precision,
            "scale": scale,
            "nullable": nullable == "Y",
        }
        for position, name, data_type, length, precision, scale, nullable in cursor.fetchall()
    ]

    cursor.execute(
        """
        SELECT CONSTRAINT_NAME, CONSTRAINT_TYPE, COLUMN_NAME, POSITION,
               R_OWNER, R_CONSTRAINT_NAME
        FROM (
            SELECT c.CONSTRAINT_NAME, c.CONSTRAINT_TYPE, cc.COLUMN_NAME,
                   cc.POSITION, c.R_OWNER, c.R_CONSTRAINT_NAME
            FROM ALL_CONSTRAINTS c
            LEFT JOIN ALL_CONS_COLUMNS cc
              ON cc.OWNER = c.OWNER
             AND cc.CONSTRAINT_NAME = c.CONSTRAINT_NAME
             AND cc.TABLE_NAME = c.TABLE_NAME
            WHERE c.OWNER = :owner AND c.TABLE_NAME = :table_name
        )
        ORDER BY CONSTRAINT_NAME, POSITION
        """,
        owner=owner,
        table_name=table_name,
    )
    constraints = [
        {
            "name": name,
            "type": constraint_type,
            "column": column,
            "position": position,
            "referenced_owner": referenced_owner,
            "referenced_constraint": referenced_constraint,
        }
        for (
            name,
            constraint_type,
            column,
            position,
            referenced_owner,
            referenced_constraint,
        ) in cursor.fetchall()
    ]

    return {
        "table": f"{owner}.{table_name}",
        "found": True,
        "tables": tables,
        "columns": columns,
        "constraints": constraints,
    }


def inspect_related_tables(cursor: oracledb.Cursor) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT TABLE_NAME, NUM_ROWS, LAST_ANALYZED
        FROM ALL_TABLES
        WHERE OWNER = 'DISSUSER'
          AND (
            TABLE_NAME LIKE 'OR_ORDER%'
            OR TABLE_NAME LIKE '%ORDERDETAIL%'
            OR TABLE_NAME LIKE '%ORDERITEM%'
          )
        ORDER BY TABLE_NAME
        """
    )
    tables = [
        {
            "name": table_name,
            "estimated_rows": num_rows,
            "last_analyzed": last_analyzed,
        }
        for table_name, num_rows, last_analyzed in cursor.fetchall()
    ]
    table_names = [table["name"] for table in tables]
    columns: list[dict[str, Any]] = []
    if table_names:
        bind_names = ", ".join(f":table_{index}" for index in range(len(table_names)))
        binds = {f"table_{index}": name for index, name in enumerate(table_names)}
        cursor.execute(
            f"""
            SELECT TABLE_NAME, COLUMN_ID, COLUMN_NAME, DATA_TYPE,
                   DATA_PRECISION, DATA_SCALE, NULLABLE
            FROM ALL_TAB_COLUMNS
            WHERE OWNER = 'DISSUSER'
              AND TABLE_NAME IN ({bind_names})
              AND REGEXP_LIKE(
                COLUMN_NAME,
                'ORDER|PRODUCT|GOODS|AMOUNT|PRICE|UNIT|QUANTITY|NUM|WEIGHT',
                'i'
              )
            ORDER BY TABLE_NAME, COLUMN_ID
            """,
            binds,
        )
        columns = [
            {
                "table": table_name,
                "position": position,
                "name": column_name,
                "type": data_type,
                "precision": precision,
                "scale": scale,
                "nullable": nullable == "Y",
            }
            for (
                table_name,
                position,
                column_name,
                data_type,
                precision,
                scale,
                nullable,
            ) in cursor.fetchall()
        ]
    return {"tables": tables, "relevant_columns": columns}


def profile_sales_data(cursor: oracledb.Cursor) -> dict[str, Any]:
    coverage = query_one(
        cursor,
        """
        SELECT COUNT(*) AS ROW_COUNT,
               COUNT(DISTINCT ORDERID) AS DISTINCT_ORDER_IDS,
               COUNT(DISTINCT ORDERNUM) AS DISTINCT_ORDER_NUMS,
               MIN(ORDERDATE) AS MIN_ORDER_DATE,
               MAX(ORDERDATE) AS MAX_ORDER_DATE,
               SUM(TOTALAMOUNT) AS TOTAL_AMOUNT_SUM,
               SUM(REALTOTALPRICE) AS REAL_TOTAL_PRICE_SUM
        FROM DISSUSER.OR_ORDER
        """,
    )
    yearly_all = query_all(
        cursor,
        """
        SELECT TO_CHAR(ORDERDATE, 'YYYY') AS YEAR,
               COUNT(*) AS ORDER_ROWS,
               COUNT(DISTINCT ORDERID) AS ORDER_COUNT,
               SUM(TOTALAMOUNT) AS TOTAL_AMOUNT_SUM,
               SUM(REALTOTALPRICE) AS REAL_TOTAL_PRICE_SUM
        FROM DISSUSER.OR_ORDER
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
        GROUP BY TO_CHAR(ORDERDATE, 'YYYY')
        ORDER BY YEAR
        """,
    )
    yearly_completed = query_all(
        cursor,
        """
        SELECT TO_CHAR(ORDERDATE, 'YYYY') AS YEAR,
               COUNT(DISTINCT ORDERID) AS ORDER_COUNT,
               SUM(TOTALAMOUNT) AS TOTAL_AMOUNT_SUM,
               SUM(REALTOTALPRICE) AS REAL_TOTAL_PRICE_SUM,
               ROUND(
                   SUM(REALTOTALPRICE) / NULLIF(COUNT(DISTINCT ORDERID), 0),
                   2
               ) AS AVG_ORDER_VALUE
        FROM DISSUSER.OR_ORDER
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
          AND ORDERSTATE = 5
        GROUP BY TO_CHAR(ORDERDATE, 'YYYY')
        ORDER BY YEAR
        """,
    )
    monthly_completed_2020 = query_all(
        cursor,
        """
        SELECT TO_CHAR(ORDERDATE, 'YYYY-MM') AS MONTH,
               COUNT(DISTINCT ORDERID) AS ORDER_COUNT,
               SUM(REALTOTALPRICE) AS SALES_AMOUNT,
               ROUND(
                   SUM(REALTOTALPRICE) / NULLIF(COUNT(DISTINCT ORDERID), 0),
                   2
               ) AS AVG_ORDER_VALUE
        FROM DISSUSER.OR_ORDER
        WHERE ORDERDATE >= DATE '2020-01-01'
          AND ORDERDATE < DATE '2021-01-01'
          AND ORDERSTATE = 5
        GROUP BY TO_CHAR(ORDERDATE, 'YYYY-MM')
        ORDER BY MONTH
        """,
    )
    state_distribution = query_all(
        cursor,
        """
        SELECT ORDERSTATE,
               COUNT(*) AS ORDER_COUNT,
               SUM(TOTALAMOUNT) AS TOTAL_AMOUNT_SUM,
               SUM(REALTOTALPRICE) AS REAL_TOTAL_PRICE_SUM
        FROM DISSUSER.OR_ORDER
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
        GROUP BY ORDERSTATE
        ORDER BY ORDERSTATE
        """,
    )
    type_distribution = query_all(
        cursor,
        """
        SELECT ORDERTYPE,
               COUNT(*) AS ORDER_COUNT,
               SUM(REALTOTALPRICE) AS REAL_TOTAL_PRICE_SUM
        FROM DISSUSER.OR_ORDER
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
        GROUP BY ORDERTYPE
        ORDER BY ORDERTYPE
        """,
    )
    quality = query_one(
        cursor,
        """
        SELECT
            SUM(CASE WHEN TOTALAMOUNT < 0 THEN 1 ELSE 0 END)
                AS NEGATIVE_TOTAL_AMOUNT_ROWS,
            SUM(CASE WHEN TOTALAMOUNT = 0 THEN 1 ELSE 0 END)
                AS ZERO_TOTAL_AMOUNT_ROWS,
            SUM(CASE WHEN REALTOTALPRICE < 0 THEN 1 ELSE 0 END)
                AS NEGATIVE_REAL_PRICE_ROWS,
            SUM(CASE WHEN REALTOTALPRICE = 0 THEN 1 ELSE 0 END)
                AS ZERO_REAL_PRICE_ROWS,
            SUM(CASE WHEN PROVINCENAME IS NULL THEN 1 ELSE 0 END)
                AS NULL_PROVINCE_ROWS,
            SUM(CASE WHEN CITYNAME IS NULL THEN 1 ELSE 0 END)
                AS NULL_CITY_ROWS,
            SUM(CASE WHEN FINISHDATE IS NULL AND ORDERSTATE = 5 THEN 1 ELSE 0 END)
                AS COMPLETED_NO_FINISH_ROWS
        FROM DISSUSER.OR_ORDER
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
        """,
    )
    duplicate_order_nums = query_one(
        cursor,
        """
        SELECT COUNT(*) AS DUPLICATE_GROUPS,
               NVL(SUM(GROUP_SIZE - 1), 0) AS EXCESS_ROWS
        FROM (
            SELECT ORDERNUM, COUNT(*) AS GROUP_SIZE
            FROM DISSUSER.OR_ORDER
            GROUP BY ORDERNUM
            HAVING COUNT(*) > 1
        )
        """,
    )
    product_profile = query_one(
        cursor,
        """
        SELECT COUNT(*) AS PRODUCT_ROWS,
               COUNT(DISTINCT ORDERID) AS ORDERS_WITH_PRODUCTS,
               COUNT(DISTINCT PRODUCTID) AS PRODUCT_COUNT,
               COUNT(DISTINCT MEASUREUNIT) AS UNIT_COUNT,
               SUM(CASE WHEN SALEPRICE IS NULL THEN 1 ELSE 0 END)
                   AS NULL_SALE_PRICE_ROWS,
               SUM(CASE WHEN SALEAMOUNT < 0 THEN 1 ELSE 0 END)
                   AS NEGATIVE_SALE_AMOUNT_ROWS,
               SUM(CASE WHEN SALEAMOUNT = 0 THEN 1 ELSE 0 END)
                   AS ZERO_SALE_AMOUNT_ROWS
        FROM DISSUSER.OR_ORDERPRODUCT
        """,
    )
    unit_distribution = query_all(
        cursor,
        """
        SELECT MEASUREUNIT,
               COUNT(*) AS PRODUCT_ROWS,
               SUM(SALECOUNT) AS SALE_COUNT_SUM,
               SUM(SALEAMOUNT) AS SALE_AMOUNT_SUM
        FROM DISSUSER.OR_ORDERPRODUCT p
        JOIN DISSUSER.OR_ORDER o ON o.ORDERID = p.ORDERID
        WHERE o.ORDERDATE >= DATE '2018-01-01'
          AND o.ORDERDATE < DATE '2023-01-01'
          AND o.ORDERSTATE = 5
        GROUP BY MEASUREUNIT
        ORDER BY MEASUREUNIT
        """,
    )
    reconciliation = query_one(
        cursor,
        """
        WITH PRODUCT_TOTALS AS (
            SELECT ORDERID,
                   COUNT(*) AS LINE_COUNT,
                   SUM(SALEAMOUNT) AS SALE_AMOUNT_SUM,
                   SUM(SALECOUNT) AS SALE_COUNT_SUM,
                   SUM(SALEAMOUNT * NVL(SALEPRICE, 0)) AS EXTENDED_PRICE_SUM
            FROM DISSUSER.OR_ORDERPRODUCT
            GROUP BY ORDERID
        )
        SELECT COUNT(*) AS HEADER_ROWS,
               SUM(CASE WHEN p.ORDERID IS NULL THEN 1 ELSE 0 END)
                   AS HEADERS_WITHOUT_PRODUCTS,
               SUM(CASE WHEN ABS(o.TOTALAMOUNT - p.SALE_AMOUNT_SUM) <= 0.001
                        THEN 1 ELSE 0 END)
                   AS TOTAL_MATCHES_SALE_AMOUNT,
               SUM(CASE WHEN ABS(o.TOTALAMOUNT - p.SALE_COUNT_SUM) <= 0.001
                        THEN 1 ELSE 0 END)
                   AS TOTAL_MATCHES_SALE_COUNT,
               SUM(CASE WHEN ABS(o.REALTOTALPRICE - p.EXTENDED_PRICE_SUM) <= 0.01
                        THEN 1 ELSE 0 END)
                   AS PRICE_MATCHES_EXTENDED_PRICE,
               ROUND(AVG(p.LINE_COUNT), 3) AS AVG_LINES_PER_ORDER
        FROM DISSUSER.OR_ORDER o
        LEFT JOIN PRODUCT_TOTALS p ON p.ORDERID = o.ORDERID
        WHERE o.ORDERDATE >= DATE '2018-01-01'
          AND o.ORDERDATE < DATE '2023-01-01'
        """,
    )
    top_regions_completed = query_all(
        cursor,
        """
        SELECT *
        FROM (
            SELECT NVL(PROVINCENAME, '未知区域') AS REGION,
                   COUNT(DISTINCT ORDERID) AS ORDER_COUNT,
                   SUM(REALTOTALPRICE) AS SALES_AMOUNT
            FROM DISSUSER.OR_ORDER
            WHERE ORDERDATE >= DATE '2018-01-01'
              AND ORDERDATE < DATE '2023-01-01'
              AND ORDERSTATE = 5
            GROUP BY NVL(PROVINCENAME, '未知区域')
            ORDER BY SALES_AMOUNT DESC, REGION
        )
        WHERE ROWNUM <= 10
        """,
    )
    top_products_completed = query_all(
        cursor,
        """
        SELECT *
        FROM (
            SELECT p.PRODUCTID,
                   p.PRODUCTNAME,
                   COUNT(DISTINCT o.ORDERID) AS ORDER_COUNT,
                   SUM(p.SALEAMOUNT) AS QUANTITY,
                   SUM(p.SALEAMOUNT * NVL(p.SALEPRICE, 0)) AS EXTENDED_PRICE
            FROM DISSUSER.OR_ORDER o
            JOIN DISSUSER.OR_ORDERPRODUCT p ON p.ORDERID = o.ORDERID
            WHERE o.ORDERDATE >= DATE '2018-01-01'
              AND o.ORDERDATE < DATE '2023-01-01'
              AND o.ORDERSTATE = 5
            GROUP BY p.PRODUCTID, p.PRODUCTNAME
            ORDER BY EXTENDED_PRICE DESC, p.PRODUCTID
        )
        WHERE ROWNUM <= 10
        """,
    )
    return {
        "scope": "DISSUSER.OR_ORDER joined to DISSUSER.OR_ORDERPRODUCT",
        "transaction": "read_only",
        "coverage": coverage,
        "yearly_all_states": yearly_all,
        "yearly_completed_state_5": yearly_completed,
        "monthly_completed_2020": monthly_completed_2020,
        "order_state_distribution": state_distribution,
        "order_type_distribution": type_distribution,
        "data_quality": quality,
        "duplicate_order_numbers": duplicate_order_nums,
        "product_profile": product_profile,
        "quantity_by_measure_unit_completed": unit_distribution,
        "header_product_reconciliation": reconciliation,
        "top_regions_completed": top_regions_completed,
        "top_products_completed": top_products_completed,
    }


def inspect_amount_formulas(cursor: oracledb.Cursor) -> dict[str, Any]:
    order_reconciliation = query_one(
        cursor,
        """
        WITH PRODUCT_TOTALS AS (
            SELECT ORDERID,
                   SUM(SALEAMOUNT) AS DECLARED_AMOUNT,
                   SUM(SALECOUNT) AS QUANTITY,
                   SUM(SALECOUNT * NVL(SALEPRICE, 0)) AS COUNT_X_SALE_PRICE,
                   SUM(SALECOUNT * NVL(BALANCEPRICE, SALEPRICE))
                       AS COUNT_X_BALANCE_PRICE
            FROM DISSUSER.OR_ORDERPRODUCT
            GROUP BY ORDERID
        )
        SELECT COUNT(*) AS ORDER_COUNT,
               SUM(CASE WHEN ABS(o.TOTALAMOUNT - p.DECLARED_AMOUNT) <= 0.01
                        THEN 1 ELSE 0 END) AS TOTAL_EQ_DECLARED,
               SUM(CASE WHEN ABS(o.REALTOTALPRICE - p.DECLARED_AMOUNT) <= 0.01
                        THEN 1 ELSE 0 END) AS REAL_EQ_DECLARED,
               SUM(CASE WHEN ABS(o.TOTALAMOUNT - p.COUNT_X_SALE_PRICE) <= 0.01
                        THEN 1 ELSE 0 END) AS TOTAL_EQ_COUNT_PRICE,
               SUM(CASE WHEN ABS(o.REALTOTALPRICE - p.COUNT_X_SALE_PRICE) <= 0.01
                        THEN 1 ELSE 0 END) AS REAL_EQ_COUNT_PRICE,
               SUM(CASE WHEN ABS(o.TOTALAMOUNT - p.COUNT_X_BALANCE_PRICE) <= 0.01
                        THEN 1 ELSE 0 END) AS TOTAL_EQ_BALANCE_PRICE,
               SUM(CASE WHEN ABS(o.REALTOTALPRICE - p.COUNT_X_BALANCE_PRICE) <= 0.01
                        THEN 1 ELSE 0 END) AS REAL_EQ_BALANCE_PRICE,
               SUM(o.TOTALAMOUNT) AS HEADER_TOTAL_AMOUNT,
               SUM(o.REALTOTALPRICE) AS HEADER_REAL_PRICE,
               SUM(p.DECLARED_AMOUNT) AS PRODUCT_DECLARED_AMOUNT,
               SUM(p.COUNT_X_SALE_PRICE) AS PRODUCT_COUNT_SALE_PRICE,
               SUM(p.COUNT_X_BALANCE_PRICE) AS PRODUCT_COUNT_BALANCE_PRICE,
               SUM(p.QUANTITY) AS PRODUCT_QUANTITY
        FROM DISSUSER.OR_ORDER o
        JOIN PRODUCT_TOTALS p ON p.ORDERID = o.ORDERID
        WHERE o.ORDERDATE >= DATE '2018-01-01'
          AND o.ORDERDATE < DATE '2023-01-01'
        """,
    )
    line_reconciliation = query_one(
        cursor,
        """
        SELECT COUNT(*) AS PRODUCT_ROWS,
               SUM(CASE WHEN ABS(
                            SALEAMOUNT - SALECOUNT * NVL(SALEPRICE, 0)
                        ) <= 0.01 THEN 1 ELSE 0 END) AS AMOUNT_EQ_COUNT_PRICE,
               SUM(CASE WHEN ABS(
                            SALEAMOUNT
                            - SALECOUNT * NVL(BALANCEPRICE, SALEPRICE)
                        ) <= 0.01 THEN 1 ELSE 0 END) AS AMOUNT_EQ_BALANCE_PRICE,
               SUM(CASE WHEN BALANCEPRICE IS NULL THEN 1 ELSE 0 END)
                   AS NULL_BALANCE_PRICE_ROWS,
               MIN(SALECOUNT) AS MIN_SALE_COUNT,
               MAX(SALECOUNT) AS MAX_SALE_COUNT,
               MIN(SALEPRICE) AS MIN_SALE_PRICE,
               MAX(SALEPRICE) AS MAX_SALE_PRICE,
               MIN(BALANCEPRICE) AS MIN_BALANCE_PRICE,
               MAX(BALANCEPRICE) AS MAX_BALANCE_PRICE
        FROM DISSUSER.OR_ORDERPRODUCT p
        JOIN DISSUSER.OR_ORDER o ON o.ORDERID = p.ORDERID
        WHERE o.ORDERDATE >= DATE '2018-01-01'
          AND o.ORDERDATE < DATE '2023-01-01'
        """,
    )
    return {
        "scope": "2018-01-01 <= ORDERDATE < 2023-01-01",
        "transaction": "read_only",
        "order_reconciliation": order_reconciliation,
        "line_reconciliation": line_reconciliation,
    }


def inspect_dimensions(cursor: oracledb.Cursor) -> dict[str, Any]:
    cardinality = query_one(
        cursor,
        """
        SELECT COUNT(DISTINCT MEMBERID) AS CUSTOMER_ID_COUNT,
               COUNT(DISTINCT BUYCOMPANYNAME) AS CUSTOMER_NAME_COUNT,
               COUNT(DISTINCT SELLERENTERPRISEID) AS SELLER_ID_COUNT,
               COUNT(DISTINCT SELLERCOMPANYNAME) AS SELLER_NAME_COUNT,
               COUNT(DISTINCT PROVINCECODE) AS PROVINCE_CODE_COUNT,
               COUNT(DISTINCT PROVINCENAME) AS PROVINCE_NAME_COUNT,
               COUNT(DISTINCT REGIONFULLNAME) AS REGION_FULL_NAME_COUNT
        FROM DISSUSER.OR_ORDER
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
        """,
    )
    customer_mapping = query_one(
        cursor,
        """
        SELECT
            (
                SELECT COUNT(*) FROM (
                    SELECT MEMBERID
                    FROM DISSUSER.OR_ORDER
                    WHERE ORDERDATE >= DATE '2018-01-01'
                      AND ORDERDATE < DATE '2023-01-01'
                    GROUP BY MEMBERID
                    HAVING COUNT(DISTINCT BUYCOMPANYNAME) > 1
                )
            ) AS IDS_WITH_MULTIPLE_NAMES,
            (
                SELECT COUNT(*) FROM (
                    SELECT BUYCOMPANYNAME
                    FROM DISSUSER.OR_ORDER
                    WHERE ORDERDATE >= DATE '2018-01-01'
                      AND ORDERDATE < DATE '2023-01-01'
                    GROUP BY BUYCOMPANYNAME
                    HAVING COUNT(DISTINCT MEMBERID) > 1
                )
            ) AS NAMES_WITH_MULTIPLE_IDS
        FROM DUAL
        """,
    )
    product_cardinality = query_one(
        cursor,
        """
        SELECT COUNT(DISTINCT PRODUCTID) AS PRODUCT_ID_COUNT,
               COUNT(DISTINCT PRODUCTNAME) AS PRODUCT_NAME_COUNT
        FROM DISSUSER.OR_ORDERPRODUCT
        """,
    )
    product_mapping = query_one(
        cursor,
        """
        SELECT (
                   SELECT COUNT(*) FROM (
                       SELECT PRODUCTID
                       FROM DISSUSER.OR_ORDERPRODUCT
                       GROUP BY PRODUCTID
                       HAVING COUNT(DISTINCT PRODUCTNAME) > 1
                   )
               ) AS IDS_WITH_MULTIPLE_NAMES,
               (
                   SELECT COUNT(*) FROM (
                       SELECT PRODUCTNAME
                       FROM DISSUSER.OR_ORDERPRODUCT
                       GROUP BY PRODUCTNAME
                       HAVING COUNT(DISTINCT PRODUCTID) > 1
                   )
               ) AS NAMES_WITH_MULTIPLE_IDS
        FROM DUAL
        """,
    )
    top_province_codes = query_all(
        cursor,
        """
        SELECT *
        FROM (
            SELECT PROVINCECODE,
                   COUNT(DISTINCT ORDERID) AS ORDER_COUNT,
                   SUM(REALTOTALPRICE) AS SALES_AMOUNT
            FROM DISSUSER.OR_ORDER
            WHERE ORDERDATE >= DATE '2018-01-01'
              AND ORDERDATE < DATE '2023-01-01'
              AND ORDERSTATE = 5
            GROUP BY PROVINCECODE
            ORDER BY SALES_AMOUNT DESC, PROVINCECODE
        )
        WHERE ROWNUM <= 10
        """,
    )
    unit_metadata_tables = query_all(
        cursor,
        """
        SELECT TABLE_NAME
        FROM ALL_TABLES
        WHERE OWNER = 'DISSUSER'
          AND (
            TABLE_NAME LIKE '%MEASURE%'
            OR TABLE_NAME LIKE '%UNIT%'
          )
        ORDER BY TABLE_NAME
        """,
    )
    return {
        "scope": "2018-01-01 <= ORDERDATE < 2023-01-01",
        "transaction": "read_only",
        "cardinality": cardinality,
        "customer_mapping_ambiguity": customer_mapping,
        "product_mapping_ambiguity": {**product_cardinality, **product_mapping},
        "top_province_codes_completed": top_province_codes,
        "possible_unit_metadata_tables": unit_metadata_tables,
    }


async def inspect_current_runtime() -> dict[str, Any]:
    sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))
    from app.application.data_services.business_service import (
        BusinessAnalyticsRequest,
        BusinessService,
    )

    question = "2020年销售额是多少？"
    response = await BusinessService(generator=None).analyze(
        BusinessAnalyticsRequest(message=question),
        role="admin",
        request_id="or-order-readonly-audit",
    )
    plan = response.decision.plan
    return {
        "question": question,
        "runtime_source": "sales_smoke.db",
        "planned_time_range": (
            plan.time_range.model_dump(mode="json") if plan is not None else None
        ),
        "metric_ids": plan.metric_ids if plan is not None else [],
        "kpis": response.result.kpis if response.result is not None else [],
        "warnings": response.warnings,
    }


def validate_statistical_engine(cursor: oracledb.Cursor) -> dict[str, Any]:
    sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))
    from app.domain.analytics.planner import AnalysisType, AnalyticsQueryPlan
    from app.domain.analytics.statistical import analyze_rows
    from app.domain.analytics.time_model import TimeRange

    columns = [
        "sale_date",
        "order_id",
        "sales_amount",
        "order_status",
        "currency",
        "company_id",
        "customer_id",
        "customer_name",
        "product_id",
        "product_name",
        "product_series",
        "quantity",
        "quantity_unit",
        "unit_price",
        "region",
        "salesperson",
        "cost_amount",
        "gross_profit",
        "channel",
        "warehouse_id",
    ]
    cursor.execute(
        """
        SELECT TO_CHAR(o.ORDERDATE, 'YYYY-MM-DD') AS SALE_DATE,
               o.ORDERID,
               o.REALTOTALPRICE,
               'completed' AS ORDER_STATUS,
               'CNY' AS CURRENCY,
               o.SELLERENTERPRISEID,
               o.MEMBERID,
               o.BUYCOMPANYNAME,
               p.PRODUCTID,
               p.PRODUCTNAME,
               p.CATEGORIENAME,
               p.SALECOUNT,
               TO_CHAR(p.MEASUREUNIT),
               p.SALEPRICE,
               o.PROVINCECODE,
               NULL AS SALESPERSON,
               NULL AS COST_AMOUNT,
               NULL AS GROSS_PROFIT,
               TO_CHAR(o.ORDERTYPE),
               p.HOUSEID
        FROM DISSUSER.OR_ORDER o
        JOIN DISSUSER.OR_ORDERPRODUCT p ON p.ORDERID = o.ORDERID
        WHERE o.ORDERDATE >= DATE '2020-01-01'
          AND o.ORDERDATE < DATE '2021-01-01'
          AND o.ORDERSTATE = 5
        ORDER BY o.ORDERDATE, o.ORDERID
        """
    )
    rows = [list(row) for row in cursor.fetchall()]
    time_range = TimeRange(
        period_type="year",
        start=date(2020, 1, 1),
        end=date(2020, 12, 31),
    )
    total_plan = AnalyticsQueryPlan(
        plan_id="or-order-production-candidate-total-2020",
        analysis_type=AnalysisType.total,
        metric_ids=["sales_amount_total", "order_count", "avg_order_value"],
        dimension_ids=[],
        time_range=time_range,
        requested_by_role="admin",
    )
    trend_plan = AnalyticsQueryPlan(
        plan_id="or-order-production-candidate-trend-2020",
        analysis_type=AnalysisType.trend,
        metric_ids=["sales_amount_total"],
        dimension_ids=["time"],
        time_range=time_range,
        requested_by_role="admin",
    )
    quantity_plan = AnalyticsQueryPlan(
        plan_id="or-order-production-candidate-quantity-2020",
        analysis_type=AnalysisType.total,
        metric_ids=["sales_quantity_total"],
        dimension_ids=[],
        time_range=time_range,
        requested_by_role="admin",
    )
    total = analyze_rows(
        total_plan,
        columns=columns,
        rows=rows,
        source_query_id="or_order_candidate_2020",
    )
    trend = analyze_rows(
        trend_plan,
        columns=columns,
        rows=rows,
        source_query_id="or_order_candidate_2020",
    )
    quantity = analyze_rows(
        quantity_plan,
        columns=columns,
        rows=rows,
        source_query_id="or_order_candidate_2020",
    )
    direct = query_one(
        cursor,
        """
        SELECT COUNT(DISTINCT o.ORDERID) AS ORDER_COUNT,
               SUM(o.REALTOTALPRICE) AS SALES_AMOUNT,
               ROUND(
                   SUM(o.REALTOTALPRICE) / COUNT(DISTINCT o.ORDERID),
                   2
               ) AS AVG_ORDER_VALUE,
               SUM(p.SALECOUNT) AS QUANTITY
        FROM DISSUSER.OR_ORDER o
        JOIN DISSUSER.OR_ORDERPRODUCT p ON p.ORDERID = o.ORDERID
        WHERE o.ORDERDATE >= DATE '2020-01-01'
          AND o.ORDERDATE < DATE '2021-01-01'
          AND o.ORDERSTATE = 5
        """,
    )
    return {
        "candidate_mapping": {
            "sale_date": "OR_ORDER.ORDERDATE",
            "order_id": "OR_ORDER.ORDERID",
            "sales_amount": "OR_ORDER.REALTOTALPRICE",
            "order_status": "OR_ORDER.ORDERSTATE=5 -> completed",
            "company_id": "OR_ORDER.SELLERENTERPRISEID",
            "customer_id": "OR_ORDER.MEMBERID",
            "customer_name": "OR_ORDER.BUYCOMPANYNAME",
            "product_id": "OR_ORDERPRODUCT.PRODUCTID",
            "product_name": "OR_ORDERPRODUCT.PRODUCTNAME",
            "product_series": "OR_ORDERPRODUCT.CATEGORIENAME",
            "quantity": "OR_ORDERPRODUCT.SALECOUNT",
            "quantity_unit": "OR_ORDERPRODUCT.MEASUREUNIT (code only)",
            "unit_price": "OR_ORDERPRODUCT.SALEPRICE",
            "region": "OR_ORDER.PROVINCECODE (name unavailable)",
        },
        "candidate_only_not_owner_confirmed": True,
        "input_row_count": len(rows),
        "direct_sql": direct,
        "engine_total_kpis": total.kpis,
        "engine_trend_rows": trend.tables[0]["rows"] if trend.tables else [],
        "engine_quantity_kpis": quantity.kpis,
    }


def query_one(cursor: oracledb.Cursor, sql: str) -> dict[str, Any]:
    rows = query_all(cursor, sql)
    if len(rows) != 1:
        raise RuntimeError(f"expected one row, received {len(rows)}")
    return rows[0]


def query_all(cursor: oracledb.Cursor, sql: str) -> list[dict[str, Any]]:
    cursor.execute(sql)
    columns = [column[0].lower() for column in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def json_default(value: Any) -> str:
    if isinstance(value, (date, datetime, Decimal)):
        return str(value)
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


if __name__ == "__main__":
    main()
