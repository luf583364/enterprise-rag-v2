from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import Depends

from app.api.auth import require_authenticated_or_api_key
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.reporting.report_service import ReportService
from app.domain.authorization.capabilities import capabilities_for_roles
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.reporting.snapshot import ReportSnapshot, snapshot_content_hash
from app.infrastructure.observability.outbox import SqliteOutboxStore
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")


def report_principal(
    user_id: str = "owner",
    role: UserRole = UserRole.ANALYST,
) -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id=user_id,
        username=user_id,
        display_name=user_id,
        email=None,
        department=None,
        role=role,
        must_change_password=False,
        session_id=f"session-{user_id}",
        expires_at=datetime(2026, 7, 15, tzinfo=SHANGHAI),
    )


def report_authorization(
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> AuthorizationContext:
    """Formal-RBAC test double paired with the report principal override."""

    role_keys = (principal.role.value,)
    return AuthorizationContext(
        actor_id=principal.user_id,
        actor_username=principal.username,
        user_status=UserStatus.ACTIVE,
        role_keys=role_keys,
        capability_keys=capabilities_for_roles(role_keys),
        authorization_revision=1,
        credential_kind=principal.credential_kind,
    )


def export_context(tmp_path, *, role: str = "system", max_rows: int = 100_000):
    engine = make_engine(f"sqlite:///{(tmp_path / 'report-export.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteReportStore(sessions)
    snapshot = sample_snapshot(role=role)
    store.save_snapshot(snapshot)
    outbox = SqliteOutboxStore(sessions)
    container = SimpleNamespace(
        report_service=ReportService(store),
        state_sessions=sessions,
        outbox=outbox,
        release_id="release-test",
        report_export_dir=tmp_path / "exports",
        report_export_max_rows=max_rows,
        report_export_max_file_size_bytes=2 * 1024 * 1024,
    )
    return container, snapshot, sessions, outbox


def sample_snapshot(*, role: str = "system") -> ReportSnapshot:
    metrics = [
        {
            "section_id": "summary",
            "items": [
                {"metric_id": "sales_amount_total", "label": "销售额", "value": "33775.89"},
                {"metric_id": "order_count", "label": "订单数", "value": "12"},
            ],
        }
    ]
    charts = [
        {
            "section_id": "trend",
            "items": [{"labels": ["2025-12-01", "2025-12-02"], "values": ["100", "200"]}],
        }
    ]
    tables = [
        {
            "section_id": "region_distribution",
            "items": [
                {
                    "columns": ["region", "sales_amount_total"],
                    "rows": [["华东", "21000.10"], ["unknown", "12775.79"]],
                }
            ],
        }
    ]
    narrative = "数据范围：2025-12。核心指标：销售额 33775.89，订单数 12。"
    return ReportSnapshot(
        report_id="report-中文月报",
        report_type="sales_summary",
        period_type="month",
        period_start=date(2025, 12, 1),
        period_end=date(2025, 12, 31),
        data_as_of=datetime(2026, 7, 14, 9, 0, tzinfo=SHANGHAI),
        template_id="sales_summary",
        template_version="1.0",
        metrics_snapshot=metrics,
        charts_snapshot=charts,
        tables_snapshot=tables,
        narrative=narrative,
        source_query_ids=["analytics-summary", "analytics-trend", "analytics-region"],
        release_id="release-test",
        created_at=datetime(2026, 7, 14, 9, 0, tzinfo=SHANGHAI),
        created_by="owner",
        created_by_role=role,
        content_hash=snapshot_content_hash(metrics, charts, tables, narrative),
    )
