"""Readiness must match chat prerequisites without probing Office or models."""

from types import SimpleNamespace

import pytest

from app.application.skills.managed_skill_setup import instruction_runtime_health


def configured():
    flags = SimpleNamespace(
        managed_instruction_skills_v1=True,
        chat_api=True,
        model_access_v1=True,
        query_envelope_v1=True,
        network_modes_v1=True,
        shared_context_tool=True,
        server_session_memory=True,
        conversation_memory_actions=True,
        office_skill_execution_v1=False,
    )
    return (
        SimpleNamespace(
            session_message_store=object(),
            resource_authorization_runtime_mode="enforce",
            route_plan_service=object(),
        ),
        SimpleNamespace(flags=flags, server_session_memory_mode="primary"),
    )


def test_instruction_ready_without_office_execution_flag():
    container, settings = configured()
    assert instruction_runtime_health(container, settings) == ()


@pytest.mark.parametrize(
    "flag",
    [
        "chat_api",
        "model_access_v1",
        "query_envelope_v1",
        "network_modes_v1",
        "shared_context_tool",
    ],
)
def test_missing_entry_flag_is_an_explicit_unavailable_reason(flag):
    container, settings = configured()
    setattr(settings.flags, flag, False)
    assert f"skill_instruction_{flag}_required" in instruction_runtime_health(container, settings)


@pytest.mark.parametrize("mode", ["disabled", "shadow"])
def test_non_primary_memory_is_not_instruction_ready(mode):
    container, settings = configured()
    settings.server_session_memory_mode = mode
    assert instruction_runtime_health(container, settings) == (
        "skill_instruction_primary_memory_required",
    )


@pytest.mark.parametrize("flag", ["server_session_memory", "conversation_memory_actions"])
def test_effective_memory_guard_is_reused(flag):
    container, settings = configured()
    setattr(settings.flags, flag, False)
    assert instruction_runtime_health(container, settings) == (
        "skill_instruction_primary_memory_required",
    )


def test_missing_route_plan_and_disabled_profile_are_explicit():
    container, settings = configured()
    container.route_plan_service = None
    assert instruction_runtime_health(container, settings) == (
        "skill_instruction_route_plan_required",
    )
    settings.flags.managed_instruction_skills_v1 = False
    assert instruction_runtime_health(container, settings) == ("skill_instruction_disabled",)


def test_authorization_dependency_remains_fail_closed():
    container, settings = configured()
    container.resource_authorization_runtime_mode = "shadow"
    assert instruction_runtime_health(container, settings) == ("skill_authorization_unavailable",)
