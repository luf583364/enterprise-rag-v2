"""Access auditing is mandatory persistence, never an authorization mutation."""

import pytest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.domain.observability.sink import AuditPersistenceError
from app.infrastructure.persistence.sqlite_data_query_rule_store import SqliteDataQueryRuleStore
from app.infrastructure.persistence.tables import DataQueryRuleAuditRow
from app.tests.test_data_query_rule_service import stack


@pytest.mark.parametrize("stage", ["routing", "primary"])
def test_shared_access_guard_records_the_actual_calling_stage(stage):
    from app.application.data_services.data_platform_runtime import CurrentDataQueryRuleAccess

    now = datetime.now(UTC)
    actor = SimpleNamespace(actor_id="actor", auth_session_id="session", authorization_revision=3)
    session = SimpleNamespace(
        user_id="actor", revoked_at=None, expires_at=now + timedelta(minutes=1)
    )
    checks, audits = [], []
    guard = CurrentDataQueryRuleAccess(
        identities=SimpleNamespace(get_session=lambda _: session),
        capabilities=SimpleNamespace(resolve_actor=lambda _: actor),
        rules=SimpleNamespace(require_query=lambda **values: checks.append(values)),
        record_access=lambda **values: audits.append(values),
        clock=lambda: now,
    )
    guard(
        SimpleNamespace(actor_context=actor, request_context=SimpleNamespace(request_id="request")),
        ("sales_amount_total",),
        stage=stage,
    )
    assert checks == [{"actor": actor, "rule_id": "sales_amount_total"}]
    assert audits[0]["stage"] == stage
    assert audits[0]["outcome"] == "allowed"
    assert audits[0]["request_id"] == "request"


def test_access_audit_is_durable_immutable_and_preserves_authorization_revision():
    sessions, identities, admin, _, _, _, store, _ = stack()
    revision = identities.roles.get_authorization_revision()
    assert not store.has_history()
    store.record_access(
        rule_id="sales_amount_total",
        actor_id=admin.user_id,
        request_id="query-request-1",
        stage="entry",
        outcome="allowed",
        authorization_revision=revision,
    )
    assert identities.roles.get_authorization_revision() == revision
    assert store.get_state("sales_amount_total") is None
    assert SqliteDataQueryRuleStore(sessions).has_history()
    with sessions() as session:
        row = session.scalar(select(DataQueryRuleAuditRow))
        assert row.rule_id == "sales_amount_total"
        assert row.actor_id == admin.user_id
        assert row.reason == "DATA_QUERY_ACCESS"
        assert row.previous_value_json == {}
        assert row.new_value_json == {
            "request_id": "query-request-1",
            "stage": "entry",
            "outcome": "allowed",
        }
        assert row.authorization_revision == revision
    for sql in (
        "UPDATE data_query_rule_audit SET reason='changed'",
        "DELETE FROM data_query_rule_audit",
    ):
        with sessions() as session, pytest.raises(IntegrityError, match="immutable"):
            session.execute(text(sql))


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor_id", ""),
        ("actor_id", " "),
        ("request_id", ""),
        ("request_id", "x" * 129),
        ("authorization_revision", -1),
    ],
)
def test_invalid_audit_identity_fails_closed_without_writing(field, value):
    sessions, _, admin, _, _, _, store, _ = stack()
    values = dict(
        rule_id="sales_amount_total",
        actor_id=admin.user_id,
        request_id="query-request-1",
        stage="exit",
        outcome="denied",
        authorization_revision=1,
    )
    values[field] = value
    with pytest.raises(AuditPersistenceError, match="audit_persistence_unavailable"):
        store.record_access(**values)
    with sessions() as session:
        assert session.scalar(select(DataQueryRuleAuditRow)) is None


@pytest.mark.parametrize("fail_on_commit", [False, True])
def test_audit_storage_failure_is_typed_and_hides_connection_details(fail_on_commit):
    class BrokenSession:
        def __enter__(self):
            if not fail_on_commit:
                raise OSError("secret connection and raw rows")
            return self

        def __exit__(self, *args):
            return False

        def add(self, row):
            pass

        def commit(self):
            raise OSError("secret connection and raw rows")

    store = SqliteDataQueryRuleStore(BrokenSession)
    with pytest.raises(AuditPersistenceError) as failure:
        store.record_access(
            rule_id="sales_amount_total",
            actor_id="actor-1",
            request_id="query-request-1",
            stage="exit",
            outcome="allowed",
            authorization_revision=1,
        )
    assert str(failure.value) == "audit_persistence_unavailable"
    assert failure.value.__suppress_context__
