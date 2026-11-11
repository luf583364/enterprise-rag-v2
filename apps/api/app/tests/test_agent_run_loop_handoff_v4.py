"""State-only loop handoff checks; no resolver, model, provider or business I/O."""

from __future__ import annotations

from datetime import timedelta
from itertools import product

import pytest
from pydantic import ValidationError

from app.domain.agent_run.artifact_schema_versions import (
    GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.state_v3 import AgentRunStatePatchV3, AgentRunStateV3
from app.domain.agent_run.state_v3 import apply_state_patch_v3
from app.domain.agent_run.state_v2 import AgentRunControlStateV2
from app.domain.agent_run.state_v4 import (
    AgentRunStatePatchV4,
    AgentRunStateV4,
    apply_state_patch_v4,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_agent_run_state_v3 import (
    NOW,
    _execution_refs,
    _next,
    _ref,
    _route_refs,
    _state,
)
from app.tests.test_agent_run_state_v4 import _v4

HANDOFF_FIELD = "execution_loop_evidence_input_ref"
HANDOFF_SCHEMA = "execution-loop-evidence-input.v1"
EVIDENCE_FIELDS = ("evidence_bundle_ref", "citation_catalog_ref", "analysis_input_ref")
EVIDENCE_V2 = (
    "governed-evidence-bundle.v2",
    "evidence-citation-catalog.v2",
    "analysis-input.v2",
)
EVIDENCE_V3 = tuple(value.removesuffix("v2") + "v3" for value in EVIDENCE_V2)


def _handoff(*, seed: str = "a", schema: str = HANDOFF_SCHEMA):
    return _ref("loop-evidence-input", schema, seed=seed)


def _batch(name: str = "executed-child"):
    return _ref(name, "execution-result-batch.v2", seed="b")


def _executing() -> AgentRunStateV4:
    refs = _execution_refs()
    refs["execution_input_ref"] = _ref(
        "execution-input-v3", GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION
    )
    return _v4(
        lifecycle="executing",
        **_route_refs(),
        **refs,
        next_action=_next("execute_plan", "EXECUTING"),
    )


def _patch(state, *, source_node="execution", **updates) -> AgentRunStatePatchV4:
    return AgentRunStatePatchV4(
        **{
            "agent_run_id": state.agent_run_id,
            "expected_revision": state.revision,
            "source_node": source_node,
            "idempotency_key": f"loop-patch-{state.revision}",
            "updated_at": state.updated_at + timedelta(seconds=1),
            **updates,
        }
    )


def _completed_loop() -> AgentRunStateV4:
    state = _executing()
    return apply_state_patch_v4(
        state,
        _patch(
            state,
            lifecycle="execution_ready",
            execution_loop_evidence_input_ref=_handoff(),
            append_execution_batch_refs=(_batch(),),
            next_action=_next("process_evidence", "LOOP_EXECUTED"),
        ),
    )


def _processing(*, handoff: bool) -> AgentRunStateV4:
    if handoff:
        state = _completed_loop()
    else:
        state = AgentRunStateV4.model_validate(
            {
                **_executing().model_dump(),
                "lifecycle": "execution_ready",
                "execution_batch_refs": (_batch(),),
                "next_action": _next("process_evidence", "EXECUTED"),
            }
        )
    return apply_state_patch_v4(
        state,
        _patch(
            state,
            source_node="evidence",
            lifecycle="evidence_processing",
            next_action=_next("process_evidence", "EVIDENCE_PROCESSING"),
        ),
    )


def _evidence_refs(schemas=EVIDENCE_V3):
    return {
        field: _ref(field.removesuffix("_ref"), schema, seed="c")
        for field, schema in zip(EVIDENCE_FIELDS, schemas, strict=True)
    }


def _evidence_patch(state, **updates):
    return _patch(
        state,
        source_node="evidence",
        lifecycle="evidence_ready",
        next_action=_next("run_analysis", "EVIDENCE_READY"),
        **{**_evidence_refs(), **updates},
    )


def test_legacy_payload_field_sets_hashes_and_refs_are_unchanged() -> None:
    state = _v4()
    expected = {**_state().model_dump(mode="json"), "schema_version": "agent-run-state.v4"}
    patch = _patch(
        state,
        source_node="query_routing",
        idempotency_key="legacy-shape",
        lifecycle="routing",
        next_action=_next("route_request", "ROUTING_STARTED"),
        append_reason_codes=("ROUTING_STARTED",),
    )
    old_patch = AgentRunStatePatchV3.model_validate(
        {**patch.model_dump(), "schema_version": "agent-run-state-patch.v3"}
    )
    expected_patch = {
        **old_patch.model_dump(mode="json"),
        "schema_version": "agent-run-state-patch.v4",
    }

    assert state.model_dump(mode="json") == expected
    assert patch.model_dump(mode="json") == expected_patch
    assert HANDOFF_FIELD not in state.model_dump()
    assert HANDOFF_FIELD not in patch.model_dump()
    assert _state().state_hash == "b8c5ffbd393e6c026c317b5ecd4813d55a8a24858d9c3dd4171aad32b99c1de3"
    assert state.state_hash == "ac8867989abdd9aeafe5cf2d444cf7fc454ad5201c540ada30c17671ec99e6c2"
    assert patch.patch_hash == "973e63ac222e427a68e3b7c2ca7ba7d87d56eb6c2c396bf0489bdc90d42c05b6"
    assert state.to_ref().artifact_hash == canonical_sha256(expected)
    assert patch.patch_hash == canonical_sha256(expected_patch)
    assert AgentRunStateV4.model_validate_json(state.model_dump_json()) == state
    assert AgentRunStatePatchV4.model_validate_json(patch.model_dump_json()) == patch
    assert (
        AgentRunStateV4.model_validate({**expected, HANDOFF_FIELD: None}).state_hash
        == state.state_hash
    )
    assert (
        AgentRunStatePatchV4.model_validate({**expected_patch, HANDOFF_FIELD: None}).patch_hash
        == patch.patch_hash
    )


def test_execution_sets_handoff_once_preserving_macro_identity_and_native_batches() -> None:
    state = _executing()
    patch = _patch(
        state,
        lifecycle="execution_ready",
        execution_loop_evidence_input_ref=_handoff(),
        append_execution_batch_refs=(_batch("first-child"), _batch("second-child")),
        next_action=_next("process_evidence", "LOOP_EXECUTED"),
    )
    result = apply_state_patch_v4(state, patch)

    assert result.execution_loop_evidence_input_ref == _handoff()
    for field in ("execution_plan_ref", "execution_input_ref", "execution_control_context_ref"):
        assert getattr(result, field) == getattr(state, field)
    assert result.control_state.execution_round == state.control_state.execution_round
    assert result.control_state.bounded_replans_used == state.control_state.bounded_replans_used
    assert result.control_state.superstep == state.control_state.superstep
    assert result.execution_batch_refs == patch.append_execution_batch_refs
    assert result.parent_revision_ref == state.to_ref()
    assert result.control_state.applied_patch_refs[-1].patch_hash == patch.patch_hash
    assert apply_state_patch_v4(result, patch) is result
    assert result.model_dump(mode="json")[HANDOFF_FIELD] == _handoff().model_dump(mode="json")
    assert AgentRunStateV4.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize(
    "source",
    [
        "query_routing",
        "evidence",
        "analysis",
        "delivery",
        "persist_delivery",
        "emit_delivery",
        "orchestrator",
    ],
)
def test_other_layers_cannot_set_even_a_schema_valid_handoff(source) -> None:
    state = _executing()
    patch = _patch(
        state,
        source_node=source,
        lifecycle="execution_ready",
        execution_loop_evidence_input_ref=_handoff(),
        append_execution_batch_refs=(_batch(),),
        next_action=_next("process_evidence", "LOOP_EXECUTED"),
    )
    with pytest.raises(ValueError):
        apply_state_patch_v4(state, patch)


@pytest.mark.parametrize(
    "schema",
    ["execution-loop-evidence-input.v2", "execution-loop-receipt.v1", "execution-result-batch.v2"],
)
def test_only_exact_handoff_schema_is_accepted(schema) -> None:
    with pytest.raises(ValidationError):
        _patch(_executing(), execution_loop_evidence_input_ref=_handoff(schema=schema))
    with pytest.raises(ValidationError):
        _v4(execution_loop_evidence_input_ref=_handoff(schema=schema))


def test_v3_models_reject_handoff_field_even_when_null() -> None:
    for value in (None, _handoff()):
        with pytest.raises(ValidationError):
            _state(**{HANDOFF_FIELD: value})
        with pytest.raises(ValidationError):
            AgentRunStatePatchV3(
                agent_run_id="run-v3",
                expected_revision=1,
                source_node="execution",
                idempotency_key="v3-loop-rejected",
                append_reason_codes=("REJECT_LOOP",),
                updated_at=NOW,
                **{HANDOFF_FIELD: value},
            )


def test_v3_reducer_cannot_accept_v4_loop_patch() -> None:
    state = _state(
        lifecycle="executing",
        **_route_refs(),
        **_execution_refs(),
        next_action=_next("execute_plan", "EXECUTING"),
    )
    with pytest.raises(ValueError):
        apply_state_patch_v3(
            state,
            _patch(
                state,
                lifecycle="execution_ready",
                execution_loop_evidence_input_ref=_handoff(),
                append_execution_batch_refs=(_batch(),),
                next_action=_next("process_evidence", "LOOP_EXECUTED"),
            ),
        )
    with pytest.raises(ValueError):
        apply_state_patch_v3(state, _patch(state, execution_loop_evidence_input_ref=_handoff()))


@pytest.mark.parametrize("field", EVIDENCE_FIELDS)
def test_v3_rejects_new_evidence_schema_without_any_handoff_field(field) -> None:
    ref = _evidence_refs()[field]
    with pytest.raises(ValidationError):
        _state(**{field: ref})
    with pytest.raises(ValidationError):
        AgentRunStatePatchV3(
            agent_run_id="run-v3",
            expected_revision=1,
            source_node="evidence",
            idempotency_key="new-evidence-v3-rejected",
            updated_at=NOW,
            **{field: ref},
        )


def test_handoff_is_immutable_and_explicit_null_cannot_clear_it() -> None:
    state = _completed_loop()
    with pytest.raises(ValueError):
        apply_state_patch_v4(
            state,
            _patch(state, execution_loop_evidence_input_ref=_handoff(seed="d")),
        )
    unchanged_ref = apply_state_patch_v4(
        state,
        _patch(
            state, execution_loop_evidence_input_ref=None, append_reason_codes=("SAME_HANDOFF",)
        ),
    )
    assert (
        unchanged_ref.execution_loop_evidence_input_ref == state.execution_loop_evidence_input_ref
    )


def test_handoff_requires_completed_execution_and_native_batch() -> None:
    state = _executing()
    for updates in (
        {},
        {"lifecycle": "execution_ready", "next_action": _next("process_evidence", "LOOP_EXECUTED")},
    ):
        with pytest.raises(ValueError):
            apply_state_patch_v4(
                state,
                _patch(state, execution_loop_evidence_input_ref=_handoff(), **updates),
            )


def test_restored_handoff_requires_macro_execution_refs_and_native_batches() -> None:
    with pytest.raises(ValidationError):
        _v4(execution_loop_evidence_input_ref=_handoff())
    closed = _completed_loop().model_dump()
    for updates in (
        {"execution_batch_refs": ()},
        {
            "execution_plan_ref": None,
            "execution_input_ref": None,
            "execution_control_context_ref": None,
        },
    ):
        with pytest.raises(ValidationError):
            AgentRunStateV4.model_validate({**closed, **updates})


def test_evidence_patch_closes_v3_only_against_existing_execution_handoff() -> None:
    state = _processing(handoff=True)
    patch = _evidence_patch(state)
    assert patch.execution_loop_evidence_input_ref is None
    result = apply_state_patch_v4(state, patch)
    assert result.lifecycle == "evidence_ready"
    assert result.execution_loop_evidence_input_ref == state.execution_loop_evidence_input_ref
    assert (
        tuple(getattr(result, field).artifact_schema_version for field in EVIDENCE_FIELDS)
        == EVIDENCE_V3
    )
    legacy = _processing(handoff=False)
    with pytest.raises(ValueError):
        apply_state_patch_v4(legacy, _evidence_patch(legacy))
    legacy_result = apply_state_patch_v4(
        legacy, _evidence_patch(legacy, **_evidence_refs(EVIDENCE_V2))
    )
    assert legacy_result.lifecycle == "evidence_ready"
    with pytest.raises(ValidationError):
        AgentRunStateV3.model_validate(
            {**result.model_dump(), "schema_version": "agent-run-state.v3"}
        )


@pytest.mark.parametrize("versions", list(product((0, 1), repeat=3)))
def test_state_handoff_selects_one_exact_evidence_version_combination(versions) -> None:
    schemas = tuple(
        (EVIDENCE_V2, EVIDENCE_V3)[version][index] for index, version in enumerate(versions)
    )
    for handoff in (False, True):
        payload = {**_processing(handoff=handoff).model_dump(), **_evidence_refs(schemas)}
        valid = all(version == int(handoff) for version in versions)
        if valid:
            assert AgentRunStateV4.model_validate(payload)
        else:
            with pytest.raises(ValidationError):
                AgentRunStateV4.model_validate(payload)
    if len(set(versions)) > 1:
        with pytest.raises(ValidationError):
            _evidence_patch(_processing(handoff=False), **_evidence_refs(schemas))


@pytest.mark.parametrize("field", EVIDENCE_FIELDS)
def test_v3_evidence_patch_requires_all_three_refs_and_rejects_unknown_versions(field) -> None:
    state = _processing(handoff=True)
    refs = _evidence_refs()
    refs[field] = None
    with pytest.raises(ValidationError):
        _evidence_patch(state, **refs)
    with pytest.raises(ValidationError):
        AgentRunStateV4.model_validate({**state.model_dump(), **refs})
    refs = _evidence_refs()
    refs[field] = _ref(field, "unknown.v99")
    with pytest.raises(ValidationError):
        _evidence_patch(state, **refs)


@pytest.mark.parametrize("schema", [HANDOFF_SCHEMA, "execution-loop-receipt.v1"])
def test_batch_slot_does_not_accept_loop_artifacts(schema) -> None:
    with pytest.raises(ValidationError):
        _patch(_executing(), append_execution_batch_refs=(_ref("wrong-batch", schema),))


def test_reuse_does_not_append_duplicate_native_batch() -> None:
    state = _completed_loop()
    with pytest.raises(ValueError):
        apply_state_patch_v4(
            state, _patch(state, append_execution_batch_refs=state.execution_batch_refs)
        )


@pytest.mark.parametrize(
    "field", ["execution_plan_ref", "execution_input_ref", "execution_control_context_ref"]
)
def test_handoff_does_not_allow_macro_root_revision_change(field) -> None:
    state = _executing()
    current = getattr(state, field)
    revised = _ref(current.artifact_id, current.artifact_schema_version, revision=2, seed="e")
    with pytest.raises(ValueError):
        apply_state_patch_v4(
            state,
            _patch(
                state,
                lifecycle="execution_ready",
                execution_loop_evidence_input_ref=_handoff(),
                append_execution_batch_refs=(_batch(),),
                next_action=_next("process_evidence", "LOOP_EXECUTED"),
                **{field: revised},
            ),
        )


def test_loop_handoff_does_not_enable_dynamic_delta() -> None:
    state = _processing(handoff=True)
    with pytest.raises(ValueError):
        apply_state_patch_v4(
            state,
            _patch(
                state,
                source_node="evidence",
                lifecycle="delta_required",
                delta_requirement_ref=_ref("loop-delta", "bounded-evidence-delta.v2"),
                next_action=_next("request_bounded_delta", "DELTA_REQUIRED"),
                **_evidence_refs(),
            ),
        )


def test_unset_v4_handoff_preserves_one_formal_delta_and_v2_evidence() -> None:
    state = _processing(handoff=False)
    delta_refs = _evidence_refs(EVIDENCE_V2)
    delta_refs.pop("analysis_input_ref")
    delta = apply_state_patch_v4(
        state,
        _patch(
            state,
            source_node="evidence",
            lifecycle="delta_required",
            delta_requirement_ref=_ref("legacy-delta", "bounded-evidence-delta.v2"),
            next_action=_next("request_bounded_delta", "DELTA_REQUIRED"),
            **delta_refs,
        ),
    )
    revised = {
        field: _ref(ref.artifact_id, ref.artifact_schema_version, revision=2, seed="f")
        for field in ("execution_plan_ref", "execution_input_ref", "execution_control_context_ref")
        if (ref := getattr(delta, field)) is not None
    }
    resumed = apply_state_patch_v4(
        delta,
        _patch(
            delta,
            lifecycle="executing",
            control_state=AgentRunControlStateV2(
                execution_round=2,
                bounded_replans_used=1,
                applied_patch_refs=delta.control_state.applied_patch_refs,
            ),
            next_action=_next("execute_plan", "DELTA_EXECUTING"),
            **revised,
        ),
    )
    executed = apply_state_patch_v4(
        resumed,
        _patch(
            resumed,
            lifecycle="execution_ready",
            append_execution_batch_refs=(_batch("delta-child"),),
            next_action=_next("process_evidence", "DELTA_EXECUTED"),
        ),
    )
    processing = apply_state_patch_v4(
        executed,
        _patch(
            executed,
            source_node="evidence",
            lifecycle="evidence_processing",
            next_action=_next("process_evidence", "EVIDENCE_PROCESSING"),
        ),
    )
    ready_refs = _evidence_refs(EVIDENCE_V2)
    for field in ("evidence_bundle_ref", "citation_catalog_ref"):
        ref = ready_refs[field]
        ready_refs[field] = _ref(ref.artifact_id, ref.artifact_schema_version, revision=2, seed="d")
    ready = apply_state_patch_v4(processing, _evidence_patch(processing, **ready_refs))

    assert ready.execution_loop_evidence_input_ref is None
    assert ready.control_state.execution_round == 2
    assert ready.control_state.bounded_replans_used == 1
    assert ready.evidence_bundle_ref.revision == 2
    assert ready.citation_catalog_ref.revision == 2
    assert ready.execution_batch_refs == (state.execution_batch_refs[0], _batch("delta-child"))
    with pytest.raises(ValueError):
        apply_state_patch_v4(
            ready,
            _patch(
                ready,
                source_node="analysis",
                lifecycle="delta_required",
                delta_requirement_ref=ready.delta_requirement_ref,
                next_action=_next("request_bounded_delta", "DELTA_REQUIRED"),
            ),
        )
