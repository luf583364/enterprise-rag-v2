from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
import pytest
from alembic import command

from app.infrastructure.persistence.db import make_engine
from app.tests.test_report_snapshot_v4_migration import _config


def test_goal_report_migration_has_metadata_without_fake_period_and_safe_downgrade(tmp_path):
    path = tmp_path / "goal-report-migration.db"
    config = _config(path)
    command.upgrade(config, "head")
    engine = make_engine(f"sqlite:///{path}")
    columns = {
        column["name"] for column in inspect(engine).get_columns("goal_report_artifact_records")
    }
    assert {
        "actor_id",
        "request_id",
        "report_goal_id",
        "canonical_html",
        "canonical_html_sha256",
        "input_hash",
        "snapshot_payload_json",
        "byte_size",
    } <= columns
    assert not {"data_as_of", "period_start", "period_end", "period_granularity"} & columns
    with engine.begin() as connection:
        connection.execute(
            text("""
            INSERT INTO goal_report_artifact_records (
                report_snapshot_id, revision, actor_id, request_id, trace_id, report_goal_id,
                schema_version, idempotency_key, input_hash, content_hash, canonical_html_sha256,
                template_id, template_version, renderer_version, created_at,
                snapshot_payload_json, canonical_html, byte_size
            ) VALUES ('artifact', 1, 'actor', 'request', 'request', 'goal', 'goal-report-snapshot.v1',
                      :digest, :digest, :digest, :digest, 'goal_report_sections_v1', '1.0.0',
                      'goal-report-html.v1', '2026-09-30T00:00:00+00:00', '{}', X'31', 1)
        """),
            {"digest": "a" * 64},
        )
    for statement in (
        "UPDATE goal_report_artifact_records SET actor_id='other'",
        "DELETE FROM goal_report_artifact_records",
    ):
        with pytest.raises(IntegrityError, match="immutable"):
            with engine.begin() as connection:
                connection.execute(text(statement))
    with pytest.raises(RuntimeError, match="nonempty Goal report artifacts"):
        command.downgrade(config, "20260929_0053")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM goal_report_artifact_records")) == 1


def test_empty_goal_report_migration_can_downgrade_and_upgrade(tmp_path):
    path = tmp_path / "empty-goal-report-migration.db"
    config = _config(path)
    command.upgrade(config, "head")
    command.downgrade(config, "20260929_0053")
    assert (
        "goal_report_artifact_records"
        not in inspect(make_engine(f"sqlite:///{path}")).get_table_names()
    )
    command.upgrade(config, "head")
    assert (
        "goal_report_artifact_records"
        in inspect(make_engine(f"sqlite:///{path}")).get_table_names()
    )
