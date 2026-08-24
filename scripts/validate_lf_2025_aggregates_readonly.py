"""Read-only aggregate probe for the five fixed LF catalog templates."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

import oracledb

REPO_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = REPO_ROOT / "apps" / "api"
for path in (REPO_ROOT, API_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.application.lf_runtime_closure import (  # noqa: E402
    LfOracleSchemaFingerprintPreflight,
)
from app.core.app_config import get_app_config  # noqa: E402
from app.domain.db.catalog import (  # noqa: E402
    LF_ACCEPTANCE_QUERY_IDS,
    LF_LOGISTICS_SOURCE_ID,
    LF_SALES_SOURCE_ID,
    _LF_LOGISTICS_SQL_TEMPLATES,
    _LF_SALES_SQL_TEMPLATES,
)
from scripts.audit_sales_logistics_readonly import (  # noqa: E402
    connect_readonly,
    init_oracle_client,
    resolve_slot,
)


def main() -> int:
    config = get_app_config()
    slots = {
        LF_SALES_SOURCE_ID: resolve_slot(config, "sales_db"),
        LF_LOGISTICS_SOURCE_ID: resolve_slot(config, "express_db"),
    }
    oracledb.defaults.fetch_decimals = True
    init_oracle_client(oracledb, tuple(slots.values()))

    @contextmanager
    def connection_for(source_id: str):
        with connect_readonly(oracledb, slots[source_id]) as connection:
            yield connection

    preflight = LfOracleSchemaFingerprintPreflight(
        readonly_connection_for_source=connection_for
    )
    fingerprints = {
        source_id: preflight.verify(request_id="lf-validation-2025", source_id=source_id)
        for source_id in slots
    }
    templates = {**_LF_SALES_SQL_TEMPLATES, **_LF_LOGISTICS_SQL_TEMPLATES}
    results: dict[str, list[dict[str, str]]] = {}
    for query_id in LF_ACCEPTANCE_QUERY_IDS:
        source_id = (
            LF_SALES_SOURCE_ID
            if query_id in _LF_SALES_SQL_TEMPLATES
            else LF_LOGISTICS_SOURCE_ID
        )
        with connection_for(source_id) as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    templates[query_id],
                    period_start=date(2025, 1, 1),
                    period_end_exclusive=date(2026, 1, 1),
                )
                rows = cursor.fetchall()
            finally:
                cursor.close()
        results[query_id] = [
            {"month": str(month), "value": _decimal_text(value)}
            for month, value in rows
        ]
    print(json.dumps({"fingerprints": fingerprints, "queries": results}, ensure_ascii=False))
    return 0


def _decimal_text(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise TypeError("LF aggregate value must be Decimal-compatible and never float")
    return format(Decimal(value), "f")


if __name__ == "__main__":
    raise SystemExit(main())
