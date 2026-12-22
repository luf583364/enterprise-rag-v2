"""Isolated routing, runtime, policy and evidence checks. No business data or external services."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import yaml
from pydantic import ValidationError

from app.application.access.material_access import CurrentMaterialAccess
from app.application.conversation.chat_service import chat_response_from_stream, run_chat_stream
from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.application.execution.material_lookup import MaterialLookupTool
from app.application.orchestration.material_lookup import MaterialLookupRuntime
from app.application.orchestration.supervisor_task_plan import (
    SupervisorTaskPlanV1,
    prepare_supervisor_plan,
)
from app.application.query_routing.material_lookup import route_material
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.application.query_routing.route_plan_service import RoutePlanningResult, RoutePlanService
from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import application_config_surfaces
from app.domain.agent_run.material_lookup import (
    BASES,
    METRICS,
    CatalogVersion,
    MaterialFailure,
    MaterialReceipt,
    MaterialScope,
)
from app.domain.identity.models import UserStatus
from app.domain.query_routing.query_envelope import RequestedResources
from app.schemas.chat import ChatRequest
from app.tests.test_route_plan_cutover import _enable_shared_context
from app.tests.test_route_plan_fixtures import _env, _packet


def context(text):
    request = ChatRequest(message=text, session_id="session-1", workspace_mode="knowledge")
    actor = SimpleNamespace(
        user_id="actor-1",
        role=SimpleNamespace(value="analyst"),
        session_id="auth-1",
        department=None,
        primary_department_id=None,
    )
    return QueryEnvelopeService().build(
        LegacyChatIngressAdapter().to_ingress(request),
        principal=actor,
        request_id="req-1",
        session_revisions=SimpleNamespace(current_revision=lambda _: 0),
        runtime_snapshot=_env("req-1").runtime_snapshot,
        root_span_id="root-1",
        restricted_snapshot_enabled=False,
    )


def routing(old=None):
    return RoutePlanService(
        goal_routing=old,
        validator=None,
        clarification=None,
        pending_enabled=False,
        clock=lambda: datetime.now(UTC),
    )


def packet(text):
    p = _packet(text, "req-1")
    return p.model_copy(
        update={"envelope": p.envelope.model_copy(update={"workspace_mode": "knowledge"})}
    )


def test_flags():
    root = Path(__file__).resolve().parents[4]
    assert FeatureFlags.model_fields["material_lookup_v1"].default is False
    assert (
        "FF_V2_MATERIAL_LOOKUP_V1=false" in (root / ".env.example").read_text("utf8").splitlines()
    )
    for path in application_config_surfaces(root):
        flags = yaml.safe_load(path.read_text("utf8"))["feature_flags"]
        assert flags["material_lookup_v1"] is False
    with pytest.raises(ValidationError, match="material lookup"):
        FeatureFlags(
            _env_file=None, material_lookup_v1=True, resource_authorization_runtime_mode="legacy"
        )
    assert "material" not in RoutePlanningResult(status="failed").model_dump(mode="json")


@pytest.mark.parametrize(
    "text",
    [
        "查询RD12345678订单",
        "MT12销售额",
        "T30H的熔指和上月销量",
        "根据附件查询MT12的物性",
        "对比A123和B234",
        "这个牌号呢",
        "透明容器，雾度小于12%，不要宁波",
        "熔指至少10MPa",
        "统计各月销量",
        "推荐供应商",
        "发货单号是多少",
    ],
)
def test_original_routing(text):
    assert route_material(context(text), packet(text)) is None


def test_rollback_and_resource_boundaries():
    text = "MT12的熔指是多少？"
    env = context(text)

    class Original(Exception):
        pass

    def original(**kwargs):
        raise Original

    old = SimpleNamespace(route=original)
    with pytest.raises(Original):
        routing(old).plan(envelope=env, packet=packet(text))
    for change in (
        dict(requested_resources=RequestedResources(attachment_refs=("doc",))),
        dict(requested_resources=RequestedResources(knowledge_base_ids=("kb",))),
        dict(workspace_preference="business"),
    ):
        with pytest.raises(Original):
            routing(old).plan(
                envelope=env.model_copy(update=change),
                packet=packet(text),
                material_lookup_available=True,
            )
    plan = routing(old).plan(envelope=env, packet=packet(text), material_lookup_available=True)
    assert plan.material.fields == ("mfr",)
    assert plan.material.operation == "detail"


class Caller:
    scope = MaterialScope(
        scope_ref="c" * 64,
        resource_id="pp",
        binding_hash="b" * 64,
        fields=tuple(METRICS),
        bases=BASES,
    )

    def __init__(self, rows=(("PPR-MT12", "宁波二期"),), mutation=None):
        self.rows, self.mutation, self.calls, self.binds = rows, mutation, [], 0

    def bind(self, env):
        self.binds += 1
        return self

    async def catalog(self, request_id, trace_id):
        self.calls.append("catalog")
        return CatalogVersion(release_id="a" * 64, rules_version="pp1")

    async def query(self, selection, request_id, trace_id):
        self.calls.append(selection.operation)
        records, sources = [], []
        for n, (grade, base) in enumerate(self.rows):
            ref = f"ref-{n}"
            metrics = [
                dict(
                    key=k,
                    op="=",
                    value=v,
                    unit=METRICS[k][1],
                    method=METRICS[k][2],
                    condition=None,
                    source_ref=ref,
                )
                for k, v in [("mfr", "12"), ("haze", "11.5")]
                if k in selection.fields
            ]
            records.append(
                dict(
                    record_id=f"row-{n}",
                    grade=grade,
                    base=base,
                    uses=("透明容器",),
                    source_ref=ref,
                    metrics=metrics,
                )
            )
            sources.append(dict(ref=ref, document_version="doc-1", page=46 + n, title="PP 手册"))
        if selection.record_ids:
            records = [
                next(r for r in records if r["record_id"] == rid) for rid in selection.record_ids
            ]
        response = dict(
            request_id=request_id,
            receipt_id=uuid4().hex,
            scope_ref=self.scope.scope_ref,
            release_id=selection.release_id,
            rules_version=selection.rules_version,
            selection=selection,
            items=records,
            sources=sources,
            total=len(records),
            next_cursor=None,
            status="ok" if records else "empty",
        )
        if self.mutation:
            self.mutation(response)
        return MaterialReceipt.model_validate(response)


async def chat(text, access, supervisor=False, sink=None):
    request = ChatRequest(message=text, session_id="session-1", workspace_mode="knowledge")
    env = context(text)
    kwargs = dict(
        route_plan_service=routing(),
        query_envelope=env,
        material_lookup_runtime=MaterialLookupRuntime(MaterialLookupTool(access)),
        observability_sink=sink,
    )
    if supervisor:
        plan = await prepare_supervisor_plan(
            request, envelope=env, legacy=run_chat_stream, kwargs=kwargs, check=lambda: None
        )
        assert plan.planning.material and not access.calls
        kwargs.update(
            supervisor_plan=SupervisorTaskPlanV1.model_validate_json(plan.model_dump_json()),
            supervisor_plan_check=lambda: None,
        )
    return await chat_response_from_stream(run_chat_stream(request, **kwargs))


@pytest.mark.parametrize("supervisor", [False, True])
def test_chat(monkeypatch, supervisor):
    _enable_shared_context(monkeypatch)
    caller = Caller()
    records = []
    from app.application.conversation.chat_service import NullSink

    sink = NullSink()
    monkeypatch.setattr(sink, "record_query", records.append)
    response = asyncio.run(chat("MT12的熔指是多少？", caller, supervisor, sink))
    assert response.route == "db" and caller.calls == ["catalog", "search", "detail"]
    assert "12 g/10min" in response.answer and "雾度" not in response.answer
    assert response.citations[0].page == 46 and "ref-0" not in response.model_dump_json()
    assert records[0].query_type == "material.lookup" and records[0].execution_invoked


def test_compare_and_ambiguity(monkeypatch):
    _enable_shared_context(monkeypatch)
    compare = Caller((("M151H", "张家港"), ("T30H", "张家港")))
    response = asyncio.run(chat("对比T30H和M151H的物性", compare))
    assert compare.calls == ["catalog", "search", "compare"]
    assert response.table["rows"][0][1] == "T30H"
    assert response.citations[0].page == 47
    twins = Caller((("PPH-T03", "茂名"), ("PPH-T03", "宁波二期")))
    ambiguous = asyncio.run(chat("T03的物性表", twins))
    assert "请指定基地" in ambiguous.answer and "g/10min" not in ambiguous.answer
    assert twins.calls == ["catalog", "search"]
    by_base = asyncio.run(chat("对比茂名T03和宁波二期T03的物性", twins))
    assert [row[0] for row in by_base.table["rows"]] == ["茂名", "宁波二期"]
    missing = asyncio.run(chat("对比MT12和T30H的物性", Caller()))
    assert "无法完成" in missing.answer and not missing.citations


def test_search_empty_and_timeout(monkeypatch):
    _enable_shared_context(monkeypatch)
    text = "透明容器，熔指至少10，雾度不超过12%，不要茂名"
    assert "11.5 %" in asyncio.run(chat(text, Caller())).answer
    assert "没有符合" in asyncio.run(chat(text, Caller(()))).answer

    def timeout(_):
        raise TimeoutError

    failure = asyncio.run(chat(text, Caller(mutation=timeout)))
    assert "超时" in failure.answer and not failure.citations


@pytest.mark.parametrize(
    "mutation",
    [
        lambda r: r.update(scope_ref="d" * 64),
        lambda r: r.update(request_id="forged"),
        lambda r: r.update(release_id="0" * 64),
        lambda r: r.update(sources=[]),
        lambda r: r.update(total=3),
        lambda r: r.update(next_cursor="another"),
        lambda r: r["items"][0]["metrics"][0].update(value="9"),
        lambda r: r["items"][0]["metrics"][0].update(unit="MPa"),
        lambda r: r["items"][0]["metrics"][0].update(source_ref="unknown"),
        lambda r: r.update(selection=r["selection"].model_copy(update={"limit": 2})),
    ],
)
def test_failed_receipt_never_delivered(monkeypatch, mutation):
    _enable_shared_context(monkeypatch)
    response = asyncio.run(chat("熔指至少10", Caller(mutation=mutation)))
    assert response.route == "clarify" and not response.citations and "MT12" not in response.answer


def authorized_access(env, connect):
    user = SimpleNamespace(
        actor_id="actor-1",
        authorization_revision=0,
        user_status=UserStatus.ACTIVE,
        capability_keys={"knowledge.query.execute"},
    )
    session = SimpleNamespace(
        session_id="auth-1",
        user_id=user.actor_id,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        revoked_at=None,
    )
    source = SimpleNamespace(
        source_type="knowledge",
        status="enabled",
        knowledge_base_ids={"pp"},
        capability_ids=lambda: {"knowledge_text_search"},
    )
    return CurrentMaterialAccess(
        SimpleNamespace(get_session=lambda _: session, get_primary_department=lambda _: None),
        SimpleNamespace(resolve_actor=lambda _: user),
        SimpleNamespace(snapshot=lambda _: SimpleNamespace(sources=[source])),
        SimpleNamespace(freeze=lambda _: env.runtime_snapshot),
        connect,
    )


def test_permissions(monkeypatch):
    _enable_shared_context(monkeypatch)
    text = "MT12的物性表"
    env = context(text)
    caller = Caller()
    access = authorized_access(env, lambda _: caller)
    source = access.registry.snapshot(None).sources[0]
    source.knowledge_base_ids.clear()
    assert "授权" in asyncio.run(chat(text, access)).answer and not caller.calls
    source.knowledge_base_ids.add("pp")
    caller.mutation = lambda _: source.knowledge_base_ids.clear()
    assert "授权" in asyncio.run(chat(text, access)).answer
    assert caller.calls == ["catalog", "search"]


def test_missing_config_and_wrong_profile(tmp_path):
    from app.infrastructure.db.material_provider import connect_materials

    env = context("MT12的物性")
    with pytest.raises(MaterialFailure):
        connect_materials(None, env)
    config = tmp_path / "settings.json"
    config.write_text(json.dumps(dict(resource_id="pp", data_profile_version="other", clients=[])))
    with pytest.raises(MaterialFailure):
        connect_materials(config, env)


def test_limited_field_selection_and_search_constraints(monkeypatch):
    _enable_shared_context(monkeypatch)
    caller = Caller()
    caller.scope = caller.scope.model_copy(update={"fields": ("mfr",)})
    result = asyncio.run(chat("MT12的物性表", caller))
    assert "12 g/10min" in result.answer and "雾度" not in result.answer
    caller.calls.clear()
    assert "授权" in asyncio.run(chat("雾度不超过10%", caller)).answer
    assert not caller.calls
    assert "授权" in asyncio.run(chat("MT12的雾度", caller)).answer
    assert not caller.calls
