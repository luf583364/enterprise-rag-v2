from pathlib import Path

from alembic import command
from sqlalchemy import text

from app.domain.identity.models import UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.prepare_database import migration_config


CAPABILITY = "network.external_model.use"
PREVIOUS = "20261019_0056"
REVISION = "20261022_0057"


def _previous_database(tmp_path: Path):
    database = tmp_path / "readers.db"
    engine = make_engine(f"sqlite:///{database.as_posix()}")
    init_db(engine)
    with engine.begin() as db:
        db.execute(
            text("DELETE FROM role_capabilities WHERE capability_key=:key"), {"key": CAPABILITY}
        )
    command.stamp(migration_config(database), PREVIOUS)
    return database, engine


def _snapshot(engine):
    with engine.connect() as db:
        return {
            table: db.execute(text(f"SELECT * FROM {table}")).all()
            for table in ("user_role_assignments", "knowledge_base_access_grants", "egress_grants")
        }


def _reader(store, name, role):
    return store.create_user(
        username=name,
        display_name=name,
        password_hash="test-hash",
        role=role,
        email=None,
        department=None,
        must_change_password=False,
        created_by=None,
    )


def test_existing_and_future_knowledge_readers_get_model_use_without_resource_grants(tmp_path):
    database, engine = _previous_database(tmp_path)
    store = IdentityStore(make_session_factory(engine))
    existing = [_reader(store, role.value, role) for role in (UserRole.VIEWER, UserRole.ANALYST)]
    assert all(
        CAPABILITY not in store.roles.resolve_user_authorization(u.user_id).capability_keys
        for u in existing
    )
    before = _snapshot(engine)
    old_revision = store.get_authorization_revision()
    command.upgrade(migration_config(database), REVISION)
    assert store.get_authorization_revision() == old_revision + 1
    assert _snapshot(engine) == before
    new = _reader(store, "future-reader", UserRole.VIEWER)
    for user in [*existing, new]:
        capabilities = store.roles.resolve_user_authorization(user.user_id).capability_keys
        assert {CAPABILITY, "knowledge.query.execute"} <= capabilities
        assert not capabilities & {
            "model_access.manage",
            "network.web_search.use",
            "network.egress_grant.manage",
            "authorization.grant.manage",
        }
    assert CAPABILITY not in store.roles.resolve_role_authorization("admin").capability_keys
    current_revision = store.get_authorization_revision()
    command.upgrade(migration_config(database), REVISION)
    assert store.get_authorization_revision() == current_revision


def test_rollback_removes_only_this_migrations_bindings(tmp_path):
    database, engine = _previous_database(tmp_path)
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO role_capabilities (role_id, capability_key, assigned_at, assigned_by, reason) "
                "VALUES ('builtin:viewer', :key, '2026-10-21 00:00:00', 'owner', 'preexisting approval')"
            ),
            {"key": CAPABILITY},
        )
    config = migration_config(database)
    command.upgrade(config, REVISION)
    command.downgrade(config, PREVIOUS)
    with engine.connect() as db:
        assert db.execute(
            text("SELECT role_id, assigned_by FROM role_capabilities WHERE capability_key=:key"),
            {"key": CAPABILITY},
        ).all() == [("builtin:viewer", "owner")]
        assert db.execute(text("SELECT revision FROM authorization_state")).scalar_one() == 3
    command.upgrade(config, REVISION)
    with engine.connect() as db:
        assert db.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == REVISION
