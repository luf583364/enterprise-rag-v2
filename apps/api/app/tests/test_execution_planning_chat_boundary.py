"""The existing API composition gates planning without changing ordinary model calls."""

from types import SimpleNamespace

import pytest

from app.api import chat_model_runtime as api
from app.application.access.network_policy_service import NetworkPolicyError
from app.domain.context.session_store import SessionNotFound
from app.schemas.chat import ChatRequest
from app.tests.test_execution_planning_model_sources import _call, _scope
from app.tests.test_synthetic_planning_producer import _harness, _request


def _prepare(monkeypatch, *, enabled):
    h = _harness(monkeypatch)
    scope = _scope(h)
    context = scope.context
    holder, guard_calls = {}, []
    flags = SimpleNamespace(
        dynamic_analysis_execution_v1=enabled,
        analytics_summary_egress_v1=False,
        lf_order_grade_detail_v1=False,
    )
    registry = SimpleNamespace(sources=(), binding_version=context.source_binding_version)
    container = SimpleNamespace(
        scope_registry_provider=SimpleNamespace(snapshot=lambda _: registry),
        data_query_model_access=lambda envelope, metrics, *, stage: guard_calls.append(
            (metrics, stage)
        ),
    )
    envelope = SimpleNamespace(
        network_context=context,
        workspace_preference="business",
        actor_context=SimpleNamespace(
            actor_id=context.actor_id,
            role="admin",
            authorization_revision=context.authorization_revision,
            auth_session_id=context.auth_session_id,
            identity_version=1,
            primary_department_id=None,
        ),
        requested_resources=SimpleNamespace(
            attachment_refs=(),
            selection_mode="all",
            knowledge_base_ids=(),
            document_ids=(),
        ),
    )
    snapshot = SimpleNamespace(policy_bindings=lambda *_: ())
    network = SimpleNamespace(
        models=SimpleNamespace(load=lambda _: snapshot),
        current_actor=lambda _: None,
        store=SimpleNamespace(record_turn_admission=lambda *_args, **_kwargs: None),
    )
    original_model_sources = object()

    def sources(*_args, **kwargs):
        holder["contains"] = kwargs["original_scope_contains"]
        return SimpleNamespace()

    monkeypatch.setattr(api, "build_network_source_service", sources)
    monkeypatch.setattr(
        api, "_source_binding_version", lambda _provider, value: value.binding_version
    )
    monkeypatch.setattr(api, "canonical_sha256", lambda _: "a" * 64)
    monkeypatch.setattr(
        api,
        "ChatModelSources",
        lambda *_args, **_kwargs: SimpleNamespace(
            user_source=scope.for_model("analysis_planning").input_sources[0]
            if api.current_execution_planning_scope()
            else _public_source(),
            for_model=lambda *_: original_model_sources,
        ),
    )
    monkeypatch.setattr(
        api,
        "ModelRequestRuntime",
        lambda *_args, **_kwargs: SimpleNamespace(trusted_sources=_args[4]),
    )
    sessions = SimpleNamespace(current_revision=lambda _: 1)
    prepared = SimpleNamespace(request=ChatRequest(message="Synthetic planning request"))
    runtime, _ = api.prepare_chat_models(
        container,
        SimpleNamespace(flags=flags),
        envelope,
        prepared,
        network,
        sessions,
    )
    return SimpleNamespace(
        h=h,
        scope=scope,
        request=_request(h),
        runtime=runtime,
        contains=holder["contains"],
        registry=registry,
        container=container,
        sessions=sessions,
        guard_calls=guard_calls,
        original=original_model_sources,
    )


def _public_source():
    from app.domain.network_policy.contracts import SourceVersionRefV1

    return SourceVersionRefV1(
        kind="conversation_turn", source_id="user", version="v1", content_hash="b" * 64
    )


@pytest.mark.parametrize("enabled", [False, True])
def test_ordinary_model_sources_keep_the_previous_path(monkeypatch, enabled):
    h = _prepare(monkeypatch, enabled=enabled)
    assert h.runtime.trusted_sources("answer", None) is h.original
    assert h.runtime.trusted_sources("query_understanding", None) is h.original
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        h.runtime.trusted_sources("analysis_planning", None)


@pytest.mark.parametrize("enabled", [False, True])
def test_flag_guards_both_the_trusted_source_and_current_authorization_boundary(
    monkeypatch, enabled
):
    h = _prepare(monkeypatch, enabled=enabled)
    prompt = h.scope.build_prompt(h.request)
    with h.scope.model_sources(h.request, prompt):
        call = _call(h.scope, prompt)
        source = call.input_sources[0]
        if enabled:
            assert h.runtime.trusted_sources("analysis_planning", None) == h.scope.for_model(
                "analysis_planning"
            )
            assert h.contains(call, source, None)
            assert h.guard_calls == [(h.scope.metric_ids, "analysis_planning_egress")]
        else:
            with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
                h.runtime.trusted_sources("analysis_planning", None)
            assert not h.contains(call, source, None)
            assert not h.guard_calls


@pytest.mark.parametrize("change", ["permission", "binding", "missing_guard", "prompt"])
def test_each_call_rechecks_the_current_rule_and_original_scope(monkeypatch, change):
    h = _prepare(monkeypatch, enabled=True)
    prompt = h.scope.build_prompt(h.request)
    with h.scope.model_sources(h.request, prompt):
        call = _call(h.scope, prompt)
        if change == "permission":

            def deny(*_args, **_kwargs):
                raise PermissionError("revoked")

            h.container.data_query_model_access = deny
        elif change == "binding":
            h.registry.binding_version = "changed"
        elif change == "missing_guard":
            h.container.data_query_model_access = None
        else:
            from pydantic import SecretStr

            call = call.model_copy(update={"input_text": SecretStr("unapproved input")})
        if change == "missing_guard":
            assert not h.contains(call, call.input_sources[0], None)
        else:
            with pytest.raises(NetworkPolicyError):
                h.contains(call, call.input_sources[0], None)


def test_deleted_owned_session_refuses_planning_sources_and_egress(monkeypatch):
    h = _prepare(monkeypatch, enabled=True)
    prompt = h.scope.build_prompt(h.request)
    with h.scope.model_sources(h.request, prompt):
        call = _call(h.scope, prompt)

        def missing(_):
            raise SessionNotFound("deleted")

        h.sessions.current_revision = missing
        with pytest.raises(NetworkPolicyError, match="source_not_readable"):
            h.runtime.trusted_sources("analysis_planning", None)
        with pytest.raises(NetworkPolicyError, match="source_not_readable"):
            h.contains(call, call.input_sources[0], None)
        assert not h.guard_calls
