"""Text-only method use through chat; no live model or business data."""

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.application.conversation.chat_service import _generate_reply, run_chat_stream
from app.application.conversation.instruction_skill_chat import InstructionSkillChat
from app.application.skills.instruction_skill_loader import load_instruction_skill
from app.core.config import FeatureFlags
from app.domain.skill_runtime.managed import ManagedSkillError
from app.schemas.chat import ChatRequest, InstructionSkillSelectionV1
from app.tests.test_instruction_skill_runtime import package_catalog
from app.tests.test_managed_skill_catalog import setup as setup, grant


def runtime(*, flags="", method="intranet"):
    catalog, pin, _ = package_catalog("Apply METHOD_SENTINEL to the current text.", flags=flags)
    catalog.available = lambda actor: (
        (SimpleNamespace(adapter_kind="instruction", skill_pin=pin), ()),
    )
    sources = SimpleNamespace(context=SimpleNamespace(answer_method=method))
    service = InstructionSkillChat(catalog, "actor", sources, enabled=lambda: True)
    prompts = []

    def generate(prompt, evidence):
        prompts.append(prompt)
        if '"candidates"' in prompt:
            assert "METHOD_SENTINEL" not in prompt
            assert (
                sources.instruction_sources()[0].source
                == load_instruction_skill(catalog, "actor", pin).source
            )
            return '{"skill_id":"method.writing"}'
        return "Method output"

    return service, pin, SimpleNamespace(generate=generate), prompts


def test_auto_selects_summary_then_loads_current_method_without_old_context():
    service, pin, generator, prompts = runtime()
    request = ChatRequest(
        message="Polish my wording", history=[{"role": "user", "content": "OLD_SECRET"}]
    )

    async def exercise():
        loaded = await service.prepare(request, generator)
        assert loaded.pin == pin
        return "".join(
            [
                chunk
                async for chunk in _generate_reply(
                    SimpleNamespace(standalone_query="OLD_SECRET"),
                    raw_query=request.message,
                    generator=generator,
                    history=request.history,
                    instruction_context=loaded,
                    instruction_runtime=service,
                )
            ]
        )

    assert asyncio.run(exercise()) == "Method output"
    assert len(prompts) == 2
    assert "METHOD_SENTINEL" in prompts[1] and "OLD_SECRET" not in prompts[1]


def test_explicit_selection_skips_selector_and_rechecks_revocation():
    service, pin, generator, prompts = runtime()
    loaded = asyncio.run(
        service.prepare(
            ChatRequest(
                message="Polish", instruction_skill_selection=InstructionSkillSelectionV1(pin=pin)
            ),
            generator,
        )
    )
    assert loaded.pin == pin and prompts == []
    service.enabled = lambda: False
    with pytest.raises(ManagedSkillError, match="disabled"):
        service.current_sources()


@pytest.mark.parametrize(
    "flags,explicit,code",
    [
        ("user-invocable: false\n", True, "not_user_invocable"),
        ("disable-model-invocation: true\n", False, None),
    ],
)
def test_package_invocation_controls(flags, explicit, code):
    service, pin, generator, prompts = runtime(flags=flags)
    request = ChatRequest(
        message="Polish",
        instruction_skill_selection=InstructionSkillSelectionV1(pin=pin) if explicit else None,
    )
    if code:
        with pytest.raises(ManagedSkillError, match=code):
            asyncio.run(service.prepare(request, generator))
    else:
        assert asyncio.run(service.prepare(request, generator)) is None
    assert prompts == []


def test_intranet_package_cannot_leak_summary_or_body_to_cloud():
    service, pin, generator, prompts = runtime(method="cloud")
    assert asyncio.run(service.prepare(ChatRequest(message="Polish"), generator)) is None
    with pytest.raises(ManagedSkillError, match="intranet_required"):
        asyncio.run(
            service.prepare(
                ChatRequest(
                    message="Polish",
                    instruction_skill_selection=InstructionSkillSelectionV1(pin=pin),
                ),
                generator,
            )
        )
    assert prompts == []


@pytest.mark.parametrize(
    "choice", ['{"skill_id":"unauthorized"}', '{"skill_id":null,"extra":true}', "not json"]
)
def test_selector_cannot_invent_packages(choice):
    service, _, _, _ = runtime()
    with pytest.raises(ManagedSkillError, match="selection_invalid"):
        asyncio.run(
            service.prepare(
                ChatRequest(message="Polish"), SimpleNamespace(generate=lambda *_: choice)
            )
        )


@pytest.mark.parametrize(
    "extra",
    [
        {"attachment_refs": ["secret"]},
        {"kb_id": "secret"},
        {"delivery_preference": "report"},
        {"workspace_mode": "business"},
        {"answer_method": "web_search"},
    ],
)
def test_instruction_request_cannot_smuggle_other_sources(extra):
    _, pin, _, _ = runtime()
    with pytest.raises(ValidationError):
        ChatRequest(
            message="Polish",
            instruction_skill_selection=InstructionSkillSelectionV1(pin=pin),
            **extra,
        )


def test_explicit_instruction_without_governed_route_fails_before_generation():
    service, pin, generator, prompts = runtime()

    async def exercise():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="Polish",
                    instruction_skill_selection=InstructionSkillSelectionV1(pin=pin),
                ),
                instruction_skill_runtime=service,
                generator=generator,
            )
        ]

    events = asyncio.run(exercise())
    assert any(getattr(event, "code", "") == "skill_instruction_unavailable" for event in events)
    assert prompts == []


def test_http_handler_rejects_instruction_when_flag_is_off():
    from fastapi import HTTPException
    from app.api.chat import chat
    from app.core.config import Settings

    _, pin, _, _ = runtime()
    with pytest.raises(HTTPException) as failure:
        asyncio.run(
            chat(
                ChatRequest(
                    message="Polish",
                    instruction_skill_selection=InstructionSkillSelectionV1(pin=pin),
                ),
                settings=Settings(_env_file=None),
                container=SimpleNamespace(),
                principal=None,
            )
        )
    assert failure.value.status_code == 503
    assert failure.value.detail == {"code": "skill_instruction_disabled"}


def test_new_flag_default_off_and_safe_example_mirrors(monkeypatch):
    from pathlib import Path
    import yaml

    monkeypatch.delenv("FF_V2_MANAGED_INSTRUCTION_SKILLS_V1", raising=False)
    assert FeatureFlags(_env_file=None).managed_instruction_skills_v1 is False
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_MANAGED_INSTRUCTION_SKILLS_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    mirror = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert mirror["feature_flags"]["managed_instruction_skills_v1"] is False
    monkeypatch.setenv("FF_V2_MANAGED_INSTRUCTION_SKILLS_V1", "true")
    assert FeatureFlags(_env_file=None).managed_instruction_skills_v1 is True


@pytest.mark.parametrize("ordinary", [True, False])
def test_explicit_instruction_respects_original_governed_route(monkeypatch, ordinary):
    from app.application.query_routing.route_plan_service import RoutePlanService
    from app.application.conversation.legacy_execution_intent_adapter import (
        LegacyExecutionIntentAdapter,
    )
    from app.tests.test_route_plan_cutover import (
        _enable_shared_context,
        _FixedRoutePlanService,
        _ForbiddenTool,
    )
    from app.tests.test_route_plan_fixtures import (
        NOW,
        _proceed,
        _FakeGoalRouting,
        _validator,
        _env,
        _packet,
    )

    _enable_shared_context(monkeypatch)
    service, pin, generator, prompts = runtime()
    routed = _proceed()
    if ordinary:
        routed = routed.model_copy(
            update={
                "goals": (
                    routed.goals[0].model_copy(
                        update={
                            "domain": "conversation",
                            "goal_type": "conversation.social_reply",
                            "evidence_requirements": (),
                        }
                    ),
                ),
                "grant": routed.grant.model_copy(
                    update={
                        "requested_goal_types": ("conversation.social_reply",),
                        "authorized_goal_types": ("conversation.social_reply",),
                        "authorized_capability_ids": (),
                        "authorized_source_ids": (),
                        "workspace": "conversation",
                    }
                ),
            }
        )
    planned = RoutePlanService(
        goal_routing=_FakeGoalRouting(routed),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("Polish", "request-1"), envelope=_env("request-1"))

    async def exercise():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="Polish the supplied sentence",
                    instruction_skill_selection=InstructionSkillSelectionV1(pin=pin),
                ),
                query_envelope=_env("request-1"),
                route_plan_service=_FixedRoutePlanService(planned),
                legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                    _validator(), clock=lambda: NOW
                ),
                instruction_skill_runtime=service,
                generator=generator,
                answer_service=_ForbiddenTool(),
                db_service=_ForbiddenTool(),
            )
        ]

    events = asyncio.run(exercise())
    text = "".join(getattr(event, "content", "") for event in events)
    if ordinary:
        assert text == "Method output", [event.model_dump() for event in events]
        assert len(prompts) == 1 and "METHOD_SENTINEL" in prompts[0]
    else:
        assert not prompts and "Method output" not in text
        assert any("INSTRUCTION_SKILL_ROUTE_UNSUPPORTED" in str(event) for event in events)


def test_two_external_methods_share_loader_and_disabled_explicit_pin_is_rejected(setup):
    from app.application.skills.managed_skill_import import inspect_skill_files

    catalog, store, actors, *_ = setup
    catalog._instruction_enabled = lambda: True
    sources = SimpleNamespace(context=SimpleNamespace(answer_method="intranet"))
    service = InstructionSkillChat(catalog, actors["employee"], sources, enabled=lambda: True)
    generator = SimpleNamespace(generate=lambda *_: "not called during explicit loading")
    loaded_methods = []
    for name, method in (
        ("short-note", "Use concise paragraphs."),
        ("clear-words", "Explain terms in everyday language."),
    ):
        package = inspect_skill_files(
            {
                "SKILL.md": f"---\nname: {name}\ndescription: Format supplied text\n---\n{method}".encode()
            }
        )
        version = catalog.import_package(actors["admin"], package, origin="zip")
        state = catalog.check(actors["admin"], version.skill_pin, expected_revision=1)
        skill = catalog.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
            model_use_scope="intranet_only",
        )
        grant(catalog, actors, skill)
        request = ChatRequest(
            message="Rewrite this sentence",
            instruction_skill_selection=InstructionSkillSelectionV1(pin=version.skill_pin),
        )
        loaded = asyncio.run(service.prepare(request, generator))
        loaded_methods.append(loaded)
        assert loaded.instructions == method
        catalog.disable(
            actors["admin"],
            skill.skill_id,
            expected_revision=store.get_skill(skill.skill_id).revision,
        )
        with pytest.raises(ManagedSkillError, match="not_available"):
            asyncio.run(service.prepare(request, generator))
    assert loaded_methods[0].pin.skill_id != loaded_methods[1].pin.skill_id
