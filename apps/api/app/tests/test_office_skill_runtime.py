"""Office contract/main-chain tests; DSH live validation is a separate probe."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO

import anyio
import pytest
from docx import Document
from pydantic import ValidationError

from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.orchestration.office_skill_primary import (
    OfficePrimaryRequestV1,
    OfficeSkillError,
    OfficeSkillPrimary,
    compile_office_request,
)
from app.application.orchestration.office_skill_runtime import (
    OfficeExecutionBudget,
    admit_office_candidate,
    expected_office_policy_diffs,
    office_policy_diff_text,
    verify_office_evidence,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import ArtifactRef, RequestRef, RuntimeRef
from app.domain.query_routing.query_envelope import DeliveryPreference, RequestedResources
from app.domain.query_routing.route_plan import (
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef as RouteRequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.skill_runtime.office import (
    OFFICE_CAPABILITY_ID,
    OFFICE_GOAL_TYPE,
    OfficeArtifactCandidateV1,
    OfficeCandidateBlockV1,
    OfficeCandidatePayloadV1,
    OfficeCandidateSourceRefV1,
    OfficeSkillInvocationV1,
    OfficeSourceSupportV1,
    OfficeSourceV1,
)


def digest(value):
    return sha256(value.encode()).hexdigest()


def test_office_budget_is_bounded_without_expanding_default_scheduler_budget():
    from app.domain.agent_run.planning import AgentExecutionBudget

    assert OfficeExecutionBudget().max_elapsed_ms == 240_000
    for values in ({"max_elapsed_ms": 240_001}, {"max_calls": 2}):
        with pytest.raises(ValidationError):
            OfficeExecutionBudget(**values)
    with pytest.raises(ValidationError):
        AgentExecutionBudget(max_elapsed_ms=120_001)
    assert PlanExecutor([])._budget_type is AgentExecutionBudget


def source(text="本周不得增加 5 人。", *, source_id="message-1", kind="owned_text"):
    return OfficeSourceV1(
        source_id=source_id,
        source_kind=kind,
        source_version="v1",
        content_sha256=digest(text),
        text=text,
        text_sha256=digest(text),
        actor_id="user-1",
        session_id="session-1",
        locator=source_id,
        attachment_ref=source_id if kind == "owned_attachment" else None,
        verified_analysis_id=source_id if kind == "verified_analysis" else None,
    )


def request(*, sources=None, kind="meeting_minutes", milliseconds=120_000):
    inputs = sources or (source(),)
    invocation = OfficeSkillInvocationV1(
        pin=SkillPinV1(
            skill_id="office.meeting-minutes",
            revision=1,
            skill_version="1.0.0",
            content_hash="a" * 64,
        ),
        publication_revision=1,
        kind=kind,
        title="会议纪要",
        sources=inputs,
    )
    now = datetime.now(UTC)
    attachments = tuple(sorted(s.attachment_ref for s in inputs if s.attachment_ref))
    grant = AuthorizedScopeGrant(
        grant_id="grant-1",
        request_id="request-1",
        trace_id="request-1",
        actor_id="user-1",
        role="analyst",
        authorization_mode="enforce",
        workspace="conversation",
        capability_registry_version="cap-v1",
        data_profile_version="data-v1",
        source_binding_version="source-v1",
        requested_goal_types=(OFFICE_GOAL_TYPE,),
        authorized_goal_types=(OFFICE_GOAL_TYPE,),
        authorized_capability_ids=(OFFICE_CAPABILITY_ID,),
        authorized_source_ids=tuple(sorted(s.source_id for s in inputs)),
        attachment_refs=attachments,
        scope_outcome="full",
        issued_at=now - timedelta(seconds=1),
        expires_at=now + timedelta(minutes=5),
    )
    ref = RequestRef(
        request_id="request-1",
        trace_id="request-1",
        agent_run_id="run-1",
        actor_id="user-1",
        workspace="conversation",
        query_envelope_hash="e" * 64,
        context_packet_id="context-1",
        context_packet_revision=1,
    )
    route = RoutePlan(
        route_plan_id="route-1",
        revision=1,
        disposition="proceed",
        request_ref=RouteRequestRef(
            **ref.model_dump(exclude={"agent_run_id", "actor_id", "workspace"})
        ),
        query_resolution=QueryResolution(
            effective_query="整理会议纪要",
            dialogue_act="request",
            conversation_action="new_topic",
            relation_type="standalone",
        ),
        goals=(
            GoalSpec(
                goal_id="goal-1",
                ordinal=1,
                domain="conversation",
                goal_type=OFFICE_GOAL_TYPE,
                objective="整理纪要",
                standalone_query="整理会议纪要",
                confidence=1,
            ),
        ),
        scope=RouteScope(
            scope_intent=ScopeIntent(
                requested_resource_refs=RequestedResources(
                    selection_mode="scoped" if attachments else "auto",
                    attachment_refs=attachments,
                ),
                derivation="explicit_user_selection",
            ),
            authorized_scope_grant_ref=grant.to_ref(),
            scope_outcome="full",
        ),
        delivery_intent=DeliveryPreference(mode="answer", stream=True),
        policy_summary=PolicySummary(
            semantic_confidence=1,
            goal_registry_version="goal-v1",
            slot_schema_version="slot-v1",
            policy_snapshot_version="policy-v1",
        ),
    )
    return OfficePrimaryRequestV1(
        invocation=invocation,
        request_ref=ref,
        runtime_ref=RuntimeRef(
            release_id="release-1",
            runtime_data_profile_id="data-1",
            runtime_data_profile_version="data-v1",
            capability_registry_version="cap-v1",
            source_binding_version="source-v1",
            policy_snapshot_version="policy-v1",
        ),
        query_envelope_ref=ArtifactRef(artifact_id="request-1", revision=1, artifact_hash="e" * 64),
        route_plan=route,
        grant=grant,
        session_id="session-1",
        workspace_id="workspace-1",
        max_elapsed_ms=milliseconds,
    )


def candidate(invocation, *, extra_text=None):
    blocks = [OfficeCandidateBlockV1(block_id="heading", kind="heading", text=invocation.title)]
    for number, item in enumerate(invocation.sources):
        for line_number, text in enumerate(item.text.splitlines(), 1):
            blocks.append(
                OfficeCandidateBlockV1(
                    block_id=f"fact-{number}-{line_number}",
                    kind="fact",
                    text=text,
                    supports=(
                        OfficeSourceSupportV1(
                            source_id=item.source_id,
                            source_text_sha256=item.text_sha256,
                            quote=text,
                            locator=f"{item.locator}#line={line_number}",
                        ),
                    ),
                )
            )
    if invocation.kind == "policy_comparison":
        blocks = [blocks[0]] + [
            OfficeCandidateBlockV1(
                block_id=f"diff-{number}",
                kind="policy_diff",
                text=office_policy_diff_text(change),
                policy_diff=change,
            )
            for number, change in enumerate(expected_office_policy_diffs(invocation))
        ]
    doc = Document()
    for block in blocks:
        doc.add_paragraph(block.text)
    if extra_text:
        doc.add_paragraph(extra_text)
    buffer = BytesIO()
    doc.save(buffer)
    raw = buffer.getvalue()
    # This inspection reads actual DOCX bytes, independently from the sidecar.
    extracted = "\n".join(paragraph.text for paragraph in Document(BytesIO(raw)).paragraphs)
    return OfficeCandidatePayloadV1(
        invocation_hash=invocation.content_hash,
        pin=invocation.pin,
        publication_revision=invocation.publication_revision,
        source_refs=tuple(
            OfficeCandidateSourceRefV1(
                **item.model_dump(
                    include={
                        "source_id",
                        "source_kind",
                        "source_version",
                        "content_sha256",
                        "text_sha256",
                    }
                )
            )
            for item in invocation.sources
        ),
        artifacts=(
            OfficeArtifactCandidateV1(
                artifact_id="artifact-1",
                format="docx",
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                byte_size=len(raw),
                sha256=sha256(raw).hexdigest(),
                extracted_text=extracted,
                extracted_text_sha256=digest(extracted),
            ),
        ),
        blocks=tuple(blocks),
    )


class Executor:
    def __init__(self, *, extra_text=None, cancel=False, slow=False):
        self.calls, self.extra_text, self.cancel, self.slow = [], extra_text, cancel, slow

    async def execute(self, invocation, *, binding, cancellation):
        self.calls.append(binding)
        if self.slow:
            await anyio.sleep(1)
        if self.cancel:
            cancellation.cancel("OWNER_CANCELLED")
        return candidate(invocation, extra_text=self.extra_text)


@pytest.mark.anyio
async def test_real_macro_and_executor_chain_produce_only_verified_artifact(monkeypatch):
    stages, batches = [], []
    step, execute = CurrentFiveLayerRuntime._step, PlanExecutor.execute

    async def observed_step(self, state, node_id, mode):
        stages.append(node_id)
        return await step(self, state, node_id, mode)

    async def observed_execute(self, *args, **kwargs):
        batch = await execute(self, *args, **kwargs)
        batches.append(batch)
        return batch

    monkeypatch.setattr(CurrentFiveLayerRuntime, "_step", observed_step)
    monkeypatch.setattr(PlanExecutor, "execute", observed_execute)
    executor, access = Executor(), []
    primary = OfficeSkillPrimary(
        executor, require_access=lambda *args: access.append(args), enabled=lambda: True
    )
    result = await primary.run(
        request(
            sources=(
                source(),
                source("预算为 100 元。", source_id="attachment-1", kind="owned_attachment"),
            )
        )
    )
    assert result.state.lifecycle == "delivery_ready", result.state.safe_errors
    assert result.delivery and result.delivery.artifacts[0].artifact_id == "artifact-1"
    assert stages == [
        name for name in ("execution", "evidence", "analysis", "delivery") for _ in range(2)
    ]
    assert len(batches) == len(executor.calls) == 1
    assert {item.source_id for item in batches[0].results[0].provenance} == {
        "message-1",
        "attachment-1",
    }
    assert batches[0].results[0].payload.payload_kind == "office_candidate.v1"
    assert len(access) >= 7
    assert '"extracted_text":' not in result.delivery.model_dump_json()


@pytest.mark.anyio
async def test_document_hidden_addition_is_not_approved():
    result = await OfficeSkillPrimary(
        Executor(extra_text="预算改为 900 元。"),
        require_access=lambda *args: None,
        enabled=lambda: True,
    ).run(request())
    assert result.delivery is None
    assert result.state.lifecycle == "refused"
    assert result.state.safe_errors[-1].code == "OFFICE_DOCUMENT_CONTENT_UNCOVERED"


@pytest.mark.parametrize("replacement", ["本周增加 5 人。", "本周不得增加 50 人。"])
def test_omitted_negation_and_changed_numbers_are_refused(replacement):
    invocation = request().invocation
    produced = candidate(invocation)
    fact = produced.blocks[1].model_copy(update={"text": replacement})
    produced = produced.model_copy(update={"blocks": (produced.blocks[0], fact)})
    with pytest.raises(OfficeSkillError, match="OFFICE_FACT_NOT_VERIFIABLE"):
        verify_office_evidence(invocation, admit_office_candidate(invocation, produced))


def test_substring_quote_cannot_hide_negation():
    invocation = request().invocation
    produced = candidate(invocation)
    fact = produced.blocks[1]
    support = fact.supports[0].model_copy(update={"quote": "增加 5 人。"})
    produced = produced.model_copy(
        update={"blocks": (produced.blocks[0], fact.model_copy(update={"supports": (support,)}))}
    )
    with pytest.raises(OfficeSkillError, match="OFFICE_SOURCE_QUOTE_MISMATCH"):
        admit_office_candidate(invocation, produced)


@pytest.mark.anyio
@pytest.mark.parametrize("before", [True, False])
async def test_cancellation_never_releases_artifact(before):
    executor, cancellation = Executor(cancel=not before), ExecutionCancellation()
    if before:
        cancellation.cancel("OWNER_CANCELLED")
    result = await OfficeSkillPrimary(
        executor, require_access=lambda *args: None, enabled=lambda: True
    ).run(request(), cancellation=cancellation)
    assert result.delivery is None and result.state.lifecycle == "cancelled"
    assert len(executor.calls) == (0 if before else 1)


@pytest.mark.anyio
async def test_timeout_remains_a_failure():
    result = await OfficeSkillPrimary(
        Executor(slow=True), require_access=lambda *args: None, enabled=lambda: True
    ).run(request(milliseconds=100))
    assert result.delivery is None and result.state.lifecycle == "failed"
    assert "TIMEOUT" in result.state.safe_errors[-1].code


@pytest.mark.anyio
async def test_disabled_does_not_call_executor():
    executor = Executor()
    with pytest.raises(OfficeSkillError, match="OFFICE_SKILL_DISABLED"):
        await OfficeSkillPrimary(
            executor, require_access=lambda *args: None, enabled=lambda: False
        ).run(request())
    assert not executor.calls


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("session_id", "other-session", "OFFICE_SOURCE_OWNER_MISMATCH"),
        ("actor_id", "other-user", "OFFICE_SOURCE_OWNER_MISMATCH"),
    ],
)
def test_source_ownership_is_not_taken_from_client(field, value, code):
    original = request()
    wrong = original.invocation.sources[0].model_copy(update={field: value})
    changed = original.model_copy(
        update={"invocation": original.invocation.model_copy(update={"sources": (wrong,)})}
    )
    with pytest.raises(OfficeSkillError, match=code):
        compile_office_request(changed, now=datetime.now(UTC))


def test_verified_report_requires_server_materialized_analysis():
    with pytest.raises(ValidationError, match="OFFICE_VERIFIED_ANALYSIS_REQUIRED"):
        request(kind="verified_report")
    valid = request(
        kind="verified_report", sources=(source("已验证收入为 100 元。", kind="verified_analysis"),)
    )
    assert compile_office_request(valid, now=datetime.now(UTC)).invocation.kind == "verified_report"


def test_wrong_pin_or_source_hash_cannot_enter_evidence():
    invocation = request().invocation
    produced = candidate(invocation)
    wrong = produced.model_copy(update={"publication_revision": 2})
    with pytest.raises(OfficeSkillError, match="OFFICE_CANDIDATE_BINDING_MISMATCH"):
        admit_office_candidate(invocation, wrong)


@pytest.mark.anyio
async def test_revocation_before_delivery_refuses_result():
    calls = []

    def current_access(*args):
        calls.append(args)
        if len(calls) >= 7:
            raise OfficeSkillError("OFFICE_PUBLICATION_REVOKED")

    result = await OfficeSkillPrimary(
        Executor(), require_access=current_access, enabled=lambda: True
    ).run(request())
    assert result.delivery is None and result.state.lifecycle == "refused"
    assert result.state.safe_errors[-1].code == "OFFICE_PUBLICATION_REVOKED"


@pytest.mark.anyio
async def test_policy_diff_verifies_added_deleted_modified_from_both_sources():
    original = source(
        "第一条：审批需主管同意。\n第二条：保留。\n第三条：旧规则。\n第四条：固定。",
        source_id="old",
    )
    revised = source(
        "第一条：审批需经理同意。\n第二条：保留。\n第四条：固定。\n第五条：新增规则。",
        source_id="new",
    )
    task = request(kind="policy_comparison", sources=(original, revised))
    changes = expected_office_policy_diffs(task.invocation)
    assert [change.change_kind for change in changes] == ["modified", "deleted", "added"]
    result = await OfficeSkillPrimary(
        Executor(), require_access=lambda *args: None, enabled=lambda: True
    ).run(task)
    assert result.delivery is not None and result.state.lifecycle == "delivery_ready"


def test_current_material_report_does_not_bypass_historical_analysis_contract():
    assert request(kind="source_report").invocation.kind == "source_report"
    with pytest.raises(ValidationError, match="OFFICE_CURRENT_MATERIAL_REQUIRED"):
        request(kind="source_report", sources=(source(kind="verified_analysis"),))
    with pytest.raises(ValidationError, match="OFFICE_VERIFIED_ANALYSIS_REQUIRED"):
        request(kind="verified_report")


def test_policy_diff_does_not_compare_attachment_with_current_instruction():
    invocation = request(
        kind="policy_comparison",
        sources=(
            source("第一条：原制度。", source_id="old", kind="owned_attachment"),
            source("请比较两份制度。"),
        ),
    ).invocation
    with pytest.raises(OfficeSkillError, match="OFFICE_COMPARISON_SOURCE_SELECTION_REQUIRED"):
        expected_office_policy_diffs(invocation)


def test_policy_diff_preserves_two_attachment_order_with_current_instruction():
    invocation = request(
        kind="policy_comparison",
        sources=(
            source("第一条：原制度。", source_id="old", kind="owned_attachment"),
            source("第一条：新制度。", source_id="new", kind="owned_attachment"),
            source("请比较两份制度。"),
        ),
    ).invocation
    changes = expected_office_policy_diffs(invocation)
    assert len(changes) == 1 and changes[0].change_kind == "modified"
    assert changes[0].before[0].source_id == "old"
    assert changes[0].after[0].source_id == "new"


def test_policy_diff_may_not_omit_a_change():
    invocation = request(
        kind="policy_comparison",
        sources=(
            source("第一条：旧。\n第二条：保留。", source_id="old"),
            source("第一条：新。\n第二条：保留。\n第三条：新增。", source_id="new"),
        ),
    ).invocation
    produced = candidate(invocation)
    shortened = produced.model_copy(update={"blocks": produced.blocks[:-1]})
    with pytest.raises(OfficeSkillError, match="OFFICE_POLICY_DIFF_INCOMPLETE_OR_INCORRECT"):
        verify_office_evidence(invocation, admit_office_candidate(invocation, shortened))


def test_policy_no_change_is_verified_against_both_entire_sources():
    invocation = request(
        kind="policy_comparison",
        sources=(
            source("第一条：保持。", source_id="old"),
            source("第一条：保持。", source_id="new"),
        ),
    ).invocation
    produced = candidate(invocation)
    assert produced.blocks[-1].policy_diff.change_kind == "unchanged"
    assert verify_office_evidence(invocation, admit_office_candidate(invocation, produced))
