"""Immutable generic Goal HTML report artifacts, with no business period.

Revision ID: 20260930_0054
Revises: 20260929_0053
"""

import sqlalchemy as sa
from alembic import op

revision = "20260930_0054"
down_revision = "20260929_0053"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "goal_report_artifact_records",
        sa.Column("report_snapshot_id", sa.String(256), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        *(sa.Column(name, sa.String(length), nullable=False) for name, length in (
            ("actor_id", 256), ("request_id", 256), ("trace_id", 256), ("report_goal_id", 256),
            ("schema_version", 64), ("idempotency_key", 64), ("input_hash", 64), ("content_hash", 64),
            ("canonical_html_sha256", 64), ("template_id", 256), ("template_version", 64),
            ("renderer_version", 64), ("created_at", 64),
        )),
        sa.Column("snapshot_payload_json", sa.JSON(), nullable=False),
        sa.Column("canonical_html", sa.LargeBinary(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_goal_report_artifact_idempotency"),
        sa.UniqueConstraint("actor_id", "request_id", "report_goal_id", name="uq_goal_report_artifact_request"),
        sa.CheckConstraint("revision = 1", name="ck_goal_report_artifact_revision"),
        sa.CheckConstraint("byte_size > 0 AND byte_size <= 10485760", name="ck_goal_report_artifact_size"),
    )
    op.create_index("ix_goal_report_artifact_owner_created", "goal_report_artifact_records", ["actor_id", "created_at"])
    if op.get_bind().dialect.name == "sqlite":
        for action in ("UPDATE", "DELETE"):
            op.execute(f"""
                CREATE TRIGGER trg_goal_report_artifacts_no_{action.lower()}
                BEFORE {action} ON goal_report_artifact_records
                BEGIN SELECT RAISE(ABORT, 'Goal report artifacts are immutable'); END
            """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM goal_report_artifact_records")):
        raise RuntimeError("nonempty Goal report artifacts prevent destructive downgrade")
    op.drop_table("goal_report_artifact_records")
