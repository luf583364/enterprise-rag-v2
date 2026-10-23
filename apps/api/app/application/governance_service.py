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
from datetime import UTC, datetime, timedelta
import json
from typing import Any

from app.core.app_config import AppConfig
from app.domain.db.catalog import QueryCatalog
from app.schemas.console import (
    DatasourceInfo,
    ExportRequest,
    FieldPolicy,
    PoliciesPayload,
    PolicyOverview,
    PolicyRoleSummary,
    QueryCatalogEntry,
    RowFilterPolicy,
)

_DIALECTS = {"mysql+pymysql": "mysql", "oracle+oracledb": "oracle"}
_ROLE_LABELS = {"admin": "管理员", "analyst": "分析人员", "viewer": "只读用户"}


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


def policies_payload(
    catalog: QueryCatalog,
    app_config: AppConfig,
    *,
    users: list[Any] | None = None,
    audit_records: list[Any] | None = None,
    window_days: int = 7,
    now: datetime | None = None,
) -> PoliciesPayload:
    """Read-only projection of the policies that are actually enforced.

    Everything here is derived from the governed-query catalog the container
    already built and from real audit rows — this view never invents a policy
    and has no mutation endpoint (catalog edits stay config-reviewed).

    Row-filter *expressions* and field *names* are governance metadata and are
    safe to show; the runtime slot *values* they compare against are not, and
    never reach this payload."""

    items = list(catalog.all())
    row_filters = [
        RowFilterPolicy(
            query_id=item.id,
            query_type=str(item.query_type),
            datasource=item.db_slot,
            column=column,
            expression=expression,
        )
        for item in items
        for column, expression in sorted(item.row_filters.items())
    ]

    field_policies = [
        FieldPolicy(query_id=item.id, datasource=item.db_slot, field=field, kind="masked")
        for item in items
        for field in sorted(item.sensitive_fields)
    ]
    for item in items:
        restricted: dict[str, list[str]] = {}
        for role, fields in item.role_fields.items():
            for field in fields:
                restricted.setdefault(field, []).append(role)
        field_policies.extend(
            FieldPolicy(
                query_id=item.id,
                datasource=item.db_slot,
                field=field,
                kind="role_restricted",
                roles=sorted(roles),
            )
            for field, roles in sorted(restricted.items())
        )

    stored_users = list(users or [])
    roles: list[PolicyRoleSummary] = []
    for role, label in _ROLE_LABELS.items():
        matching = [user for user in stored_users if _role_value(getattr(user, "role", "")) == role]
        roles.append(
            PolicyRoleSummary(
                role=role,
                label=label,
                user_count=len(matching),
                active_user_count=sum(1 for user in matching if getattr(user, "is_active", False)),
                allowed_query_count=sum(1 for item in items if role in item.roles),
                restricted_field_count=sum(len(item.role_fields.get(role, ())) for item in items),
            )
        )

    cutoff = _utc(now) - timedelta(days=window_days)
    denied = 0
    for record in audit_records or []:
        if str(getattr(record, "outcome", "")) != "denied":
            continue
        timestamp = _parse_ts(getattr(record, "ts", ""))
        if timestamp is None or timestamp >= cutoff:
            denied += 1

    return PoliciesPayload(
        overview=PolicyOverview(
            role_count=len(roles),
            policy_count=len(row_filters) + len(field_policies),
            protected_datasource_count=len({item.db_slot for item in items}),
            denied_recent_count=denied,
            denied_window_days=window_days,
        ),
        roles=roles,
        row_filters=row_filters,
        field_policies=field_policies,
        datasources=datasource_infos(app_config),
    )


def _role_value(role: Any) -> str:
    return str(getattr(role, "value", role) or "")


def _utc(value: datetime | None) -> datetime:
    return value.astimezone(UTC) if value else datetime.now(UTC)


def _parse_ts(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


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
    if req.kind == "operation_snapshot":
        raise ValueError("diagnostic export requires its authorized snapshot and durable audit")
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
