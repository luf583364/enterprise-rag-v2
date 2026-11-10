"""Pure copy requirement and final proof verification, after selected-cell Analysis."""

import json

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.workbook import WorkbookTableV1
from app.domain.skill_runtime.workbook_copy import CopyRequirementV1, CopyWriteV1


def copy_requirement(invocation, candidate):
    plan = invocation.workbook_plan
    if (
        plan.output_mode != "baseline_copy"
        or plan.operation != "enrich"
        or plan.write_mode == "append"
    ):
        raise ValueError("COPY_PLAN_NOT_REQUESTED")
    baseline = next(i for i in plan.inputs if i.role == "baseline")
    source = next(s for s in invocation.sources if s.source_id == baseline.source_id)
    table = WorkbookTableV1.model_validate(json.loads(source.text)["table"])
    writes = []
    for change in candidate.inspection.changes:
        if (
            change.baseline.source_id != baseline.source_id
            or change.target_column not in table.columns
        ):
            raise ValueError("COPY_WRITE_OUTSIDE_BASELINE")
        if change.new_value.type not in {"none", "str", "bool", "int", "float"}:
            raise ValueError("COPY_SCALAR_TYPE_UNSUPPORTED")
        writes.append(
            CopyWriteV1(
                sheet=baseline.sheet,
                row=change.baseline.row_number,
                column=baseline.first_column + table.columns.index(change.target_column),
                before=change.old_value,
                after=change.new_value.model_copy(
                    update={"number_format": change.old_value.number_format}
                ),
                source_ref=change.source.source_id,
            )
        )
    if len({w.key for w in writes}) != len(writes):
        raise ValueError("COPY_MULTIPLE_WRITES_TO_CELL_UNSUPPORTED")
    return CopyRequirementV1(
        invocation_sha256=invocation.content_hash,
        plan_sha256=plan.content_hash,
        source_ref=baseline.source_id,
        original_sha256=source.content_sha256,
        selected_candidate_sha256=candidate.inspection.output_sha256,
        writes=tuple(writes),
    )


def verify_copy(invocation, candidate):
    expected = copy_requirement(invocation, candidate)
    check, binding = candidate.copy_check, candidate.copy_delivery_binding
    source = next(s for s in invocation.sources if s.source_id == expected.source_ref)
    if (
        check is None
        or binding is None
        or candidate.selected_artifact is None
        or candidate.selected_artifact.sha256 != expected.selected_candidate_sha256
        or check.original_sha256 != expected.original_sha256
        or check.plan_sha256 != expected.plan_sha256
        or check.writes != expected.writes
        or check.change_set_sha256 != expected.change_set_sha256
        or check.candidate_sha256 != candidate.artifacts[0].sha256
        or binding.original_sha256 != expected.original_sha256
        or binding.plan_sha256 != expected.plan_sha256
        or binding.source_ref != source.source_id
        or binding.source_version != source.source_version
        or binding.actor_id != source.actor_id
        or check.cache_changes
    ):
        raise ValueError("COPY_PROOF_BINDING_MISMATCH")
    # First release preserves caches but marks their results invalidated after writes.
    if check.formula_count and check.writes and check.cache_result_state != "invalidated":
        raise ValueError("COPY_CACHE_STATE_INVALID")
    return canonical_sha256(check)
