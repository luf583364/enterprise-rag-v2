"""Full originals enter only the existing networkless deterministic Office worker."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256

from app.domain.skill_runtime.workbook_copy import CopyCheckV1, CopyDeliveryBindingV1


async def apply_verified_copy(
    executor, invocation, requirement, selected, *, binding, cancellation
):
    if executor.copy_source_reader is None:
        raise ValueError("COPY_FULL_FILE_AUTHORIZATION_REQUIRED")
    executor.require_access()
    raw = executor.copy_source_reader(requirement.source_ref)
    if sha256(raw).hexdigest() != requirement.original_sha256:
        raise ValueError("COPY_ORIGINAL_VERSION_CHANGED")
    from openpyxl.utils.cell import get_column_letter

    wire = {
        "original_sha256": requirement.original_sha256,
        "changes": [
            {
                "sheet": w.sheet,
                "coordinate": f"{get_column_letter(w.column)}{w.row}",
                "before": w.before.python_value(),
                "after": w.after.python_value(),
            }
            for w in requirement.writes
        ],
        "cache_clears": [],
    }
    operations = executor.runtime.operations(executor.version)
    result, raw_check = await operations.apply_copy(
        raw, wire, cancellation=cancellation, run_id=binding.run_id + "-copy"
    )
    if (
        result.source_sha256 != requirement.original_sha256
        or len(result.files) != 1
        or result.files[0].format != "xlsx"
        or result.files[0].media_type
        != "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        or sha256(result.files[0].data).hexdigest() != result.files[0].sha256
        or raw_check.get("candidate_sha256") != result.files[0].sha256
        or raw_check.get("changed_cells") != len(requirement.writes)
        or raw_check.get("cache_changes") != []
        or raw_check.get("recalculated") is not False
    ):
        raise ValueError("COPY_OPERATION_RESULT_MISMATCH")
    executor.require_access()
    if (
        sha256(executor.copy_source_reader(requirement.source_ref)).hexdigest()
        != requirement.original_sha256
    ):
        raise ValueError("COPY_ORIGINAL_VERSION_CHANGED")
    if cancellation.is_cancelled:
        raise ValueError("COPY_CANCELLED")
    artifact = executor.artifacts.stage(
        result.files[0].data,
        "xlsx",
        workspace_id=binding.workspace_id,
        actor_id=binding.actor_id,
        run_id=binding.run_id,
    )
    check = CopyCheckV1(
        original_sha256=requirement.original_sha256,
        candidate_sha256=artifact.sha256,
        plan_sha256=requirement.plan_sha256,
        change_set_sha256=requirement.change_set_sha256,
        status=raw_check["status"],
        writes=requirement.writes,
        cache_changes=(),
        regions=raw_check["regions"],
        package_parts=raw_check["package_parts"],
        formula_count=raw_check["formula_count"],
        cache_result_state=raw_check["cache_state"],
    )
    now = datetime.now(UTC)
    source = next(s for s in invocation.sources if s.source_id == requirement.source_ref)
    authority = CopyDeliveryBindingV1(
        actor_id=binding.actor_id,
        workspace_id=binding.workspace_id,
        source_ref=source.source_id,
        source_version=source.source_version,
        original_sha256=source.content_sha256,
        plan_sha256=requirement.plan_sha256,
        scope_grant_hash=binding.scope_grant_hash,
        checked_at=now,
        expires_at=now + timedelta(minutes=1),
    )
    return selected.model_copy(
        update={
            "artifacts": (artifact, selected.artifacts[0]),
            "selected_artifact": selected.artifacts[0],
            "copy_check": check,
            "copy_delivery_binding": authority,
        }
    )
