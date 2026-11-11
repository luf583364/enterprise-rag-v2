"""Independent acceptance: real owned files/SQLite and a captured fake transport.

No provider or shared service is contacted. Timing is diagnostic, not a latency SLO.
"""

import io
import json
import socket
from dataclasses import replace
from datetime import timedelta
from statistics import median
from time import perf_counter
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import event, select

from app.application.access.network_policy_service import NetworkPolicyError
from app.domain.network_policy.contracts import (
    AttachmentModelPreauthorizationRuleV1,
    SourceAuthorizationV1,
)
from app.infrastructure import governed_http as http
from app.infrastructure.persistence.tables import EgressGrantRow
from app.tests.test_network_mode_context import _call, _source
from app.tests.test_network_original_sources import (
    _ready,
    configured as configured,
    grants as grants,
    harness as harness,
    original as original,
    sources as sources,
)
from app.tests.test_network_source_service import _grant, _meta


def _rule(h, **changes):
    binding = _call(h, h.context, h.raw).binding
    return AttachmentModelPreauthorizationRuleV1(
        **{
            "policy_id": "synthetic-attachment-policy",
            "revision": 1,
            "approval_ref": "synthetic-deployment-approval",
            "workspace_id": h.context.workspace_id,
            "data_profile_version": h.context.data_profile_version,
            "destination_id": binding.destination_id,
            "destination_revision": binding.destination_revision,
            "purposes": ("answer",),
            **changes,
        }
    )


def _employee(h):
    h.actor = h.current = replace(
        h.current,
        role_keys=("viewer",),
        capability_keys=frozenset({"network.external_model.use"}),
    )
    assert not h.current.has_capability("network.egress_grant.manage")


@pytest.fixture
def capture_transport(monkeypatch):
    """Execute the actual adapter checks; replace only DNS and the socket transport."""
    captured = []

    class Connection:
        def __init__(self, *_):
            self.sock = SimpleNamespace(settimeout=lambda *_: None, shutdown=lambda *_: None)

        def connect(self):
            pass

        def request(self, method, path, body, headers):
            captured.append({"method": method, "path": path, "body": json.loads(body)})

        def getresponse(self):
            body = io.BytesIO(b'{"result":"synthetic-only"}')
            return SimpleNamespace(
                status=200,
                getheader=lambda _name, default=None: default,
                read1=body.read1,
                close=body.close,
            )

        def close(self):
            pass

    monkeypatch.setattr(
        http, "_resolve", lambda *_: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr(http, "_PinnedHTTPSConnection", Connection)
    return captured


def _send(h, call):
    destination = next(
        item for item in h.models.destinations if item.destination_id == call.binding.destination_id
    )
    return http.GovernedHttpClient().request_json(
        destination,
        destination.base_url,
        payload={"text": call.input_text.get_secret_value()},
        authorize=lambda: h.network.authorize_call(call),
    )


@pytest.mark.parametrize("derived", [False, True], ids=["original", "extracted"])
def test_employee_without_grant_uses_real_owned_source_and_captured_transport(
    original,
    capture_transport,
    derived,
    monkeypatch,
):
    h = original
    source = h.sources.attachment_source(_ready(h)) if derived else h.raw
    _employee(h)
    h.network.attachment_preauthorizations = lambda: (_rule(h),)
    monkeypatch.setattr(
        h.network_store,
        "list_grants",
        lambda *_a, **_kw: pytest.fail("preauthorized source queried grants"),
    )
    assert _send(h, _call(h, h.context, source)) == {"result": "synthetic-only"}
    assert len(capture_transport) == 1
    with h.sessions() as session:
        assert session.scalars(select(EgressGrantRow)).all() == []


@pytest.mark.parametrize(
    "change",
    [
        "policy_off",
        "workspace",
        "profile",
        "recipient",
        "purpose",
        "no_model_permission",
        "wrong_original_ref",
        "file_tampered",
        "file_revoked",
        "out_of_scope",
        "credentials",
    ],
)
def test_denial_reaches_no_transport(original, capture_transport, change):
    h = original
    _employee(h)
    rule = _rule(h)
    call = _call(h, h.context, h.raw)
    if change == "workspace":
        rule = _rule(h, workspace_id="other-workspace")
    elif change == "profile":
        rule = _rule(h, data_profile_version="other-profile")
    elif change == "recipient":
        rule = _rule(h, destination_revision=rule.destination_revision + 1)
    elif change == "purpose":
        rule = _rule(h, purposes=("ocr",))
    elif change == "no_model_permission":
        h.current = replace(h.current, capability_keys=frozenset())
    elif change == "wrong_original_ref":
        call = call.model_copy(
            update={
                "input_sources": (
                    h.raw.model_copy(update={"source_id": "original:att_" + "f" * 32}),
                )
            }
        )
    elif change == "file_tampered":
        path = h.original_root / h.original_record.attachment_ref / "original.txt"
        path.write_bytes(b"Unapproved replacement of original contents")
    elif change == "file_revoked":
        h.catalog.revoke(h.original_record.attachment_ref, h.actor.actor_id)
    elif change == "out_of_scope":
        h.sources.original_scope_contains = lambda *_: False
    elif change == "credentials":
        call = call.model_copy(
            update={"input_text": SecretStr("Authorization: Bearer abcdefghijklmnopqrstuvwxyz")}
        )
    h.network.attachment_preauthorizations = lambda: () if change == "policy_off" else (rule,)
    with pytest.raises(NetworkPolicyError):
        _send(h, call)
    assert capture_transport == []


def test_login_preparation_cannot_override_current_revocation(
    original, capture_transport, monkeypatch
):
    h = original
    _employee(h)
    h.network.attachment_preauthorizations = lambda: (_rule(h),)
    prepared = h.network.availability(h.actor, h.auth.session_id, h.runtime)
    assert prepared.attachment_preauthorization is not None

    def resolve(*_):
        # Revoke after adapter's first authorization, before its second check/connect.
        h.current = replace(h.current, capability_keys=frozenset())
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]

    monkeypatch.setattr(http, "_resolve", resolve)
    with pytest.raises(NetworkPolicyError, match="network_permission_denied"):
        _send(h, _call(h, h.context, h.raw))
    assert capture_transport == []


def test_preauthorization_metadata_audit_failure_blocks_transport(
    original,
    capture_transport,
    monkeypatch,
):
    from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyStoreError

    h = original
    _employee(h)
    h.network.attachment_preauthorizations = lambda: (_rule(h),)
    audit = h.network_store._audit

    def fail_metadata(session, scope, actor_id, request_id, trace_id, operation, *rest):
        if operation == "attachment_policy_sources":
            raise NetworkPolicyStoreError("synthetic_metadata_audit_unavailable")
        return audit(session, scope, actor_id, request_id, trace_id, operation, *rest)

    monkeypatch.setattr(h.network_store, "_audit", fail_metadata)
    with pytest.raises(NetworkPolicyError, match="required_audit_unavailable"):
        _send(h, _call(h, h.context, h.raw))
    assert capture_transport == []


def test_attachment_policy_does_not_launder_database_parent(original, capture_transport):
    h = original
    _employee(h)
    h.network.attachment_preauthorizations = lambda: (_rule(h),)
    database = _source("database_record", "database-origin")
    summary = _source("conversation_turn", "derived-summary")
    facts = (
        SourceAuthorizationV1(
            source=summary,
            parents=(h.raw, database),
            in_request_scope=True,
            currently_readable=True,
            lineage_resolved=True,
        ),
        SourceAuthorizationV1(
            source=database, in_request_scope=True, currently_readable=True, lineage_resolved=True
        ),
    )
    h.network.source_authorizations = lambda call: h.sources.source_authorizations(
        call,
        conversation_sources=facts,
    )
    call = _call(h, h.context, h.raw).model_copy(update={"input_sources": (h.raw, summary)})
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _send(h, call)
    assert capture_transport == []


def test_grant_lookup_cost_is_removed_without_skipping_source_and_identity_checks(
    original,
    monkeypatch,
    record_property,
):
    h = original
    h.sources.create_grant(h.network_scope, _grant(h, h.raw), **_meta(h))
    _employee(h)
    call = _call(h, h.context, h.raw)
    counts = {"grant_queries": 0, "selects": 0, "source_reads": 0, "identity_reads": 0}
    actual_grants = h.network_store.list_grants
    actual_sources = h.network.source_authorizations
    actual_identity = h.network.current_actor

    def count_grants(*args, **kwargs):
        counts["grant_queries"] += 1
        return actual_grants(*args, **kwargs)

    def count_sources(call):
        counts["source_reads"] += 1
        return actual_sources(call)

    def count_identity(actor_id):
        counts["identity_reads"] += 1
        return actual_identity(actor_id)

    def count_sql(_conn, _cursor, statement, _parameters, _context, _many):
        counts["selects"] += int(statement.lstrip().upper().startswith("SELECT"))

    monkeypatch.setattr(h.network_store, "list_grants", count_grants)
    h.network.source_authorizations = count_sources
    h.network.current_actor = count_identity
    result = {}
    event.listen(h.engine, "before_cursor_execute", count_sql)
    try:
        for label, rules in (("legacy_exact_grant", ()), ("enterprise_policy", (_rule(h),))):
            h.network.attachment_preauthorizations = lambda rules=rules: rules
            counts.update(dict.fromkeys(counts, 0))
            durations = []
            for _ in range(8):
                started = perf_counter()
                assert h.network.authorize_call(call).outcome == "allow"
                durations.append(round((perf_counter() - started) * 1000, 3))
            result[label] = {
                **counts,
                "calls": 8,
                "ms_samples": durations,
                "median_ms": round(median(durations), 3),
            }
    finally:
        event.remove(h.engine, "before_cursor_execute", count_sql)
    assert result["legacy_exact_grant"]["grant_queries"] == 8
    assert result["enterprise_policy"]["grant_queries"] == 0
    assert result["enterprise_policy"]["selects"] < result["legacy_exact_grant"]["selects"]
    for item in result.values():
        assert item["identity_reads"] == item["source_reads"] == 8
    record_property("synthetic_authorization_measurement", json.dumps(result, ensure_ascii=False))


def test_preauthorization_outlives_fifteen_minutes_without_extending_call_budget():
    from app.domain.network_policy.policy import authorize_egress
    from app.tests.test_attachment_model_preauthorization import attachment_state
    from app.tests.test_network_policy import NOW

    call, facts, actor, auth = attachment_state()
    later = NOW + timedelta(minutes=20)
    call = call.model_copy(update={"deadline": NOW + timedelta(minutes=30)})
    assert auth.expires_at > later
    assert not facts.grants
    assert (
        authorize_egress(call, facts, actor=actor, auth_session=auth, now=later).outcome == "allow"
    )
    expired_call = call.model_copy(update={"deadline": later})
    assert (
        authorize_egress(
            expired_call,
            facts,
            actor=actor,
            auth_session=auth,
            now=later,
        ).reason_code
        == "egress_budget_exceeded"
    )
