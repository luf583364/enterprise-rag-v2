"""Synthetic services only; no private configuration or live provider calls."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import anyio

from app.application.execution.aihot_read_tool import (
    AIHotReadError,
    AIHotReadTool,
    decode_aihot_result,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.evidence.external_news_evidence import build_external_news_evidence
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.domain.analysis.external_news import analyze_external_news
from app.domain.agent_run.delivery_v1 import DeliveryPlanRequestV1, DeliveryRequestV1
from app.application.skills.published_skill_catalog_provider import (
    PublishedSkillArtifact,
    PublishedSkillCatalogProvider,
)
from app.application.execution.reviewed_skill_plan_compiler import (
    AIHOT_PLAN_TEMPLATE_V1,
    ReviewedSkillPlanCompiler,
)
from app.application.skills.skill_package_inspection import inspect_skill_package
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.registry import AgentRunRegistry, SourceRegistration
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.network_policy.contracts import (
    EgressDecisionV1,
    PurposeDestinationBindingV1,
    ResolvedNetworkContextV1,
)
from app.domain.network_policy.targets import DestinationPolicy
from app.domain.query_routing.hashing import canonical_json, canonical_sha256
from app.domain.query_routing.route_plan import (
    EvidenceRequirement,
    GoalSpec,
    RoutePlan,
    QueryResolution,
    RouteScope,
    ScopeIntent,
    PolicySummary,
    RequestRef as RouteRequestRef,
)
from app.domain.query_routing.query_envelope import DeliveryPreference
from app.domain.query_routing.analysis_directive import AnalysisDirective, AnalysisDirectiveDecision
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.catalog import SkillCatalogEntryV2, SkillCatalogReleaseV2
from app.domain.skill_runtime.external_news import (
    AIHotReadInputV1,
    ExternalNewsResultsPayloadV1,
    NEWS_GOAL,
)
from app.domain.skill_runtime.ingress import (
    ReviewedSkillBindingV1,
    SkillSupplyChainReviewV1,
    SUPPLY_CHAIN_CHECKS,
)
from app.domain.skill_runtime.manifest import SkillBudgetCeilingV1, SkillManifestV2

NOW = datetime(2026, 10, 8, 9, tzinfo=UTC)
DESTINATION = DestinationPolicy(
    destination_id="synthetic-aihot",
    destination_revision=1,
    display_name="Synthetic AIHOT",
    network_mode="connected",
    base_url="https://news.example.org",
)


def _artifact(id_, schema, value):
    ref = VersionedArtifactRefV1(
        artifact_id=id_,
        revision=1,
        artifact_schema_version=schema,
        artifact_hash=canonical_sha256(value),
    )
    return PublishedSkillArtifact(ref, canonical_json(value).encode("utf-8"))


def _fixture(tmp_path):
    directory = tmp_path / "aihot-read"
    directory.mkdir()
    (directory / "SKILL.md").write_text(
        "---\nname: aihot-read\ndescription: Synthetic package\n---\n", encoding="utf-8"
    )
    package = inspect_skill_package(directory, enabled=True)
    artifacts = (
        _artifact("aihot-input", "json-schema.v1", AIHotReadInputV1.model_json_schema()),
        _artifact(
            "aihot-output", "json-schema.v1", ExternalNewsResultsPayloadV1.model_json_schema()
        ),
        _artifact("aihot-plan", "reviewed-skill-plan-template.v1", AIHOT_PLAN_TEMPLATE_V1),
        _artifact("aihot-adapter", "skill-adapter.v1", {"adapter": "aihot-read", "version": "v1"}),
    )
    receipt = SkillSupplyChainReviewV1(
        publisher_id="synthetic-publisher",
        reviewer_id="synthetic-owner",
        reviewed_at=NOW,
        source_package_ref=package.inspection.package_ref,
        adapter_ref=artifacts[3].ref,
        checks={c: "passed" for c in SUPPLY_CHAIN_CHECKS},
    )
    artifacts += (
        _artifact("aihot-supply-chain", "supply-chain-review.v1", receipt.model_dump(mode="json")),
    )
    base = dict(
        skill_id="external.aihot.read",
        revision=1,
        skill_version="1.0.0",
        origin="external_curated",
        display_name="合成资讯",
        safe_description="只读模拟资讯",
        supported_goal_types=(NEWS_GOAL,),
        required_functional_permission_ids=("network.news.read",),
        required_execution_capability_ids=("external_news_read",),
        required_source_capability_ids=("external_news_public_read",),
        tool_contract_refs=(artifacts[3].ref,),
        input_schema_ref=artifacts[0].ref,
        output_schema_ref=artifacts[1].ref,
        plan_template_ref=artifacts[2].ref,
        budget_ceiling=SkillBudgetCeilingV1(max_calls=1, max_elapsed_ms=20_000),
        created_at=NOW,
    )
    review = ReviewedSkillBindingV1.build(
        **base,
        source_package_ref=package.inspection.package_ref,
        adapter_ref=artifacts[3].ref,
        supply_chain_review_ref=artifacts[4].ref,
        reviewer_id="synthetic-owner",
        reviewed_at=NOW,
    )
    manifest = SkillManifestV2.build(
        **base,
        source_package_ref=package.inspection.package_ref,
        reviewed_binding_ref=review.to_ref(),
    )
    release = SkillCatalogReleaseV2.build(
        catalog_release_id="synthetic-skills",
        revision=1,
        application_release_id="synthetic-runtime",
        policy_snapshot_version="synthetic-policy",
        entries=(SkillCatalogEntryV2.from_manifest(manifest, required_input_names=("operation",)),),
        created_at=NOW,
    )
    state = {"active": release.to_ref(), "revoked": set(), "enabled": True}
    provider = PublishedSkillCatalogProvider(
        release,
        (manifest,),
        (review,),
        (package,),
        artifacts,
        lambda: state["active"],
        lambda ref: ref in state["revoked"],
        lambda: state["enabled"],
    )
    registry = AgentRunRegistry(
        sources=[
            SourceRegistration(
                source_id="synthetic-news",
                source_type="public_web",
                status="enabled",
                capabilities=frozenset({"external_news_public_read"}),
            )
        ]
    )
    state["sources"] = registry
    runtime = RuntimeRef(
        release_id="synthetic-runtime",
        runtime_data_profile_id="synthetic-profile",
        runtime_data_profile_version="synthetic-profile-v1",
        capability_registry_version="synthetic-capabilities",
        source_binding_version="synthetic-source-v1",
        policy_snapshot_version="synthetic-policy",
    )
    lineage = RuntimeLineageRefV1.build(
        release_id=runtime.release_id,
        runtime_data_profile_refs=(
            VersionedArtifactRefV1(
                artifact_id=runtime.runtime_data_profile_id,
                revision=1,
                artifact_schema_version="single-source-data-profile.v1",
                artifact_hash="a" * 64,
            ),
        ),
        capability_registry_version=runtime.capability_registry_version,
        source_binding_versions=(runtime.source_binding_version,),
        policy_snapshot_version=runtime.policy_snapshot_version,
    )
    grant = AuthorizedScopeGrant(
        grant_id="synthetic-grant",
        request_id="synthetic-request",
        trace_id="synthetic-request",
        actor_id="synthetic-user",
        role="synthetic-reader",
        workspace="knowledge",
        authorization_mode="enforce",
        capability_registry_version=runtime.capability_registry_version,
        data_profile_version=runtime.runtime_data_profile_version,
        source_binding_version=runtime.source_binding_version,
        requested_goal_types=(NEWS_GOAL,),
        authorized_goal_types=(NEWS_GOAL,),
        authorized_capability_ids=("external_news_read",),
        authorized_source_ids=("synthetic-news",),
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=5),
    )
    goal = GoalSpec(
        goal_id="synthetic-news-goal",
        ordinal=1,
        domain="knowledge",
        goal_type=NEWS_GOAL,
        objective="Read synthetic news",
        standalone_query="Read synthetic news",
        confidence=1,
        evidence_requirements=(
            EvidenceRequirement(
                requirement_id="synthetic-news-evidence",
                evidence_kind="public_web",
                subject_refs=("synthetic-news",),
            ),
        ),
    )
    request_ref = RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        agent_run_id="synthetic-run",
        workspace="knowledge",
        query_envelope_hash="b" * 64,
        context_packet_id="synthetic-context",
        context_packet_revision=0,
    )
    compiler = ReviewedSkillPlanCompiler(
        provider,
        registry,
        enabled=lambda: state["enabled"],
        require_permission=lambda actor, permission: None,
        clock=lambda: NOW,
    )
    route = RoutePlan(
        route_plan_id="synthetic-route",
        revision=1,
        disposition="proceed",
        request_ref=RouteRequestRef(
            **request_ref.model_dump(exclude={"agent_run_id", "actor_id", "workspace"})
        ),
        query_resolution=QueryResolution(
            effective_query="Read synthetic news",
            dialogue_act="request",
            conversation_action="new",
            relation_type="standalone",
        ),
        goals=(goal,),
        scope=RouteScope(
            scope_intent=ScopeIntent(derivation="deterministic_slot"),
            authorized_scope_grant_ref=grant.to_ref(),
            scope_outcome="full",
        ),
        delivery_intent=DeliveryPreference(mode="answer", stream=True),
        policy_summary=PolicySummary(
            semantic_confidence=1,
            goal_registry_version="synthetic-goals",
            slot_schema_version="synthetic-slots",
            policy_snapshot_version="synthetic-policy",
        ),
    )
    directive = AnalysisDirective(
        directive_id="synthetic-routing-directive",
        analysis_kind="grounded_answer",
        resolved_query=route.query_resolution.effective_query,
        goal_refs=(goal.goal_id,),
        subject_refs=("synthetic-news",),
    )
    decision = AnalysisDirectiveDecision(
        decision_id="synthetic-routing-decision",
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        outcome="ready",
        directive_ref=directive.to_ref(),
        reason_codes=("READY",),
    )
    args = dict(
        pin=manifest.to_pin(),
        catalog_ref=release.to_ref(),
        goal=goal,
        grant=grant,
        request_ref=request_ref,
        runtime_ref=runtime,
        runtime_lineage=lineage,
        source_id="synthetic-news",
        route_plan=route,
        analysis_directive=directive,
        analysis_decision=decision,
        session_id="synthetic-session",
    )
    return provider, manifest, compiler, args, state


def _response(request, *, title="Synthetic launch", published=None):
    item = {
        "id": "synthetic-item",
        "title": title,
        "originalTitle": None,
        "summary": "Synthetic provider summary",
        "source": {"name": "Synthetic publisher"},
        "links": {
            "aihot": "https://news.example.org/items/synthetic-item",
            "original": "https://original.example.org/item",
        },
    }
    if request.operation == "hot":
        item.update(
            rank=1,
            sourceCount=2,
            signalCount=3,
            sourceNames=["Synthetic publisher"],
            latestAt=NOW.isoformat(),
        )
        value = {"schemaVersion": 1, "count": 1, "items": [item]}
    else:
        item.update(
            publishedAt=published,
            discoveredAt=NOW.isoformat(),
            category=None,
            score=90,
            selected=True,
        )
        _, params = request.request_parts()
        value = {
            "schemaVersion": 1,
            "query": {**params, "q": request.q},
            "items": [item],
            "page": {"nextCursor": None},
        }
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


class _Network:
    def __init__(self):
        self.calls = []
        binding = PurposeDestinationBindingV1(
            model_access_release_id="synthetic-model-release",
            purpose="web_search",
            network_mode="connected",
            connection_id="synthetic-connection",
            connection_revision=1,
            destination_id=DESTINATION.destination_id,
            destination_revision=1,
        )
        self.models = SimpleNamespace(
            load=lambda _: SimpleNamespace(policy_bindings=lambda _: (binding,))
        )

    def authorize_call(self, call, **kwargs):
        self.calls.append(call)
        return EgressDecisionV1(
            schema_version="egress-decision.v1",
            outcome="allow",
            reason_code="synthetic-allowed",
            policy_revision=1,
            checked_at=NOW,
            call_id=call.call_id,
        )


class _Reader:
    def __init__(self, raw):
        self.raw, self.calls = raw, 0

    def read(self, request, *, authorize):
        authorize()
        self.calls += 1
        return self.raw


def _tool(provider, reader, network, args, state):
    net = ResolvedNetworkContextV1(
        schema_version="resolved-network-context.v1",
        request_id=args["grant"].request_id,
        trace_id=args["grant"].trace_id,
        actor_id=args["grant"].actor_id,
        auth_session_id="synthetic-auth",
        workspace_id="synthetic-workspace",
        conversation_session_id="synthetic-session",
        network_binding_revision=1,
        answer_method="web_search",
        recipient_set_hash="d" * 64,
        release_id="synthetic-runtime",
        data_profile_version="synthetic-profile-v1",
        source_binding_version="synthetic-source-v1",
        model_access_release_id="synthetic-model-release",
        authorization_revision=0,
        network_policy_revision=1,
    )
    sources = SimpleNamespace(
        capability_ids_for=lambda id_: state["sources"].capability_ids_for(id_)
    )
    return AIHotReadTool(
        reader,
        provider,
        sources,
        destination=DESTINATION,
        network=network,
        network_context=net,
        enabled=lambda: state["enabled"],
        require_permission=lambda actor, p: None,
        clock=lambda: NOW,
    )


@pytest.mark.parametrize("operation", ["latest", "search", "hot"])
def test_original_executor_accepts_three_operations(tmp_path, operation):
    provider, manifest, compiler, args, state = _fixture(tmp_path)
    request = AIHotReadInputV1(operation=operation, q="公开主题" if operation == "search" else None)
    context = compiler.compile_aihot(**args, typed_input=request)
    reader, network = _Reader(_response(request)), _Network()
    tool = _tool(provider, reader, network, args, state)
    plan = context.control.plan
    batch = anyio.run(
        lambda: PlanExecutor([], tools_v2=(tool,), clock=lambda: NOW).execute_v2(
            plan, context, {plan.nodes[0].node_id: request}, args["runtime_lineage"]
        )
    )
    assert batch.status == "completed", batch.model_dump()
    payload = batch.results[0].payload
    assert isinstance(payload, ExternalNewsResultsPayloadV1)
    assert payload.items[0].published_at is None
    assert payload.items[0].summary_basis == "provider_generated"
    assert reader.calls == 1 and len(network.calls) >= 2
    assert batch.results[0].provenance[0].snapshot_id == payload.response_sha256
    assert "EXTERNAL_NEWS_ORIGINAL_NOT_FETCHED" in batch.results[0].limitation_codes
    assert all("Read synthetic news" not in c.input_text.get_secret_value() for c in network.calls)
    evidence = build_external_news_evidence(
        batch,
        context,
        provider,
        assessed_at=NOW,
        enabled=lambda: state["enabled"],
        sources=state["sources"],
        require_permission=lambda actor, permission: None,
    )
    analysis = analyze_external_news(evidence, analyzed_at=NOW)
    assert analysis.snapshot.directive_id == args["analysis_directive"].directive_id
    assert analysis.output.outcome == "deliverable_with_limitations"
    citations = evidence.citation_catalog()
    delivery = DeliveryPlanRequestV1(
        idempotency_key="synthetic-delivery",
        analysis_output=analysis.output,
        analysis_output_ref=analysis.output.to_ref(),
        citation_catalog=citations,
        delivery_request=DeliveryRequestV1(
            delivery_request_id="synthetic-delivery-request",
            request_ref=args["request_ref"],
            surface="chat",
            format="view_model",
            detail_level="standard",
            locale="zh-CN",
            timezone="Asia/Shanghai",
            requested_at=NOW,
        ),
    )
    delivered = DeterministicDeliveryPlannerV1().plan(delivery, analysis.snapshot)
    assert delivered.outcome in {"planned", "planned_degraded"}, delivered
    view = DeterministicAnswerViewProjectorV1().project(
        delivered, analysis.output, analysis.snapshot, citations
    )
    assert view.citations and {c.evidence_id for c in view.citations} == {
        i.evidence_id for i in evidence.items
    }
    assert all(c.source_span == payload.items[0].service_url for c in view.citations)
    assert "EXTERNAL_NEWS_ORIGINAL_NOT_FETCHED" in analysis.snapshot.limitations


def _execute(tmp_path, *, mutate=None, raw=None, failure=None):
    provider, manifest, compiler, args, state = _fixture(tmp_path)
    request = AIHotReadInputV1(operation="latest")
    context = compiler.compile_aihot(**args, typed_input=request)

    class Reader(_Reader):
        def read(self, request, *, authorize):
            authorize()
            self.calls += 1
            if mutate:
                mutate(state, manifest)
            if failure:
                raise failure
            return self.raw

    reader = Reader(raw if raw is not None else _response(request))
    tool = _tool(provider, reader, _Network(), args, state)
    plan = context.control.plan
    batch = anyio.run(
        lambda: PlanExecutor([], tools_v2=(tool,), clock=lambda: NOW).execute_v2(
            plan, context, {plan.nodes[0].node_id: request}, args["runtime_lineage"]
        )
    )
    return provider, context, state, batch, reader


@pytest.mark.parametrize(
    "status,code",
    [
        (429, "EXTERNAL_NEWS_RATE_LIMITED"),
        (503, "EXTERNAL_NEWS_UNAVAILABLE"),
        (304, "EXTERNAL_NEWS_CACHE_MISSING"),
    ],
)
def test_http_failures_are_explicit_and_not_retried(tmp_path, status, code):
    *_, batch, reader = _execute(tmp_path, failure=AIHotReadError(code))
    assert batch.status == "failed" and batch.results[0].error.code == code
    assert reader.calls == 1


@pytest.mark.parametrize(
    "status,upstream_code,expected",
    [
        (429, "MODEL_PROVIDER_REJECTED", "EXTERNAL_NEWS_RATE_LIMITED"),
        (503, "MODEL_PROVIDER_REJECTED", "EXTERNAL_NEWS_UNAVAILABLE"),
        (304, "MODEL_PROVIDER_REJECTED", "EXTERNAL_NEWS_CACHE_MISSING"),
        (None, "MODEL_PROVIDER_TIMEOUT", "EXTERNAL_NEWS_TIMEOUT"),
    ],
)
def test_http_adapter_uses_fixed_governed_transport(status, upstream_code, expected):
    from app.infrastructure.governed_http import ProviderRequestFailed
    from app.infrastructure.aihot_http import AIHotHttpReader

    calls = []

    def request_bytes(policy, url, **kwargs):
        calls.append((policy, url, kwargs))
        kwargs["authorize"]()
        raise ProviderRequestFailed(upstream_code, http_status=status)

    reader = AIHotHttpReader(DESTINATION, SimpleNamespace(request_bytes=request_bytes))
    with pytest.raises(AIHotReadError, match=expected):
        reader.read(AIHotReadInputV1(operation="search", q="public topic"), authorize=lambda: None)
    assert len(calls) == 1 and calls[0][1] == (
        "https://news.example.org/api/v1/items?mode=selected&by=published&window=24h&limit=10&q=public+topic"
    )
    assert calls[0][2]["method"] == "GET" and calls[0][2]["max_bytes"] == 1_048_576
    assert calls[0][2]["timeout"] == 20 and "Authorization" not in calls[0][2]["headers"]


@pytest.mark.parametrize("mutation", ["disabled", "revoked", "release_changed", "source_disabled"])
def test_withdrawal_during_read_never_admits_results(tmp_path, mutation):
    def withdraw(state, manifest):
        if mutation == "disabled":
            state["enabled"] = False
        elif mutation == "revoked":
            state["revoked"].add(manifest.reviewed_binding_ref)
        elif mutation == "release_changed":
            state["active"] = None
        else:
            state["sources"] = AgentRunRegistry()

    provider, context, state, batch, reader = _execute(tmp_path, mutate=withdraw)
    assert batch.status == "denied" and batch.results[0].payload is None
    assert reader.calls == 1
    with pytest.raises((ValueError, ExecutionScopeViolation)):
        build_external_news_evidence(
            batch,
            context,
            provider,
            assessed_at=NOW,
            enabled=lambda: state["enabled"],
            sources=state["sources"],
            require_permission=lambda actor, permission: None,
        )


def test_routing_cannot_silently_drop_other_goals(tmp_path):
    _, _, compiler, args, _ = _fixture(tmp_path)
    args["route_plan"] = args["route_plan"].model_copy(
        update={
            "goals": (
                args["goal"],
                args["goal"].model_copy(update={"goal_id": "other-goal", "ordinal": 2}),
            )
        }
    )
    with pytest.raises(ExecutionScopeViolation, match="SKILL_ROUTING_AUTHORITY_MISMATCH"):
        compiler.compile_aihot(**args, typed_input=AIHotReadInputV1(operation="latest"))


def test_analysis_directive_must_match_original_routing_decision(tmp_path):
    _, _, compiler, args, _ = _fixture(tmp_path)
    args["analysis_directive"] = args["analysis_directive"].model_copy(
        update={"directive_id": "forged-directive"}
    )
    with pytest.raises(ValueError, match="SKILL_ROUTING_AUTHORITY_MISMATCH"):
        compiler.compile_aihot(**args, typed_input=AIHotReadInputV1(operation="latest"))


def test_empty_upstream_is_proved_but_not_a_fabricated_success(tmp_path):
    request = AIHotReadInputV1(operation="latest")
    data = json.loads(_response(request))
    data["items"] = []
    provider, context, state, batch, _ = _execute(tmp_path, raw=json.dumps(data).encode())
    assert batch.status == "completed" and batch.results[0].status == "empty"
    evidence = build_external_news_evidence(
        batch,
        context,
        provider,
        assessed_at=NOW,
        enabled=lambda: state["enabled"],
        sources=state["sources"],
        require_permission=lambda actor, permission: None,
    )
    analysis = analyze_external_news(evidence, analyzed_at=NOW)
    assert not evidence.items and not evidence.citation_catalog().items
    assert analysis.output.outcome == "refused" and analysis.snapshot is None
    assert not analysis.output.verified_data_views


def test_evidence_cannot_borrow_another_source(tmp_path):
    provider, context, state, batch, _ = _execute(tmp_path)
    bad = (
        batch.results[0]
        .provenance[0]
        .model_copy(update={"data_profile_version": "another-profile-version"})
    )
    result = batch.results[0].model_copy(update={"provenance": (bad,)})
    # Rebuild rather than relying only on the outer batch seal to reject tampering.
    altered = type(batch).model_validate(
        {**batch.model_dump(exclude={"results"}), "results": (result,)}
    )
    with pytest.raises(ValueError, match="NEWS_EVIDENCE_SOURCE_MISMATCH"):
        build_external_news_evidence(
            altered,
            context,
            provider,
            assessed_at=NOW,
            enabled=lambda: state["enabled"],
            sources=state["sources"],
            require_permission=lambda actor, permission: None,
        )


def test_hash_and_lifecycle_reject_stale_manifests(tmp_path):
    provider, manifest, compiler, args, state = _fixture(tmp_path)
    assert provider.resolve_manifest(manifest.to_pin()) == manifest
    state["revoked"].add(manifest.reviewed_binding_ref)
    with pytest.raises(ValueError, match="SKILL_RELEASE_INACTIVE"):
        provider.resolve_manifest(manifest.to_pin())


@pytest.mark.parametrize("field,value", [("schemaVersion", 2), ("items", "not a list")])
def test_upstream_contract_is_strict(field, value):
    request = AIHotReadInputV1(operation="latest")
    data = json.loads(_response(request))
    data[field] = value
    with pytest.raises(AIHotReadError, match="EXTERNAL_NEWS_CONTRACT_MISMATCH"):
        decode_aihot_result(
            json.dumps(data).encode(),
            request,
            source_id="synthetic-news",
            retrieved_at=NOW,
            destination=DESTINATION,
        )


def test_duplicate_json_is_rejected():
    request = AIHotReadInputV1(operation="latest")
    with pytest.raises(AIHotReadError, match="EXTERNAL_NEWS_CONTRACT_MISMATCH"):
        decode_aihot_result(
            b'{"schemaVersion":1,"schemaVersion":1}',
            request,
            source_id="synthetic-news",
            retrieved_at=NOW,
            destination=DESTINATION,
        )


def test_disabled_compilation_preserves_builtin_catalog(tmp_path):
    from app.application.skills.skill_catalog_provider import get_builtin_skill_catalog_provider

    builtin = get_builtin_skill_catalog_provider().get_release()
    _, _, compiler, args, state = _fixture(tmp_path)
    state["enabled"] = False
    with pytest.raises(ExecutionScopeViolation, match="AIHOT_READ_DISABLED"):
        compiler.compile_aihot(**args, typed_input=AIHotReadInputV1(operation="latest"))
    assert get_builtin_skill_catalog_provider().get_release() == builtin


@pytest.mark.parametrize("change", ["actor_id", "source_binding_version"])
def test_network_identity_change_is_denied_before_read(tmp_path, change):
    provider, _, compiler, args, state = _fixture(tmp_path)
    request = AIHotReadInputV1(operation="latest")
    context = compiler.compile_aihot(**args, typed_input=request)
    reader = _Reader(_response(request))
    tool = _tool(provider, reader, _Network(), args, state)
    tool.network_context = tool.network_context.model_copy(update={change: "unauthorized"})
    plan = context.control.plan
    batch = anyio.run(
        lambda: PlanExecutor([], tools_v2=(tool,), clock=lambda: NOW).execute_v2(
            plan, context, {plan.nodes[0].node_id: request}, args["runtime_lineage"]
        )
    )
    assert batch.status == "denied" and reader.calls == 0
    assert batch.results[0].error.code == "AIHOT_EXECUTION_CONTEXT_MISMATCH"


def test_typed_model_input_cannot_replace_compiled_operation(tmp_path):
    provider, _, compiler, args, state = _fixture(tmp_path)
    request = AIHotReadInputV1(operation="latest")
    context = compiler.compile_aihot(**args, typed_input=request)
    reader = _Reader(_response(request))
    tool = _tool(provider, reader, _Network(), args, state)
    plan = context.control.plan
    substituted = AIHotReadInputV1(operation="search", q="public query")
    batch = anyio.run(
        lambda: PlanExecutor([], tools_v2=(tool,), clock=lambda: NOW).execute_v2(
            plan, context, {plan.nodes[0].node_id: substituted}, args["runtime_lineage"]
        )
    )
    assert batch.status == "denied" and reader.calls == 0


def test_current_permission_denial_is_not_overridden_by_manifest(tmp_path):
    provider, _, compiler, args, state = _fixture(tmp_path)
    request = AIHotReadInputV1(operation="latest")
    context = compiler.compile_aihot(**args, typed_input=request)
    reader = _Reader(_response(request))
    tool = _tool(provider, reader, _Network(), args, state)

    def denied(actor, permission):
        raise ExecutionScopeViolation("FUNCTIONAL_PERMISSION_DENIED")

    tool.require_permission = denied
    plan = context.control.plan
    batch = anyio.run(
        lambda: PlanExecutor([], tools_v2=(tool,), clock=lambda: NOW).execute_v2(
            plan, context, {plan.nodes[0].node_id: request}, args["runtime_lineage"]
        )
    )
    assert batch.status == "denied" and reader.calls == 0


def test_pre_cancelled_execution_never_calls_reader(tmp_path):
    from app.domain.agent_run.budget import ExecutionCancellation

    provider, _, compiler, args, state = _fixture(tmp_path)
    request = AIHotReadInputV1(operation="latest")
    context = compiler.compile_aihot(**args, typed_input=request)
    reader = _Reader(_response(request))
    tool = _tool(provider, reader, _Network(), args, state)
    token = ExecutionCancellation()
    token.cancel()
    plan = context.control.plan
    batch = anyio.run(
        lambda: PlanExecutor([], tools_v2=(tool,), clock=lambda: NOW).execute_v2(
            plan,
            context,
            {plan.nodes[0].node_id: request},
            args["runtime_lineage"],
            cancellation=token,
        )
    )
    assert batch.status == "cancelled" and reader.calls == 0


@pytest.mark.parametrize("score", [None, 0, 100])
def test_nullable_score_matches_pinned_upstream_schema(score):
    request = AIHotReadInputV1(operation="latest")
    data = json.loads(_response(request))
    data["items"][0]["score"] = score
    payload = decode_aihot_result(
        json.dumps(data).encode(),
        request,
        source_id="synthetic-news",
        retrieved_at=NOW,
        destination=DESTINATION,
    )
    assert len(payload.items) == 1


def test_admission_cannot_replace_the_sealed_routing_authority(tmp_path):
    provider, context, state, batch, _ = _execute(tmp_path)
    bound = context.control.binding
    directive = bound.analysis_directive.model_copy(
        update={"directive_id": "replacement-directive"}
    )
    decision = bound.analysis_directive_decision.model_copy(
        update={"directive_ref": directive.to_ref()}
    )
    replaced = bound.model_copy(
        update={"analysis_directive": directive, "analysis_directive_decision": decision}
    )
    control = context.control.model_copy(update={"binding": replaced})
    altered = context.model_copy(update={"control": control})
    from app.domain.evidence.external_news import admit_external_news

    with pytest.raises(ValueError, match="NEWS_EVIDENCE_EXECUTION_BINDING_MISMATCH"):
        admit_external_news(
            batch,
            replaced,
            context.control.plan,
            context.control.legacy_control.binding.runtime_ref,
            assessed_at=NOW,
        )
    with pytest.raises(ValueError, match="SKILL_INVOCATION_AUTHORITY_MISMATCH"):
        build_external_news_evidence(
            batch,
            altered,
            provider,
            assessed_at=NOW,
            sources=state["sources"],
            enabled=lambda: state["enabled"],
            require_permission=lambda a, p: None,
        )


def test_catalog_cannot_cross_application_or_policy_release(tmp_path):
    _, _, compiler, args, _ = _fixture(tmp_path)
    args["runtime_ref"] = args["runtime_ref"].model_copy(update={"release_id": "another-release"})
    with pytest.raises(ExecutionScopeViolation, match="SKILL_CATALOG_RELEASE_MISMATCH"):
        compiler.compile_aihot(**args, typed_input=AIHotReadInputV1(operation="latest"))


def test_published_catalog_can_preserve_a_builtin_v1_exact_pin(tmp_path):
    from dataclasses import replace
    from app.application.skills.skill_catalog_provider import get_builtin_skill_catalog_provider

    provider, _, _, _, state = _fixture(tmp_path)
    builtin = get_builtin_skill_catalog_provider()
    old = builtin.resolve_manifest(builtin.get_release().entries[0].skill_pin)
    entries = tuple(
        sorted(
            (
                *provider.release.entries,
                SkillCatalogEntryV2.from_manifest(old, required_input_names=("question",)),
            ),
            key=lambda e: e.skill_pin.skill_id,
        )
    )
    release = SkillCatalogReleaseV2.build(
        **provider.release.model_dump(exclude={"schema_version", "content_hash", "entries"}),
        entries=entries,
    )
    state["active"] = release.to_ref()
    mixed = replace(provider, release=release, manifests=(*provider.manifests, old))
    assert mixed.resolve_manifest(old.to_pin()) == old
    assert (
        mixed.resolve_manifest(old.to_pin()).to_ref().artifact_schema_version
        == "enterprise-skill-manifest.v1"
    )


def test_http_authorization_denial_keeps_policy_failure_identity():
    from app.infrastructure.aihot_http import AIHotHttpReader
    from app.domain.network_policy.errors import EgressPolicyDenied

    def denied():
        raise ExecutionScopeViolation("EXTERNAL_NEWS_SOURCE_DENIED")

    def transport(policy, url, **kwargs):
        kwargs["authorize"]()
        pytest.fail("transport continued after policy denial")

    reader = AIHotHttpReader(DESTINATION, SimpleNamespace(request_bytes=transport))
    with pytest.raises(EgressPolicyDenied, match="EXTERNAL_NEWS_SOURCE_DENIED"):
        reader.read(AIHotReadInputV1(operation="latest"), authorize=denied)


def test_successful_result_is_rechecked_after_manifest_withdrawal(tmp_path):
    provider, context, state, batch, _ = _execute(tmp_path)
    assert batch.status == "completed"
    state["revoked"].add(provider.manifests[0].reviewed_binding_ref)
    with pytest.raises(ValueError, match="SKILL_RELEASE_INACTIVE"):
        build_external_news_evidence(
            batch,
            context,
            provider,
            assessed_at=NOW,
            sources=state["sources"],
            enabled=lambda: state["enabled"],
            require_permission=lambda actor, permission: None,
        )
