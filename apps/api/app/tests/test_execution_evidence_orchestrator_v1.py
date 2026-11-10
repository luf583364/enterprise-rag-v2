import asyncio
from datetime import timedelta

import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceOrchestrator,
)
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import (
    BudgetUsage,
    BusinessRecord,
    BusinessRecordsPayload,
    DependencySummary,
    ExecutionResultBatch,
    NodeRef,
    derive_batch_status,
    summarize_content,
    summarize_failures,
)
from app.domain.agent_run.plan_validator import PlanValidator
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.tests._evidence_ingress_fixtures import NOW, result
from app.tests._execution_control_fixtures import bound_plan, tool_context


class _SequencedRuntime:
    runtime_id = "test-sequenced-runtime.v1"

    def __init__(self, statuses: tuple[str, ...]) -> None:
        self._statuses = statuses
        self.calls: list[tuple[ExecutionPlan, ExecutionRunOptions]] = []

    async def execute(self, plan, context, options, *, cancellation=None):
        del cancellation
        status = self._statuses[len(self.calls)]
        self.calls.append((plan, options))
        payload = (
            BusinessRecordsPayload(
                columns=("order_id", "amount"),
                records=(
                    BusinessRecord(
                        record_id="order-1",
                        values={"order_id": "RD001", "amount": 100},
                    ),
                ),
            )
            if status == "ok"
            else None
        )
        base = result(
            payload=payload,
            tool_call_id=f"call-{options.execution_round}",
            node_id="lookup-orders",
            capability_id="business_lookup",
            source_kind="governed_database",
            source_id="sales_smoke",
            requirement_id="orders-required",
            evidence_kind="business_record",
            status=status,
            subject_refs=("company-1",),
        )
        binding = context.control.binding
        envelope = base.model_copy(
            update={
                "idempotency_key": f"{options.idempotency_key}:lookup-orders",
                "request_ref": binding.request_ref,
                "plan_ref": context.control.plan_ref,
                "scope_grant_ref": binding.scope_grant_ref,
                "runtime_ref": binding.runtime_ref,
                "node_ref": NodeRef(
                    node_id="lookup-orders",
                    attempt=1,
                    execution_round=options.execution_round,
                    superstep=options.superstep,
                ),
                "policy_proof": base.policy_proof.model_copy(
                    update={
                        "grant_id": binding.scope_grant_ref.grant_id,
                        "grant_version": binding.scope_grant_ref.grant_version,
                        "grant_hash": binding.scope_grant_ref.grant_hash,
                        "policy_snapshot_version": (binding.runtime_ref.policy_snapshot_version),
                    }
                ),
                "provenance": tuple(
                    item.model_copy(
                        update={
                            "release_id": binding.runtime_ref.release_id,
                            "data_profile_id": (binding.runtime_ref.runtime_data_profile_id),
                            "data_profile_version": (
                                binding.runtime_ref.runtime_data_profile_version
                            ),
                        }
                    )
                    for item in base.provenance
                ),
            }
        )
        values = (envelope,)
        return ExecutionResultBatch(
            batch_id=f"batch-{options.execution_round}",
            idempotency_key=options.idempotency_key,
            request_ref=binding.request_ref,
            plan_ref=context.control.plan_ref,
            scope_grant_ref=binding.scope_grant_ref,
            runtime_ref=binding.runtime_ref,
            execution_round=options.execution_round,
            execution_mode=("initial" if options.execution_round == 1 else "bounded_delta"),
            superstep=options.superstep,
            status=derive_batch_status(values),
            results=values,
            dependency_summary=DependencySummary(
                total_nodes=1,
                terminal_nodes=1,
                dependency_blocked_nodes=0,
                max_parallel_nodes=1,
            ),
            budget_usage=BudgetUsage(
                max_calls=plan.max_calls,
                used_calls=1,
                max_elapsed_ms=plan.max_elapsed_ms,
                elapsed_ms=5,
            ),
            failure_summary=summarize_failures(values),
            content_summary=summarize_content(values),
            started_at=NOW,
            completed_at=NOW + timedelta(milliseconds=5),
        )

    def release(self, agent_run_id: str) -> None:
        del agent_run_id


def _setup(statuses: tuple[str, ...], *, trace_recorder=None, sufficiency_judge=None):
    node = ExecutionNode(
        node_id="lookup-orders",
        tool_name="business_lookup",
        capability_id="business_lookup",
        requirement_ids=["orders-required"],
        source_ids=("sales_smoke",),
        entity_refs=("company-1",),
    )
    plan = bound_plan(
        [node],
        max_calls=2,
        max_elapsed_ms=1_000,
        entities=("company-1",),
        source_ids=("sales_smoke",),
        knowledge_base_ids=(),
        requirement_types={"orders-required": "business_record"},
    )
    context = tool_context(
        plan,
        entities=("company-1",),
        source_ids=("sales_smoke",),
    )
    runtime = _SequencedRuntime(statuses)
    orchestrator = ExecutionEvidenceOrchestrator(
        runtime=runtime,
        plan_validator=PlanValidator(
            approved_capabilities={"business_lookup"},
            approved_source_bindings={None},  # type: ignore[arg-type]
        ),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        admission_gate=EvidenceAdmissionGate(
            default_admission_policy(policy_snapshot_version="policy-v1")
        ),
        trace_recorder=trace_recorder,
        sufficiency_judge=sufficiency_judge,
    )
    requirement = EvidenceRequirementSpec(
        requirement_id="orders-required",
        evidence_kind="business_record",
        subject_refs=("company-1",),
        minimum_distinct_items=1,
    )
    return runtime, orchestrator, plan, context, (requirement,)


def test_one_bounded_delta_adds_evidence_and_becomes_sufficient() -> None:
    runtime, orchestrator, plan, context, requirements = _setup(("failed", "ok"))

    run = asyncio.run(
        orchestrator.run(
            plan,
            context,
            requirements,
            ExecutionRunOptions(idempotency_key="run-1", expected_plan_revision=plan.revision),
            assessed_at=NOW,
        )
    )

    assert len(runtime.calls) == 2
    assert len(run.execution_batches) == 2
    assert run.bundles[1].revision == run.bundles[0].revision + 1
    assert run.sufficiency_decisions[0].outcome == "delta_required"
    assert run.final_decision.outcome == "sufficient"
    assert run.final_decision.next_action.action == "continue_to_analysis"


def test_delta_without_gain_stops_and_never_starts_a_third_round() -> None:
    runtime, orchestrator, plan, context, requirements = _setup(("failed", "failed"))

    run = asyncio.run(
        orchestrator.run(
            plan,
            context,
            requirements,
            ExecutionRunOptions(idempotency_key="run-2", expected_plan_revision=plan.revision),
            assessed_at=NOW,
        )
    )

    assert len(runtime.calls) == 2
    assert run.final_decision.outcome == "stop_with_limitations"
    assert run.final_decision.reason_codes == ("DELTA_PRODUCED_NO_EVIDENCE_GAIN",)


def test_terminal_empty_fingerprint_is_not_reexecuted() -> None:
    runtime, orchestrator, plan, context, requirements = _setup(("empty",))

    run = asyncio.run(
        orchestrator.run(
            plan,
            context,
            requirements,
            ExecutionRunOptions(idempotency_key="run-3", expected_plan_revision=plan.revision),
            assessed_at=NOW,
        )
    )

    assert len(runtime.calls) == 1
    assert len(run.sufficiency_decisions) == 2
    assert run.sufficiency_decisions[0].outcome == "delta_required"
    assert run.final_decision.outcome == "stop_with_limitations"
    assert run.delta_plan_result is not None
    assert run.delta_plan_result.reason_codes == ("DELTA_CALL_FINGERPRINT_ALREADY_TERMINAL",)


def test_unavailable_sufficiency_check_is_a_failure_without_delta() -> None:
    class UnavailableJudge:
        def judge(self, *args, **kwargs):
            raise RuntimeError("sufficiency check unavailable")

    runtime, orchestrator, plan, context, requirements = _setup(
        ("empty",),
        sufficiency_judge=UnavailableJudge(),
    )
    with pytest.raises(RuntimeError, match="sufficiency check unavailable"):
        asyncio.run(
            orchestrator.run(
                plan,
                context,
                requirements,
                ExecutionRunOptions(
                    idempotency_key="unavailable", expected_plan_revision=plan.revision
                ),
                assessed_at=NOW,
            )
        )
    assert len(runtime.calls) == 1
