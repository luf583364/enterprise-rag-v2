"""P4: governance read views (plan doc §P4).

P4-1: query-catalog / datasources are pure projections of objects the
container already builds at startup (`QueryCatalog`, `AppConfig.databases`) —
no new state, no mutation endpoint (catalog/datasource changes stay
config-reviewed, iron law #3 territory). `datasources()` never attempts a
live connection — "unreachable" here means "enabled but missing required
connection fields," not a network probe; a governance read view shouldn't
touch a real database just to render a status pill.

P4-2: exports bundle already-sanitized records — `BadCaseRecord`,
`QueryLogRecord` (its `answer_preview` is sanitized by a field_validator),
and `AuditRecord` (carries `slot_keys` names, never raw slot values) — so
there is no additional sanitization to apply here; exporting them verbatim
*is* "the same rules as the JSONL sink," because it's the same already-
sanitized data.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from app.core.app_config import AppConfig
from app.domain.db.catalog import QueryCatalog
from app.schemas.console import DatasourceInfo, ExportRequest, QueryCatalogEntry

_DIALECTS = {"mysql+pymysql": "mysql", "oracle+oracledb": "oracle"}


def query_catalog_entries(catalog: QueryCatalog) -> list[QueryCatalogEntry]:
    return [
        QueryCatalogEntry(
            query_id=item.id,
            query_type=item.query_type,
            description=item.description,
            required_slots=list(item.required_slots),
            allowed_roles=list(item.roles),
            datasource=item.db_slot,
        )
        for item in catalog.all()
    ]


def datasource_infos(app_config: AppConfig) -> list[DatasourceInfo]:
    infos: list[DatasourceInfo] = []
    for name, slot in sorted(app_config.databases.items()):
        infos.append(
            DatasourceInfo(
                name=name,
                dialect=_DIALECTS.get(slot.driver, slot.driver),
                host_masked=_mask(slot.host or slot.dsn or slot.service_name),
                status=_status(slot),
            )
        )
    return infos


def _status(slot: Any) -> str:
    if not slot.enabled:
        return "disabled"
    return "configured" if slot.is_complete else "unreachable"


def _mask(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}{'*' * (len(value) - 4)}{value[-2:]}"


def build_export(
    req: ExportRequest, *, badcase_store: Any, observability_sink: Any
) -> tuple[str, str, str]:
    """Returns (content, media_type, filename)."""
    if req.kind == "badcases":
        records = [record.model_dump(mode="json") for record in badcase_store.list()[: req.limit]]
    elif req.kind == "queries":
        records = _sink_records(observability_sink, "read_queries", req.limit)
    else:
        records = _sink_records(observability_sink, "read_audit", req.limit)

    if req.fmt == "csv":
        return _to_csv(records), "text/csv", f"{req.kind}.csv"
    return _to_jsonl(records), "application/x-ndjson", f"{req.kind}.jsonl"


def _sink_records(sink: Any, method: str, limit: int) -> list[dict[str, Any]]:
    reader = getattr(sink, method, None)
    if reader is None:
        return []
    return [record.model_dump(mode="json") for record in reader(limit=limit)]


def _to_jsonl(records: list[dict[str, Any]]) -> str:
    return "\n".join(json.dumps(record, ensure_ascii=False) for record in records)


def _to_csv(records: list[dict[str, Any]]) -> str:
    if not records:
        return ""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(records[0].keys()))
    writer.writeheader()
    for record in records:
        writer.writerow({key: _csv_cell(value) for key, value in record.items()})
    return buffer.getvalue()


def _csv_cell(value: Any) -> Any:
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return value
