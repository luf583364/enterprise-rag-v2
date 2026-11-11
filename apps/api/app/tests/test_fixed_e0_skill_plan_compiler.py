from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.application.execution.fixed_e0_skill_plan_compiler import (
    FixedE0SkillCompileError,
    FixedE0SkillPlanCompiler,
    build_fixed_e0_skill_plan_compiler,
)
from app.application.skills.skill_catalog_provider import get_builtin_skill_catalog_provider
from app.core.config import FeatureFlags
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.fixed_e0_compile import FixedE0SkillCompileRequestV1
from app.domain.skill_runtime.knowledge_retrieval_contract import (
    parse_multi_kb_ranking_stage,
    require_exact_multi_kb_node_scope,
)
from app.tests._configuration_surface_fixtures import configuration_surface_path

NOW = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)


def _connection_prerequisites() -> dict[str, bool]:
    return {
        "query_envelope_v1": True,
        "route_plan_v1": True,
        "analysis_directive_v1": True,
        "authorized_resource_routing": True,
        "authorized_scope_grant": True,
        "knowledge_base_snapshot_pinning": True,
        "delivery_view_model_v1": True,
        "delivery_view_sse_v1": True,
        "skill_catalog_v1": True,
        "skill_fixed_e0_compilation_v1": True,
        "skill_fixed_e0_primary_v1": True,
        "skill_fixed_e0_chat_primary_v1": True,
        "skill_knowledge_selected_scope_v1": True,
        "skill_multi_kb_retrieval_v1": True,
    }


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
    assert plan.max_elapsed_ms == 60_000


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
        configuration_surface_path(root, ".env"): "FF_V2_SKILL_FIXED_E0_COMPILATION_V1=true",
        root / ".env.example": "FF_V2_SKILL_FIXED_E0_COMPILATION_V1=false",
        configuration_surface_path(
            root, "apps/api/config/application.local.yaml"
        ): "skill_fixed_e0_compilation_v1: true",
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
        Path(__file__).parents[1] / "application" / "execution" / "fixed_e0_skill_plan_compiler.py"
    ).read_text(encoding="utf-8")

    assert "from app.application.execution.plan_executor import" not in source
    assert "from app.domain.agent_run.plan_executor import" not in source
    assert "from app.application.agent_tool import" not in source
    assert "CurrentOrchestrationRuntime" not in source
    assert "SkillSelectionCandidate" not in source
    assert "SkillResolver" not in source


def test_request_level_multi_kb_compile_is_flagged_and_scope_exact() -> None:
    from app.tests.test_knowledge_skill_selected_scope import _selected_packet, _Sources
    from app.tests.test_fixed_e0_primary_contract import NOW as SELECTED_NOW

    request = _selected_packet(selected=("kb-hr", "kb-default")).compile_request
    disabled = (
        FixedE0SkillPlanCompiler(
            get_builtin_skill_catalog_provider(), _Sources(), True, clock=lambda: SELECTED_NOW
        )
        .compile(request)
        .execution_plan
    )
    assert [node.knowledge_base_ids for node in disabled.nodes] == [("kb-hr",), ("kb-default",)]
    assert all(node.inputs == {} for node in disabled.nodes)

    enabled = (
        FixedE0SkillPlanCompiler(
            get_builtin_skill_catalog_provider(),
            _Sources(),
            True,
            clock=lambda: SELECTED_NOW,
            multi_kb_connection_enabled=True,
            multi_kb_rerank_strategy="per_resource",
        )
        .compile(request)
        .execution_plan
    )
    assert enabled.shape == "single"
    assert enabled.max_calls == 1
    assert len(enabled.nodes) == 1
    node = enabled.nodes[0]
    assert node.inputs == {
        "knowledge_retrieval_contract": "knowledge-multi-kb-retrieval.v1",
        "ranking_stage": "evidence_fusion",
    }
    assert node.source_ids == ("kb-default", "source-hr")
    assert node.knowledge_base_ids == ("kb-default", "kb-hr")
    assert node.document_ids == ()
    assert node.attachment_refs == ()
    assert enabled.source_binding_id == "source-hr"
    assert enabled.scope_binding is not None
    assert enabled.scope_binding.scope_grant_ref == request.scope_grant.to_execution_ref()


def test_request_level_multi_kb_compile_seals_global_stage_without_changing_single_kb() -> None:
    from app.tests.test_knowledge_skill_selected_scope import _selected_packet, _Sources
    from app.tests.test_fixed_e0_primary_contract import NOW as SELECTED_NOW

    compiler = FixedE0SkillPlanCompiler(
        get_builtin_skill_catalog_provider(),
        _Sources(),
        True,
        clock=lambda: SELECTED_NOW,
        multi_kb_connection_enabled=True,
        multi_kb_rerank_strategy="global",
    )
    multi = compiler.compile(_selected_packet().compile_request).execution_plan
    assert multi.nodes[0].inputs["ranking_stage"] == "retrieval_finalized"
    single = compiler.compile(_selected_packet(selected=("kb-default",)).compile_request)
    assert single.execution_plan.nodes[0].inputs == {}


def test_request_level_multi_kb_compile_refuses_filtered_or_invalid_strategy() -> None:
    from app.tests.test_knowledge_skill_selected_scope import _selected_packet, _Sources
    from app.tests.test_fixed_e0_primary_contract import NOW as SELECTED_NOW

    compiler = FixedE0SkillPlanCompiler(
        get_builtin_skill_catalog_provider(),
        _Sources(),
        True,
        clock=lambda: SELECTED_NOW,
        multi_kb_connection_enabled=True,
    )
    filtered = _selected_packet(document_ids=("doc-1",)).compile_request
    with pytest.raises(FixedE0SkillCompileError, match="MULTI_KB_DOCUMENT_FILTER_UNSUPPORTED"):
        compiler.compile(filtered)
    with pytest.raises(FixedE0SkillCompileError, match="MULTI_KB_RERANK_STRATEGY_INVALID"):
        FixedE0SkillPlanCompiler(
            get_builtin_skill_catalog_provider(),
            _Sources(),
            True,
            clock=lambda: SELECTED_NOW,
            multi_kb_connection_enabled=True,
            multi_kb_rerank_strategy="unknown",  # type: ignore[arg-type]
        ).compile(_selected_packet().compile_request)


@pytest.mark.parametrize(
    "inputs",
    [
        {},
        {"knowledge_retrieval_contract": "knowledge-multi-kb-retrieval.v1"},
        {
            "knowledge_retrieval_contract": "knowledge-multi-kb-retrieval.v2",
            "ranking_stage": "evidence_fusion",
        },
        {
            "knowledge_retrieval_contract": "knowledge-multi-kb-retrieval.v1",
            "ranking_stage": "other",
        },
        {
            "knowledge_retrieval_contract": "knowledge-multi-kb-retrieval.v1",
            "ranking_stage": "evidence_fusion",
            "extra": "x",
        },
    ],
)
def test_request_level_marker_parser_rejects_unsealed_values(inputs: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="MULTI_KB_NODE_INPUTS_INVALID"):
        parse_multi_kb_ranking_stage(inputs)


def test_request_level_node_rejects_partial_selected_scope() -> None:
    from app.tests.test_knowledge_skill_selected_scope import _selected_packet, _Sources
    from app.tests.test_fixed_e0_primary_contract import NOW as SELECTED_NOW

    request = _selected_packet().compile_request
    plan = (
        FixedE0SkillPlanCompiler(
            get_builtin_skill_catalog_provider(),
            _Sources(),
            True,
            clock=lambda: SELECTED_NOW,
            multi_kb_connection_enabled=True,
        )
        .compile(request)
        .execution_plan
    )
    node = plan.nodes[0]
    assert require_exact_multi_kb_node_scope(node, request.knowledge_scope) == "evidence_fusion"
    partial = node.model_copy(update={"knowledge_base_ids": ("kb-default",)})
    with pytest.raises(ValueError, match="MULTI_KB_NODE_SCOPE_MISMATCH"):
        require_exact_multi_kb_node_scope(partial, request.knowledge_scope)


def test_multi_kb_connection_flag_defaults_off_and_requires_selected_scope() -> None:
    assert not FeatureFlags(_env_file=None).skill_multi_kb_retrieval_v1
    with pytest.raises(ValueError, match="FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1"):
        FeatureFlags(_env_file=None, skill_multi_kb_retrieval_v1=True)


@pytest.mark.parametrize(
    "missing",
    [
        "skill_knowledge_selected_scope_v1",
        "authorized_scope_grant",
        "knowledge_base_snapshot_pinning",
    ],
)
def test_multi_kb_connection_requires_the_complete_governed_scope(missing: str) -> None:
    prerequisites = _connection_prerequisites()
    assert FeatureFlags(_env_file=None, **prerequisites).skill_multi_kb_retrieval_v1
    prerequisites[missing] = False
    with pytest.raises(ValueError, match="requires"):
        FeatureFlags(_env_file=None, **prerequisites)


def test_multi_kb_connection_factory_uses_only_server_strategy_and_flag() -> None:
    from app.tests.test_knowledge_skill_selected_scope import _selected_packet, _Sources
    from app.tests.test_fixed_e0_primary_contract import NOW as SELECTED_NOW

    request = _selected_packet().compile_request
    enabled = build_fixed_e0_skill_plan_compiler(
        catalog_provider=get_builtin_skill_catalog_provider(),
        source_capability_reader=_Sources(),
        flags=FeatureFlags(_env_file=None, **_connection_prerequisites()),
        multi_kb_rerank_strategy="global",
        clock=lambda: SELECTED_NOW,
    )
    assert enabled.compile(request).execution_plan.nodes[0].inputs["ranking_stage"] == (
        "retrieval_finalized"
    )
    disabled_flags = _connection_prerequisites()
    disabled_flags["skill_multi_kb_retrieval_v1"] = False
    disabled = build_fixed_e0_skill_plan_compiler(
        catalog_provider=get_builtin_skill_catalog_provider(),
        source_capability_reader=_Sources(),
        flags=FeatureFlags(_env_file=None, **disabled_flags),
        multi_kb_rerank_strategy="global",
        clock=lambda: SELECTED_NOW,
    )
    assert len(disabled.compile(request).execution_plan.nodes) == 2


def test_multi_kb_connection_flag_has_enabled_local_and_safe_example_mirrors() -> None:
    root = Path(__file__).parents[4]
    for path, expected in {
        configuration_surface_path(root, ".env"): "FF_V2_SKILL_MULTI_KB_RETRIEVAL_V1=true",
        root / ".env.example": "FF_V2_SKILL_MULTI_KB_RETRIEVAL_V1=false",
        configuration_surface_path(
            root, "apps/api/config/application.local.yaml"
        ): "skill_multi_kb_retrieval_v1: true",
        root / "apps/api/config/application.example.yaml": "skill_multi_kb_retrieval_v1: false",
    }.items():
        lines = path.read_text(encoding="utf-8").splitlines()
        index = [line.strip() for line in lines].index(expected)
        assert lines[index - 1].lstrip().startswith("#")
        assert any("\u4e00" <= character <= "\u9fff" for character in lines[index - 1])
