from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.application.fixed_e0_skill_plan_compiler import (
    FixedE0SkillCompileError,
    FixedE0SkillPlanCompiler,
    build_fixed_e0_skill_plan_compiler,
)
from app.application.skill_catalog_provider import get_builtin_skill_catalog_provider
from app.core.config import FeatureFlags
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.fixed_e0_compile import FixedE0SkillCompileRequestV1

NOW = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)


@dataclass(frozen=True)
class _SourceReader:
    capability_ids: frozenset[str] | None = frozenset({"knowledge_text_search"})

    def capability_ids_for(self, source_binding_id: str) -> frozenset[str] | None:
        return self.capability_ids if source_binding_id == "kb-default" else None


def _grant(**overrides: object) -> AuthorizedScopeGrant:
    values: dict[str, object] = {
        "grant_id": "grant-fixed-e0-1",
        "request_id": "request-fixed-e0-1",
        "trace_id": "request-fixed-e0-1",
        "actor_id": "user-fixed-e0-1",
        "role": "viewer",
        "knowledge_query_capability_granted": True,
        "workspace": "knowledge",
        "capability_registry_version": "cap-v1",
        "data_profile_version": "profile-v1",
        "source_binding_version": "binding-v1",
        "requested_goal_types": ("knowledge.question_answer",),
        "authorized_goal_types": ("knowledge.question_answer",),
        "authorized_capability_ids": ("knowledge_search",),
        "authorized_source_ids": ("kb-default",),
        "knowledge_base_ids": ("kb-default",),
        "scope_outcome": "full",
        "issued_at": NOW - timedelta(minutes=1),
        "expires_at": NOW + timedelta(minutes=5),
    }
    values.update(overrides)
    return AuthorizedScopeGrant(**values)


def _request(**overrides: object) -> FixedE0SkillCompileRequestV1:
    catalog = get_builtin_skill_catalog_provider().get_release()
    values: dict[str, object] = {
        "compile_request_id": "compile-fixed-e0-1",
        "catalog_release_ref": catalog.to_ref(),
        "skill_pin": catalog.entries[0].skill_pin,
        "request_ref": RequestRef(
            request_id="request-fixed-e0-1",
            trace_id="request-fixed-e0-1",
            agent_run_id="run-fixed-e0-1",
            actor_id="user-fixed-e0-1",
            workspace="knowledge",
            query_envelope_hash="a" * 64,
            context_packet_id="packet-fixed-e0-1",
            context_packet_revision=1,
        ),
        "route_plan_id": "route-fixed-e0-1",
        "route_plan_revision": 1,
        "route_plan_hash": "b" * 64,
        "route_goal_type": "knowledge.question_answer",
        "scope_grant": _grant(),
        "runtime_ref": RuntimeRef(
            release_id="release-v1",
            runtime_data_profile_id="profile",
            runtime_data_profile_version="profile-v1",
            capability_registry_version="cap-v1",
            source_binding_version="binding-v1",
            policy_snapshot_version="policy-v1",
        ),
        "source_binding_id": "kb-default",
        "requested_at": NOW,
    }
    values.update(overrides)
    return FixedE0SkillCompileRequestV1.build(**values)


def _compiler(
    *, enabled: bool = True, reader: _SourceReader | None = None
) -> FixedE0SkillPlanCompiler:
    return FixedE0SkillPlanCompiler(
        catalog_provider=get_builtin_skill_catalog_provider(),
        source_capability_reader=reader or _SourceReader(),
        enabled=enabled,
        clock=lambda: NOW,
    )


def test_exact_fixed_e0_pin_compiles_to_the_existing_scope_bound_execution_plan() -> None:
    compiled = _compiler().compile(_request())

    plan = compiled.execution_plan
    assert compiled.skill_pin == _request().skill_pin
    assert plan.shape == "single"
    assert plan.approved_capabilities == ["knowledge_search"]
    assert plan.nodes[0].tool_name == "knowledge_search"
    assert plan.nodes[0].inputs == {}
    assert plan.scope_binding is not None
    assert plan.scope_binding.scope_grant_ref == _request().scope_grant.to_execution_ref()
    assert plan.max_calls == 1


@pytest.mark.parametrize(
    ("compile_request", "reader", "expected_code"),
    (
        (
            _request(
                catalog_release_ref=_request().catalog_release_ref.model_copy(
                    update={"revision": 999}
                )
            ),
            _SourceReader(),
            "SKILL_CATALOG_RELEASE_MISMATCH",
        ),
        (
            _request(route_goal_type="knowledge_answer"),
            _SourceReader(),
            "SKILL_ROUTE_GOAL_MISMATCH",
        ),
        (
            _request(scope_grant=_grant(knowledge_query_capability_granted=False)),
            _SourceReader(),
            "SKILL_FUNCTIONAL_PERMISSION_NOT_AUTHORIZED",
        ),
        (
            _request(),
            _SourceReader(capability_ids=frozenset()),
            "SKILL_SOURCE_CAPABILITY_NOT_BOUND",
        ),
        (
            _request(scope_grant=_grant(expires_at=NOW - timedelta(seconds=1))),
            _SourceReader(),
            "SCOPE_GRANT_EXPIRED",
        ),
    ),
)
def test_fixed_e0_compilation_fails_closed_before_execution(
    compile_request: FixedE0SkillCompileRequestV1,
    reader: _SourceReader,
    expected_code: str,
) -> None:
    with pytest.raises(FixedE0SkillCompileError, match=expected_code) as error:
        _compiler(reader=reader).compile(compile_request)

    assert error.value.code == expected_code


def test_feature_switch_disables_compilation_before_plan_construction() -> None:
    with pytest.raises(
        FixedE0SkillCompileError,
        match="SKILL_FIXED_E0_COMPILATION_DISABLED",
    ):
        _compiler(enabled=False).compile(_request())


def test_feature_flag_factory_controls_the_only_p2_compilation_entrypoint() -> None:
    compiler = build_fixed_e0_skill_plan_compiler(
        catalog_provider=get_builtin_skill_catalog_provider(),
        source_capability_reader=_SourceReader(),
        flags=FeatureFlags(skill_fixed_e0_compilation_v1=False),
        clock=lambda: NOW,
    )

    with pytest.raises(FixedE0SkillCompileError, match="SKILL_FIXED_E0_COMPILATION_DISABLED"):
        compiler.compile(_request())


def test_p2_feature_switch_is_present_in_every_required_configuration_surface() -> None:
    root = Path(__file__).parents[4]
    expectations = {
        root / ".env": "FF_V2_SKILL_FIXED_E0_COMPILATION_V1=true",
        root / ".env.example": "FF_V2_SKILL_FIXED_E0_COMPILATION_V1=false",
        root / "apps/api/config/application.local.yaml": "skill_fixed_e0_compilation_v1: true",
        root / "apps/api/config/application.example.yaml": "skill_fixed_e0_compilation_v1: false",
    }

    for path, expected in expectations.items():
        assert expected in path.read_text(encoding="utf-8"), path


def test_compile_request_is_immutable_hash_sealed_and_server_scope_bound() -> None:
    request = _request()

    with pytest.raises(Exception):
        request.skill_pin = request.skill_pin  # type: ignore[misc]
    raw = request.model_dump(mode="json")
    raw["content_hash"] = "0" * 64
    with pytest.raises(ValueError, match="content hash mismatch"):
        FixedE0SkillCompileRequestV1.model_validate(raw)


def test_p2_compiler_does_not_import_an_executor_tool_model_or_resolver() -> None:
    source = (
        Path(__file__).parents[1] / "application" / "fixed_e0_skill_plan_compiler.py"
    ).read_text(encoding="utf-8")

    assert "from app.application.plan_executor import" not in source
    assert "from app.domain.agent_run.plan_executor import" not in source
    assert "from app.application.agent_tool import" not in source
    assert "CurrentOrchestrationRuntime" not in source
    assert "SkillSelectionCandidate" not in source
    assert "SkillResolver" not in source
