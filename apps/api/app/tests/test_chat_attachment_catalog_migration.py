from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.infrastructure.persistence.db import make_engine


def test_catalog_upgrade_empty_downgrade_and_nonempty_guard(tmp_path):
    path = tmp_path / "migration.db"
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    command.upgrade(config, "20260908_0037")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    assert "chat_attachment_catalog" in inspect(engine).get_table_names()
    command.downgrade(config, "20260908_0036")
    assert "chat_attachment_catalog" not in inspect(engine).get_table_names()
    command.upgrade(config, "head")
    with engine.begin() as db:
        db.execute(
            text("""INSERT INTO chat_attachment_catalog
            (attachment_ref,actor_id,source_session_id,file_name,content_type,source_type,
             created_at,updated_at,content_sha256,state,size_bytes,content_truncated)
            VALUES ('att_test','a','s','','text/plain','document','','','','deleted',0,0)""")
        )
    with pytest.raises(RuntimeError, match="nonempty"):
        command.downgrade(config, "20260908_0036")
    engine.dispose()
