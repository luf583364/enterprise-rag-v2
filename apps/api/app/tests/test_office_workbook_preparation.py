from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace

import pytest

from app.application.orchestration.office_skill_primary import OfficeSkillPrimary
from app.application.query_routing.office_workbook_planning import (
    WorkbookProposalStore,
    confirm_workbook_proposal,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.skill_runtime.managed import ManagedSkillError
from app.domain.skill_runtime.workbook_preparation import (
    OfficeWorkbookGoalV1,
    OfficeWorkbookPreparationV1,
)
from app.infrastructure.office_workbook_structure import WorkbookStructureExecutor
from app.schemas.chat import ChatRequest, OfficeSkillSelectionV1
from app.tests.test_office_sales_logistics_goal import sales_logistics_case
from app.tests.test_office_skill_runtime import request
from app.tests._configuration_surface_fixtures import configuration_surface_path


def preparation_request(goal=None):
    plan, raw, sources = sales_logistics_case()
    base = request(sources=sources)
    goal = goal or OfficeWorkbookGoalV1.model_validate(
        {
            "operation": "enrich",
            "baseline_name": "销售表",
            "write_mode": "fill_empty",
            "output_mode": "new_values",
            "keys": [
                {"source_name": "物流表", "baseline_column": "订单号", "source_column": "订单号"}
            ],
            "columns": [
                {"source_name": "物流表", "source_column": name, "output_column": name}
                for name in ("承运商", "发货日期")
            ],
        }
    )
    invocation = OfficeWorkbookPreparationV1(
        pin=base.invocation.pin,
        publication_revision=1,
        sources=sources,
        selections=tuple(item.model_copy(update={"role": "source"}) for item in plan.inputs),
        goal=goal,
        instruction_sha256=sha256(b"instruction").hexdigest(),
        file_names={"sales": "销售表.xlsx", "logistics": "物流表.xlsx"},
        elapsed_ms=12,
        model_calls_used=1,
    )
    return base.model_copy(update={"invocation": invocation}), raw


async def prepare_result(req, raw, *, changed=False):
    by_id = dict(zip(("sales", "logistics"), raw, strict=True))
    executor = WorkbookStructureExecutor(
        lambda ref: (
            SimpleNamespace(created_at="changed" if changed else "2026-10-23T00:00:00Z"),
            by_id[ref],
        )
    )
    return await OfficeSkillPrimary(
        executor, require_access=lambda *_: None, enabled=lambda: True
    ).run(req, cancellation=ExecutionCancellation())


@pytest.mark.anyio
async def test_preparation_uses_actual_selected_structure_and_all_five_stages(tmp_path):
    req, raw = preparation_request()
    result = await prepare_result(req, raw)
    assert result.state.lifecycle == "delivery_ready", result.state.safe_errors
    proposal = result.delivery
    assert proposal is not None and proposal.content_hash == proposal.proposal_id
    assert proposal.plan.operation == "enrich" and proposal.plan.write_mode == "fill_empty"
    assert proposal.plan.inputs[0].role == "baseline"
    assert len(proposal.plan.columns) == 2 and proposal.model_calls_used == 1
    assert proposal.missing_slots == ()
    assert len(proposal.structures[0].columns) == 5
    store = WorkbookProposalStore(tmp_path)
    store.save(proposal)
    assert (
        store.load(
            proposal.proposal_id,
            workspace_id="workspace-1",
            actor_id="user-1",
            session_id="session-1",
        )
        == proposal
    )
    with pytest.raises(ManagedSkillError, match="skill_workbook_proposal_unavailable"):
        store.load(
            proposal.proposal_id,
            workspace_id="workspace-1",
            actor_id="other",
            session_id="session-1",
        )


@pytest.mark.anyio
async def test_ambiguous_merge_returns_clarification_without_default_concat():
    req, raw = preparation_request(OfficeWorkbookGoalV1())
    result = await prepare_result(req, raw)
    assert result.delivery is not None, (result.state.reason_codes, result.state.safe_errors)
    assert result.delivery.plan is None
    assert result.delivery.missing_slots == ("operation",)
    assert "上下" in result.delivery.clarifications[0]


@pytest.mark.anyio
async def test_duplicate_file_name_or_unavailable_column_is_not_guessed():
    req, raw = preparation_request()
    req = req.model_copy(
        update={
            "invocation": req.invocation.model_copy(
                update={"file_names": {"sales": "销售表.xlsx", "logistics": "销售表.xlsx"}}
            )
        }
    )
    result = await prepare_result(req, raw)
    assert result.delivery is not None, (result.state.reason_codes, result.state.safe_errors)
    assert result.delivery.plan is None and "baseline" in result.delivery.missing_slots
    req, raw = preparation_request()
    bad = req.invocation.goal.columns[0].model_copy(update={"source_column": "不存在的字段"})
    goal = req.invocation.goal.model_copy(update={"columns": (bad,)})
    req = req.model_copy(update={"invocation": req.invocation.model_copy(update={"goal": goal})})
    result = await prepare_result(req, raw)
    assert result.delivery.plan is None and "columns" in result.delivery.missing_slots


@pytest.mark.anyio
async def test_original_version_change_prevents_proposal():
    req, raw = preparation_request()
    result = await prepare_result(req, raw, changed=True)
    assert result.delivery is None


@pytest.mark.anyio
async def test_structure_cannot_change_frozen_selection(monkeypatch):
    original = WorkbookStructureExecutor.inspect

    async def changed(self, invocation, **kwargs):
        values = await original(self, invocation, **kwargs)
        first = values[0]
        return (
            first.model_copy(
                update={"selection": first.selection.model_copy(update={"last_row": 999})}
            ),
            *values[1:],
        )

    monkeypatch.setattr(WorkbookStructureExecutor, "inspect", changed)
    req, raw = preparation_request()
    result = await prepare_result(req, raw)
    assert result.delivery is None
    assert "OFFICE_STRUCTURE_BINDING_MISMATCH" in result.state.reason_codes


@pytest.mark.anyio
async def test_semantic_question_prevents_executable_plan():
    req, raw = preparation_request()
    goal = req.invocation.goal.model_copy(update={"clarifications": ("请确认覆盖规则",)})
    req = req.model_copy(update={"invocation": req.invocation.model_copy(update={"goal": goal})})
    result = await prepare_result(req, raw)
    assert result.delivery.plan is None and result.delivery.missing_slots == ("clarification",)


@pytest.mark.anyio
@pytest.mark.parametrize("fenced", [False, True])
async def test_concat_json_has_no_fake_source_mapping_and_reaches_bound_proposal(fenced):
    from app.domain.model_access.tool_turn import tool_arguments

    wire = '{"operation":"concat","baseline_name":null,"write_mode":null,"output_mode":"new_values","keys":[],"columns":[],"clarifications":[]}'
    if fenced:
        wire = "```json\n" + wire + "\n```"
    req, raw = preparation_request(
        OfficeWorkbookGoalV1.model_validate(tool_arguments(wire, allow_fence=True))
    )
    result = await prepare_result(req, raw)
    assert result.delivery is not None and result.delivery.missing_slots == ()
    assert result.delivery.plan.operation == "concat"
    assert result.delivery.plan.keys == () and result.delivery.plan.columns == ()


@pytest.mark.parametrize(
    "raw",
    [
        '{"operation":"concat","operation":"enrich"}',
        "[]",
        'prefix {"operation":"concat"}',
        "```json\n{}\n```\ntext",
        '{"x":NaN}',
        "{} {}",
    ],
)
def test_workbook_goal_format_tolerance_does_not_accept_ambiguous_or_extra_json(raw):
    from app.domain.model_access.tool_turn import tool_arguments

    with pytest.raises(ValueError):
        tool_arguments(raw, allow_fence=True)


def test_preparation_flags_are_default_off_and_configuration_mirrors_are_complete():
    from pathlib import Path
    import yaml
    from app.core.config import FeatureFlags

    root = Path(__file__).resolve().parents[4]
    flags = ("office_natural_language_plan_v1", "office_trial_acceptance_v1")
    for flag in flags:
        assert getattr(FeatureFlags(), flag) is False
        env_name = "FF_V2_" + flag.upper()
        for path, expected in (
            (root / ".env.example", "false"),
            (configuration_surface_path(root, ".env"), "true"),
        ):
            lines = path.read_text(encoding="utf-8-sig").splitlines()
            index = next(i for i, line in enumerate(lines) if line.startswith(env_name + "="))
            assert lines[index].split("=", 1)[1].strip() == expected
            assert lines[index - 1].startswith("#")
        for name, expected in (("local", True), ("example", False)):
            value = yaml.safe_load(
                configuration_surface_path(
                    root, f"apps/api/config/application.{name}.yaml"
                ).read_text(encoding="utf-8")
            )
            assert value["feature_flags"][flag] is expected


def test_preparation_http_default_off_and_untrusted_identity_are_rejected():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import managed_skills as api
    from app.core.config import Settings

    req, _ = preparation_request()
    values = {
        "skillPin": req.invocation.pin.model_dump(),
        "sessionId": "session-1",
        "message": "instruction",
        "selections": [item.model_dump(mode="json") for item in req.invocation.selections],
    }
    app = FastAPI()
    app.include_router(api.router)
    app.include_router(api.chat_router)
    app.dependency_overrides[api.get_container] = lambda: SimpleNamespace(office_skill_chat=None)
    app.dependency_overrides[api.get_settings] = lambda: Settings(
        flags={"office_natural_language_plan_v1": False}
    )
    app.dependency_overrides[api.get_authorization_context] = lambda: SimpleNamespace(
        actor_id="user-1"
    )
    app.dependency_overrides[api.optional_principal] = lambda: None
    app.dependency_overrides[api._write] = lambda: None
    with TestClient(app) as client:
        for prefix in ("/api/chat/managed-skills", "/api/admin/managed-skills"):
            assert client.post(prefix + "/prepare-workbook", json=values).status_code == 404
            assert (
                client.post(
                    prefix + "/prepare-workbook", json={**values, "actorId": "admin"}
                ).status_code
                == 422
            )


@pytest.mark.anyio
async def test_confirmation_rechecks_scope_instruction_revision_and_expiry(tmp_path):
    req, raw = preparation_request()
    proposal = (await prepare_result(req, raw)).delivery
    proposal = proposal.model_copy(
        update={"instruction_sha256": sha256("instruction".encode()).hexdigest()}
    )
    proposal = proposal.model_copy(update={"proposal_id": proposal.content_hash})
    settings = SimpleNamespace(
        office_artifact_root=tmp_path,
        canonical_organization_id="workspace-1",
        flags=SimpleNamespace(office_natural_language_plan_v1=True),
    )
    by_id = dict(zip(("sales", "logistics"), raw, strict=True))
    bridge = SimpleNamespace(
        settings=settings,
        runtime_data_profile_id="data-1",
        current_actor=lambda _: SimpleNamespace(actor_id="user-1"),
        container=SimpleNamespace(
            chat_attachment_store=SimpleNamespace(
                read_owned_original=lambda ref, **_: (
                    SimpleNamespace(created_at="2026-10-23T00:00:00Z"),
                    by_id[ref],
                )
            )
        ),
    )
    store = WorkbookProposalStore(tmp_path / "plan_proposals")
    store.save(proposal)
    chat = ChatRequest(
        message="instruction",
        session_id="session-1",
        attachment_refs=["sales", "logistics"],
        skill_selection=OfficeSkillSelectionV1(
            pin=proposal.skill_pin,
            output_format="xlsx",
            workbook_plan=proposal.plan,
            workbook_proposal_ref=proposal.proposal_id,
            workbook_proposal_revision=1,
        ),
    )
    envelope = SimpleNamespace(runtime_snapshot=SimpleNamespace(release_id="release-1"))
    assert confirm_workbook_proposal(bridge, chat, envelope) == proposal
    with pytest.raises(ManagedSkillError, match="skill_workbook_proposal_changed"):
        confirm_workbook_proposal(bridge, chat.model_copy(update={"message": "changed"}), envelope)
    expired = proposal.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)})
    expired = expired.model_copy(update={"proposal_id": expired.content_hash})
    store.save(expired)
    with pytest.raises(ManagedSkillError, match="skill_workbook_proposal_unavailable"):
        store.load(
            expired.proposal_id,
            workspace_id="workspace-1",
            actor_id="user-1",
            session_id="session-1",
        )
