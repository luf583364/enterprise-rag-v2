"""Retain owned originals before parsing or external processing authorization.

Revision ID: 20260914_0047
Revises: 20260914_0046
"""

import sqlalchemy as sa
from alembic import op

revision = "20260914_0047"
down_revision = "20260914_0046"
branch_labels = depends_on = None


def _state_constraint(states: str) -> None:
    with op.batch_alter_table("chat_attachment_catalog", recreate="always") as batch:
        batch.drop_constraint("ck_attachment_catalog_state", type_="check")
        batch.create_check_constraint("ck_attachment_catalog_state", f"state IN ({states})")


def upgrade() -> None:
    _state_constraint("'staging','uploaded','ready','unavailable','delete_pending','deleted'")


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text("SELECT COUNT(*) FROM chat_attachment_catalog WHERE state='uploaded'")
    ):
        raise RuntimeError("retained uploaded originals prevent destructive downgrade")
    _state_constraint("'staging','ready','unavailable','delete_pending','deleted'")
