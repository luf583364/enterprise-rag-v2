"""Managed Skill immutable versions, explicit grants and durable runs."""

import sqlalchemy as sa
from alembic import op

revision = "20261022_0059"
down_revision = "20261022_0058"
branch_labels = depends_on = None


def upgrade():
    op.create_table("managed_skills",
        sa.Column("skill_id", sa.String(256), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False))
    op.create_table("managed_skill_versions",
        sa.Column("skill_id", sa.String(256), sa.ForeignKey("managed_skills.skill_id"), primary_key=True),
        sa.Column("version_revision", sa.Integer(), primary_key=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("state_revision", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("state_payload", sa.JSON(), nullable=False))
    op.create_table("managed_skill_package_files",
        sa.Column("skill_id", sa.String(256), primary_key=True),
        sa.Column("version_revision", sa.Integer(), primary_key=True),
        sa.Column("path", sa.String(512), primary_key=True),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(["skill_id", "version_revision"],
            ["managed_skill_versions.skill_id", "managed_skill_versions.version_revision"]))
    op.create_table("managed_skill_grants",
        sa.Column("skill_id", sa.String(256), sa.ForeignKey("managed_skills.skill_id"), primary_key=True),
        sa.Column("grant_id", sa.String(64), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False))
    op.create_table("managed_skill_runs",
        sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column("skill_id", sa.String(256), nullable=False),
        sa.Column("version_revision", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.String(256), nullable=False),
        sa.Column("workspace_id", sa.String(256), nullable=False),
        sa.Column("session_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.UniqueConstraint("actor_id", "workspace_id", "session_id", "idempotency_key", name="uq_managed_skill_run_request"),
        sa.ForeignKeyConstraint(["skill_id", "version_revision"],
            ["managed_skill_versions.skill_id", "managed_skill_versions.version_revision"]))
    for column in ("skill_id", "actor_id", "updated_at"):
        op.create_index(f"ix_managed_skill_runs_{column}", "managed_skill_runs", [column])


def downgrade():
    names = ("managed_skill_runs", "managed_skill_grants", "managed_skill_package_files", "managed_skill_versions", "managed_skills")
    for name in names:
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {name} LIMIT 1")).first():
            raise RuntimeError("retain skill versions/runs: disable flags; archive data before schema downgrade")
    for name in names:
        op.drop_table(name)
