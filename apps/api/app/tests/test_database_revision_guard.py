"""Keep the runtime schema gate synchronized with the Alembic migration head."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.infrastructure.persistence.db import _REQUIRED_ALEMBIC_REVISION


def test_runtime_required_revision_matches_alembic_head() -> None:
    api_root = Path(__file__).resolve().parents[2]
    config = Config(str(api_root / "alembic.ini"))
    migration_heads = ScriptDirectory.from_config(config).get_heads()

    assert migration_heads == [_REQUIRED_ALEMBIC_REVISION]
