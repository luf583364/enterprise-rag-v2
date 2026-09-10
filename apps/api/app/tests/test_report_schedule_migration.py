from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.infrastructure.persistence.db import make_engine


def test_report_schedule_control_plane_migration_is_linear_and_reversible(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "report-schedules.db"
    config = _config(db_path)

    command.upgrade(config, "head")

    inspector = inspect(make_engine(f"sqlite:///{db_path}"))
    assert {
        "report_definition_revisions",
        "report_recipient_revisions",
        "report_schedule_revisions",
        "report_runs",
        "report_delivery_records",
        "report_control_audit_events",
    }.issubset(inspector.get_table_names())
    assert {"request_id", "trace_id", "outcome"}.issubset(
        {item["name"] for item in inspector.get_columns("report_control_audit_events")}
    )
    assert "uq_report_schedule_current" in {
        item["name"] for item in inspector.get_indexes("report_schedule_revisions")
    }
    assert "uq_report_run_nominal_period" in {
        item["name"] for item in inspector.get_unique_constraints("report_runs")
    }
    assert "uq_report_delivery_recipient_revision" in {
        item["name"] for item in inspector.get_unique_constraints("report_delivery_records")
    }

    command.downgrade(config, "20260908_0038")
    assert (
        "report_schedule_revisions"
        not in inspect(make_engine(f"sqlite:///{db_path}")).get_table_names()
    )
    command.upgrade(config, "head")


def test_report_audit_correlation_migration_preserves_existing_events(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "report-audit-correlation.db"
    config = _config(db_path)
    command.upgrade(config, "20260908_0039")
    engine = make_engine(f"sqlite:///{db_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO report_control_audit_events "
            "(audit_event_id, organization_id, actor_id, action, resource_type, "
            "resource_id, resource_revision, reason_code, occurred_at, details_json) "
            "VALUES ('audit-legacy', 'org-1', 'actor-1', 'activate', "
            "'report_schedule', 'schedule-1', 1, 'PREVIEW_CONFIRMED', "
            "'2026-09-08T02:00:00+00:00', '{}')"
        )

    command.upgrade(config, "head")
    with engine.connect() as connection:
        row = connection.exec_driver_sql(
            "SELECT request_id, trace_id, outcome "
            "FROM report_control_audit_events WHERE audit_event_id = 'audit-legacy'"
        ).one()
    assert tuple(row) == (None, None, "succeeded")

    command.downgrade(config, "20260908_0039")
    assert {"request_id", "trace_id", "outcome"}.isdisjoint(
        {
            item["name"]
            for item in inspect(make_engine(f"sqlite:///{db_path}")).get_columns(
                "report_control_audit_events"
            )
        }
    )


def _config(db_path: Path) -> Config:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return config
