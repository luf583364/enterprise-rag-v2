"""Exact Execution-loop artifacts, independent of a business producer."""

from app.application.orchestration.artifact_resolver import VersionedModelArtifactCodec
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1


def execution_loop_artifact_codecs() -> tuple[VersionedModelArtifactCodec, ...]:
    # Register at runtime; Evidence DTO imports must not initialize the planner stack.
    from app.domain.agent_run.execution_loop import (
        ExecutionLoopAnchorV1,
        ExecutionLoopReceiptV1,
        ExecutionStepProposalV1,
        ExecutionStepReceiptV1,
        SafeToolObservationV1,
    )
    from app.domain.agent_run.execution_result_v2 import ToolResultEnvelopeV2

    execution = frozenset({"execution"})
    return tuple(
        VersionedModelArtifactCodec(
            artifact_kind=schema,
            artifact_schema_version=schema,
            model_type=model,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=execution,
            consumer_stages=consumers,
        )
        for model, schema, consumers in (
            (ExecutionLoopAnchorV1, "execution-loop-anchor.v1", execution),
            (SafeToolObservationV1, "safe-tool-observation.v1", execution),
            (ToolResultEnvelopeV2, "tool-result.v2", execution),
            (ExecutionStepProposalV1, "execution-step-proposal.v1", execution),
            (ExecutionStepReceiptV1, "execution-step-receipt.v1", execution | {"evidence"}),
            (ExecutionLoopReceiptV1, "execution-loop-receipt.v1", execution | {"evidence"}),
        )
    )
