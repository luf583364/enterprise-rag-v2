"""Pure policy fixtures; no transport, model, or business database calls."""

from datetime import timedelta
from hashlib import sha256

import pytest
from pydantic import SecretStr, ValidationError

from app.domain.network_policy.contracts import (
    BusinessPlanningApprovalV1,
    BusinessPlanningInputV1,
    BusinessPlanningPermitV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_network_policy import NOW, authorized_source, evaluate, source, state


def planning_state():
    call, facts, actor, auth = state(method="intranet", purpose="analysis_planning", internal=True)
    approval = BusinessPlanningApprovalV1(
        approval_id="synthetic-local-approval",
        revision=1,
        max_call_seconds=5,
        context=call.context,
        binding=call.binding,
        request_ref_hash="1" * 64,
        scope_grant_hash="2" * 64,
        runtime_lineage_hash="3" * 64,
        issued_at=NOW - timedelta(seconds=1),
        expires_at=NOW + timedelta(seconds=20),
    )
    projection = BusinessPlanningInputV1.create(
        source_id="synthetic-business-input",
        approval_hash=canonical_sha256(approval),
        planner_request_hash="4" * 64,
        prompt_hash=sha256(call.input_text.get_secret_value().encode()).hexdigest(),
        authorized_until=NOW + timedelta(seconds=8),
    )
    return (
        call.model_copy(
            update={
                "business_planning": BusinessPlanningPermitV1(input=projection, approval=approval),
                "input_sources": (projection.source,),
            }
        ),
        facts.model_copy(
            update={
                "sources": (authorized_source(projection.source),),
                "grants": (),
                "destinations": (
                    facts.destinations[0].model_copy(
                        update={
                            "base_url": "http://127.0.0.1:12345/v1",
                            "allowed_ip_ranges": ("127.0.0.1/32",),
                        }
                    ),
                ),
            }
        ),
        actor,
        auth,
    )


def test_explicit_exact_loopback_fixture_passes_original_policy_gates():
    assert evaluate(*planning_state()).outcome == "allow"


@pytest.mark.parametrize(
    "url,ranges",
    [
        ("https://cloud.example.test/v1", ()),
        ("http://10.0.0.2:12345/v1", ("10.0.0.2/32",)),
        ("http://localhost:12345/v1", ("127.0.0.1/32",)),
        ("http://127.0.0.1/v1", ("127.0.0.1/32",)),
        ("http://127.0.0.1:12345/v1", ("127.0.0.0/8",)),
    ],
)
def test_local_label_alone_does_not_approve_receiver(url, ranges):
    call, facts, actor, auth = planning_state()
    facts = facts.model_copy(
        update={
            "destinations": (
                facts.destinations[0].model_copy(
                    update={"base_url": url, "allowed_ip_ranges": ranges}
                ),
            )
        }
    )
    assert evaluate(call, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize(
    "change",
    [
        "no_permit",
        "prompt",
        "extra_source",
        "parent",
        "unreadable",
        "expired",
        "approval_hash",
        "recipient",
        "model_revision",
        "audit",
        "cloud",
        "wrong_purpose",
    ],
)
def test_business_inputs_fail_closed_for_changed_authority_or_content(change):
    call, facts, actor, auth = planning_state()
    permit = call.business_planning
    if change == "no_permit":
        call = call.model_copy(update={"business_planning": None})
    elif change == "prompt":
        call = call.model_copy(update={"input_text": SecretStr("unapproved tool instructions")})
    elif change == "extra_source":
        call = call.model_copy(
            update={"input_sources": (*call.input_sources, source("conversation_turn"))}
        )
    elif change in {"parent", "unreadable"}:
        fact = facts.sources[0].model_copy(
            update={"parents": (source(),)} if change == "parent" else {"currently_readable": False}
        )
        facts = facts.model_copy(update={"sources": (fact,)})
    elif change == "audit":
        facts = facts.model_copy(update={"audit_available": False})
    elif change == "cloud":
        call = call.model_copy(
            update={"context": call.context.model_copy(update={"answer_method": "cloud"})}
        )
    elif change == "wrong_purpose":
        call = call.model_copy(
            update={"binding": call.binding.model_copy(update={"purpose": "answer"})}
        )
    elif change in {"recipient", "model_revision"}:
        approval = permit.approval
        approval = (
            approval.model_copy(
                update={
                    "context": approval.context.model_copy(update={"recipient_set_hash": "e" * 64})
                }
            )
            if change == "recipient"
            else approval.model_copy(
                update={"binding": approval.binding.model_copy(update={"model_revision": 2})}
            )
        )
        call = call.model_copy(
            update={"business_planning": permit.model_copy(update={"approval": approval})}
        )
    else:
        projection = permit.input.model_copy(
            update={"authorized_until": NOW} if change == "expired" else {"approval_hash": "e" * 64}
        )
        call = call.model_copy(
            update={"business_planning": permit.model_copy(update={"input": projection})}
        )
    assert evaluate(call, facts, actor, auth).outcome == "deny"


def test_approval_cannot_accept_cloud_or_add_extra_business_fields():
    call, *_ = planning_state()
    approval = call.business_planning.approval.model_dump()
    with pytest.raises(ValidationError):
        BusinessPlanningApprovalV1.model_validate(approval | {"customer": "not-approved"})
    with pytest.raises(ValidationError):
        BusinessPlanningApprovalV1.model_validate(
            approval | {"context": call.context.model_copy(update={"answer_method": "cloud"})}
        )


def test_input_complete_identity_is_versioned_and_hashed_without_raw_values():
    call, *_ = planning_state()
    value = call.business_planning.input
    assert BusinessPlanningInputV1.model_validate(value.model_dump()) == value
    assert "value_decimal" not in value.model_dump()
    with pytest.raises(ValidationError):
        BusinessPlanningInputV1.model_validate(
            value.model_dump() | {"planner_request_hash": "f" * 64}
        )
