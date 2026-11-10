"""Attachment reload must not activate pending Office preparation capabilities."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import managed_skills as routes
from app.api import office_trial_runtime
from app.application.query_routing import office_workbook_planning as planning
from app.core.config import FeatureFlags
from app.domain.skill_runtime.managed import ManagedSkillError
from app.schemas.chat import ChatRequest
from app.schemas.managed_skills import PrepareWorkbookRequest
from app.tests.test_managed_skill_catalog import actor


PENDING_FLAGS = (
    "managed_instruction_skills_v1",
    "office_trial_acceptance_v1",
    "office_natural_language_plan_v1",
)
PIN = dict(
    skill_id="office.table-processing", revision=1, skill_version="1.0.0", content_hash="a" * 64
)


@pytest.fixture
def disabled(monkeypatch):
    for name in PENDING_FLAGS:
        monkeypatch.setenv(f"FF_V2_{name.upper()}", "false")
    settings = SimpleNamespace(flags=FeatureFlags(_env_file=None))
    blocked = {
        name: Mock(side_effect=AssertionError(f"unexpected {name}"))
        for name in (
            "model",
            "original",
            "task",
            "structure",
            "store",
            "context",
            "actor",
        )
    }
    bridge = SimpleNamespace(
        enabled=lambda: True,
        settings=settings,
        current_actor=blocked["actor"],
        materialize=blocked["original"],
    )
    monkeypatch.setattr(planning, "WorkbookProposalStore", blocked["store"])
    monkeypatch.setattr(planning, "WorkbookStructureExecutor", blocked["structure"])
    monkeypatch.setattr(planning, "OfficeSkillPrimary", blocked["task"])
    monkeypatch.setattr(office_trial_runtime, "prepare_office_trial_context", blocked["context"])
    return settings, bridge, blocked


def assert_no_work(blocked):
    for spy in blocked.values():
        spy.assert_not_called()


def test_pending_flags_default_off_without_dotenv_or_process_values(monkeypatch):
    for name in PENDING_FLAGS:
        monkeypatch.delenv(f"FF_V2_{name.upper()}", raising=False)
    flags = FeatureFlags(_env_file=None)
    assert all(getattr(flags, name) is False for name in PENDING_FLAGS)


@pytest.mark.parametrize("proposal", [False, True])
def test_legacy_request_stays_compatible_and_new_confirmation_fails_closed(disabled, proposal):
    _, bridge, blocked = disabled
    selection = dict(pin=PIN, output_format="xlsx")
    if proposal:
        selection.update(workbook_proposal_ref="b" * 64, workbook_proposal_revision=1)
    request = ChatRequest.model_validate(
        dict(
            message="Use the confirmed table plan",
            session_id="owned-session",
            skill_selection=selection,
        )
    )
    if proposal:
        with pytest.raises(ManagedSkillError, match="skill_workbook_preparation_disabled"):
            planning.confirm_workbook_proposal(bridge, request, object())
    else:
        assert planning.confirm_workbook_proposal(bridge, request, object()) is None
    assert_no_work(blocked)


@pytest.mark.anyio
async def test_disabled_preparation_service_stops_before_model_source_or_task(disabled):
    _, bridge, blocked = disabled
    context = SimpleNamespace(model_runtime=SimpleNamespace(resolve=blocked["model"]))
    with pytest.raises(ManagedSkillError, match="skill_workbook_preparation_disabled"):
        await planning.prepare_workbook(bridge, object(), context, mode="trial")
    assert_no_work(blocked)


@pytest.mark.parametrize("prefix", ["/api/admin/managed-skills", "/api/chat/managed-skills"])
def test_disabled_prepare_http_rejects_before_context_model_original_and_task(disabled, prefix):
    settings, bridge, blocked = disabled
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(routes.chat_router)
    principal = actor()
    app.dependency_overrides[routes.get_authorization_context] = lambda: principal
    app.dependency_overrides[routes.optional_principal] = lambda: None
    app.dependency_overrides[routes._write] = lambda: principal
    app.dependency_overrides[routes.get_settings] = lambda: settings
    app.dependency_overrides[routes.get_container] = lambda: SimpleNamespace(
        office_skill_chat=bridge
    )
    request = PrepareWorkbookRequest.model_validate(
        dict(
            skill_pin=PIN,
            session_id="owned-session",
            message="Join the selected tables",
            selections=[
                dict(
                    source_id=ref,
                    role="source",
                    sheet="Sheet1",
                    header_row=1,
                    first_row=2,
                    last_row=3,
                    first_column=1,
                    last_column=2,
                )
                for ref in ("source-a", "source-b")
            ],
        )
    )
    with TestClient(app) as client:
        response = client.post(f"{prefix}/prepare-workbook", json=request.model_dump(mode="json"))
    assert response.status_code == 404
    assert response.json() == {"detail": {"code": "skill_workbook_preparation_disabled"}}
    assert_no_work(blocked)
