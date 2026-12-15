"""Pure synthetic permit checks; no producer, model, database or network is invoked."""

from dataclasses import replace
from datetime import timedelta
from hashlib import sha256

import pytest
from pydantic import SecretStr, ValidationError

from app.domain.network_policy.contracts import (
    EgressGrantCreateV1,
    SyntheticPlanningInputV1,
    SyntheticPlanningPermitV1,
    TurnAdmissionV1,
)
from app.tests.test_network_policy import NOW, authorized_source, evaluate, source, state


def planning_state(*, method="cloud", step=1):
    call, facts, actor, auth = state(
        method=method, purpose="analysis_planning", internal=method == "intranet"
    )
    context = call.context.model_copy(update={"trace_id": call.context.request_id})
    projection = SyntheticPlanningInputV1.create(
        source_id="synthetic-planning-1",
        producer_ref_hash="1" * 64,
        scenario_ref_hash="2" * 64,
        request_ref_hash="3" * 64,
        scope_grant_hash="4" * 64,
        runtime_lineage_hash="5" * 64,
        request_id=context.request_id,
        trace_id=context.trace_id,
        actor_id=context.actor_id,
        workspace_id=context.workspace_id,
        data_profile_version=context.data_profile_version,
        release_id=context.release_id,
        source_binding_version=context.source_binding_version,
        authorization_revision=3,
        grant_issued_at=NOW - timedelta(seconds=1),
        grant_expires_at=NOW + timedelta(minutes=1),
        planner_request_hash="d" * 64,
        step_index=step,
        result_ref_hashes=() if step == 1 else ("6" * 64,),
        observation_ref_hashes=() if step == 1 else ("7" * 64,),
        prompt_hash=sha256(call.input_text.get_secret_value().encode()).hexdigest(),
        authorized_until=NOW + timedelta(seconds=8),
    )
    permit = SyntheticPlanningPermitV1(input=projection, context=context, binding=call.binding)
    return (
        call.model_copy(
            update={
                "context": context,
                "synthetic_planning": permit,
                "input_sources": (projection.source,),
            }
        ),
        facts.model_copy(update={"sources": (authorized_source(projection.source),), "grants": ()}),
        actor,
        auth,
    )


def reseal(call, facts, **updates):
    """Supply coherent fresh source facts to isolate an individual policy check."""
    permit = call.synthetic_planning
    projection = SyntheticPlanningInputV1.create(
        source_id=permit.input.source.source_id,
        **{**permit.input.model_dump(exclude={"source"}), **updates},
    )
    return (
        call.model_copy(
            update={
                "input_sources": (projection.source,),
                "synthetic_planning": permit.model_copy(update={"input": projection}),
            }
        ),
        facts.model_copy(update={"sources": (authorized_source(projection.source),)}),
    )


@pytest.mark.parametrize("method", ["cloud", "intranet"])
@pytest.mark.parametrize("step", [1, 2])
def test_exact_synthetic_planning_permit_passes_existing_gates(method, step):
    assert evaluate(*planning_state(method=method, step=step)).outcome == "allow"


def test_factory_seals_complete_projection_without_self_reference():
    call, _, _, _ = planning_state()
    projection = call.synthetic_planning.input
    assert projection.source.version == projection.planner_request_hash
    assert projection.source.content_hash == projection.projection_hash
    assert SyntheticPlanningInputV1.model_validate(projection.model_dump()) == projection
    for field, value in (
        ("planner_request_hash", "e" * 64),
        ("prompt_hash", "e" * 64),
        ("authorized_until", NOW),
    ):
        with pytest.raises(ValidationError):
            SyntheticPlanningInputV1.model_validate({**projection.model_dump(), field: value})


@pytest.mark.parametrize(
    "field",
    [
        "producer_ref_hash",
        "scenario_ref_hash",
        "request_ref_hash",
        "scope_grant_hash",
        "runtime_lineage_hash",
        "result_ref_hashes",
        "observation_ref_hashes",
    ],
)
def test_factory_requires_complete_ref_hashes(field):
    call, _, _, _ = planning_state(step=2)
    with pytest.raises(ValidationError):
        SyntheticPlanningInputV1.create(
            source_id="source",
            **{
                **call.synthetic_planning.input.model_dump(exclude={"source"}),
                field: ("invalid",) if field.endswith("hashes") else "invalid",
            },
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"step_index": 1},
        {"result_ref_hashes": ()},
        {"observation_ref_hashes": ()},
        {"result_ref_hashes": ("6" * 64,) * 2},
        {"step_index": True},
    ],
)
def test_factory_rejects_missing_duplicate_or_wrong_step_pairs(updates):
    call, _, _, _ = planning_state(step=2)
    with pytest.raises(ValidationError):
        SyntheticPlanningInputV1.create(
            source_id="source",
            **{
                **call.synthetic_planning.input.model_dump(exclude={"source"}),
                **updates,
            },
        )


def test_missing_or_bypassed_permit_is_not_authority():
    call, facts, actor, auth = planning_state()
    assert (
        evaluate(call.model_copy(update={"synthetic_planning": None}), facts, actor, auth).outcome
        == "deny"
    )
    tampered = call.synthetic_planning.input.model_copy(update={"prompt_hash": "f" * 64})
    assert (
        evaluate(
            call.model_copy(
                update={
                    "synthetic_planning": call.synthetic_planning.model_copy(
                        update={"input": tampered}
                    ),
                }
            ),
            facts,
            actor,
            auth,
        ).outcome
        == "deny"
    )
    for purpose in ("answer", "query_understanding", "attachment_analysis"):
        binding = call.binding.model_copy(update={"purpose": purpose})
        changed = call.model_copy(
            update={
                "binding": binding,
                "synthetic_planning": call.synthetic_planning.model_copy(
                    update={"binding": binding}
                ),
            }
        )
        assert evaluate(changed, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize(
    "field,value",
    [
        ("request_id", "other"),
        ("actor_id", "other"),
        ("workspace_id", "other"),
        ("release_id", "other"),
        ("data_profile_version", "other"),
        ("source_binding_version", "other"),
        ("network_binding_revision", 2),
        ("recipient_set_hash", "e" * 64),
        ("authorization_revision", 4),
    ],
)
def test_permit_is_bound_to_complete_network_context(field, value):
    call, facts, actor, auth = planning_state()
    context = call.context.model_copy(update={field: value})
    assert (
        evaluate(call.model_copy(update={"context": context}), facts, actor, auth).outcome == "deny"
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("request_id", "other"),
        ("trace_id", "other"),
        ("actor_id", "other"),
    ],
)
def test_request_ref_cannot_be_rebound_even_with_resealed_projection(field, value):
    call, facts, actor, auth = planning_state()
    call, facts = reseal(call, facts, **{field: value})
    assert evaluate(call, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize(
    "updates",
    [
        {"data_profile_version": "other"},
        {"authorized_until": NOW},
        {"authorized_until": NOW + timedelta(seconds=11)},
        {"prompt_hash": "f" * 64},
    ],
)
def test_projection_profile_prompt_and_absolute_deadline_remain_exact(updates):
    call, facts, actor, auth = planning_state()
    call, facts = reseal(call, facts, **updates)
    assert evaluate(call, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize(
    "updates",
    [
        {"authorization_revision": 4},
        {"grant_issued_at": NOW + timedelta(seconds=1)},
        {"grant_expires_at": NOW + timedelta(seconds=7)},
        {"grant_revalidate_at": NOW + timedelta(seconds=7)},
    ],
)
def test_current_scope_authority_bounds_are_retained(updates):
    call, facts, actor, auth = planning_state()
    call, facts = reseal(call, facts, **updates)
    assert evaluate(call, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize("field", ["release_id", "source_binding_version", "workspace_id"])
def test_lineage_cannot_be_rebound(field):
    call, facts, actor, auth = planning_state()
    call, facts = reseal(call, facts, **{field: "other"})
    assert evaluate(call, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize("method", ["cloud", "intranet"])
@pytest.mark.parametrize(
    "kind",
    [
        "document",
        "attachment",
        "public_web",
        "database_record",
        "analytics_summary",
        "synthetic_tool_observation",
    ],
)
def test_no_other_source_can_be_mixed_into_synthetic_planning(method, kind):
    call, facts, actor, auth = planning_state(method=method)
    extra = source(kind, "other-source")
    call = call.model_copy(update={"input_sources": (*call.input_sources, extra)})
    facts = facts.model_copy(update={"sources": (*facts.sources, authorized_source(extra))})
    assert evaluate(call, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize("method", ["cloud", "intranet"])
def test_unique_root_cannot_hide_database_parent_or_repeat(method):
    call, facts, actor, auth = planning_state(method=method)
    row = source("database_record", "row")
    hidden = facts.model_copy(
        update={
            "sources": (
                authorized_source(call.input_sources[0], parents=(row,)),
                authorized_source(row),
            )
        }
    )
    assert evaluate(call, hidden, actor, auth).outcome == "deny"
    assert (
        evaluate(
            call.model_copy(update={"input_sources": call.input_sources * 2}), facts, actor, auth
        ).outcome
        == "deny"
    )


@pytest.mark.parametrize(
    "attribute", ["currently_readable", "in_request_scope", "lineage_resolved"]
)
def test_synthetic_label_does_not_replace_current_source_access(attribute):
    call, facts, actor, auth = planning_state()
    changed = facts.model_copy(
        update={"sources": (facts.sources[0].model_copy(update={attribute: False}),)}
    )
    assert evaluate(call, changed, actor, auth).outcome == "deny"
    assert evaluate(call, facts.model_copy(update={"sources": ()}), actor, auth).outcome == "deny"


def test_source_version_and_actual_full_prompt_are_checked_again():
    call, facts, actor, auth = planning_state()
    fact = facts.sources[0]
    changed = fact.model_copy(
        update={"source": fact.source.model_copy(update={"version": "other"})}
    )
    assert (
        evaluate(call, facts.model_copy(update={"sources": (changed,)}), actor, auth).reason_code
        == "source_version_changed"
    )
    assert (
        evaluate(
            call.model_copy(
                update={"input_text": SecretStr("different instructions + same observations")}
            ),
            facts,
            actor,
            auth,
        ).outcome
        == "deny"
    )


@pytest.mark.parametrize("method", ["cloud", "intranet"])
def test_optional_goal_turn_needs_this_request_purpose_recipient_admission(method):
    call, facts, actor, auth = planning_state(method=method)
    turn = source("conversation_turn", "goal-turn")
    admission = TurnAdmissionV1(
        source=turn,
        request_id=call.context.request_id,
        session_id=call.context.conversation_session_id,
        network_binding_revision=call.context.network_binding_revision,
        recipient_set_hash=call.context.recipient_set_hash,
        purposes=("analysis_planning",),
    )
    call = call.model_copy(update={"input_sources": (*call.input_sources, turn)})
    facts = facts.model_copy(
        update={
            "sources": (*facts.sources, authorized_source(turn)),
            "turn_admissions": (admission,),
        }
    )
    assert evaluate(call, facts, actor, auth).outcome == "allow"
    for field, value in (
        ("request_id", "previous-request"),
        ("session_id", "other"),
        ("network_binding_revision", 2),
        ("recipient_set_hash", "e" * 64),
        ("purposes", ("answer",)),
    ):
        changed = facts.model_copy(
            update={"turn_admissions": (admission.model_copy(update={field: value}),)}
        )
        assert evaluate(call, changed, actor, auth).outcome == "deny"
    assert (
        evaluate(call, facts.model_copy(update={"turn_admissions": ()}), actor, auth).outcome
        == "deny"
    )
    assert (
        evaluate(
            call.model_copy(update={"input_sources": (*call.input_sources, turn)}),
            facts,
            actor,
            auth,
        ).outcome
        == "deny"
    )


def test_existing_capability_destination_budget_audit_and_secret_gates_still_apply():
    call, facts, actor, auth = planning_state()
    assert (
        evaluate(call, facts, replace(actor, capability_keys=frozenset()), auth).reason_code
        == "network_permission_denied"
    )
    assert (
        evaluate(
            call,
            facts.model_copy(update={"disabled_connection_ids": (call.binding.connection_id,)}),
            actor,
            auth,
        ).reason_code
        == "egress_destination_denied"
    )
    assert (
        evaluate(call.model_copy(update={"input_tokens": 21}), facts, actor, auth).reason_code
        == "egress_budget_exceeded"
    )
    assert (
        evaluate(call, facts.model_copy(update={"audit_available": False}), actor, auth).reason_code
        == "required_audit_unavailable"
    )
    text = "Bearer abcdefghijklmnop"
    call, facts = reseal(call, facts, prompt_hash=sha256(text.encode()).hexdigest())
    assert (
        evaluate(
            call.model_copy(update={"input_text": SecretStr(text)}), facts, actor, auth
        ).reason_code
        == "sensitive_input_detected"
    )


def test_synthetic_kind_is_not_a_general_grant_or_legacy_answer_source():
    call, facts, actor, auth = state()
    assert evaluate(call, facts, actor, auth).outcome == "allow"
    with pytest.raises(ValidationError):
        EgressGrantCreateV1.model_validate(
            {
                **facts.grants[0].model_dump(include=set(EgressGrantCreateV1.model_fields)),
                "source_kind": "synthetic_tool_observation",
            }
        )
    synthetic_call, _, _, _ = planning_state()
    synthetic = synthetic_call.input_sources[0]
    assert (
        evaluate(
            call.model_copy(update={"input_sources": (synthetic,)}),
            facts.model_copy(update={"sources": (authorized_source(synthetic),)}),
            actor,
            auth,
        ).outcome
        == "deny"
    )
