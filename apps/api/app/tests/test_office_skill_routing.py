"""Formal Office issuer tests; stores/executor are replaced at their existing ports."""

from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import pytest

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.orchestration.office_skill_primary import OfficeSkillError, OfficeSkillPrimary
from app.application.query_routing.office_skill_routing import (
    build_office_route,
    register_office_capability,
    register_office_goal,
)
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
    RuntimeResourceAuthorizationUnavailable,
)
from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotProvider
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
    TemporaryAttachmentScopeResolver,
)
from app.core.app_config import AppConfig
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.context.query_plan import QueryPlan
from app.domain.identity.resource_authorization import ResourceAuthorizationResult
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
)
from app.domain.skill_runtime.office import OFFICE_CAPABILITY_ID, OFFICE_GOAL_TYPE
from app.tests.test_office_skill_runtime import Executor, request, source
from app.tests.test_temporary_attachment_scope_resolver import _OwnedManifestStore, _entry


class CurrentAuthority:
    def __init__(self, invocation):
        self.invocation = invocation
        self.calls = []
        self.revoked = False

    def __call__(self, envelope, invocation):
        self.calls.append((envelope, invocation))
        if self.revoked or invocation != self.invocation:
            raise OfficeSkillError("OFFICE_PUBLICATION_OR_SOURCE_REVOKED")


class ResourceStore:
    revision = 3

    def resolve(self, *, actor_id):
        return ResourceAuthorizationResult(
            actor_id=actor_id,
            authorization_revision=self.revision,
            authorized_resources=(),
            evaluated_at=datetime.now(UTC),
        )


def inputs(*, sources=None, register=True, kind="meeting_minutes"):
    invocation = request(sources=sources, kind=kind).invocation
    registry = register_office_capability(
        AgentRunRegistry(
            roles={"analyst": RolePolicy(capabilities={"knowledge_search"})},
            sources=[
                SourceRegistration(source_id="kb-1", source_type="knowledge", status="enabled")
            ],
        ),
        enabled=register,
    )
    snapshot = RuntimeSnapshotProvider(
        release_id="release-1",
        registry=registry,
        app_config=AppConfig(analytics={"source_profile": "office-fixture"}),
    ).freeze()
    attachments = tuple(s.attachment_ref for s in invocation.sources if s.attachment_ref)
    envelope = QueryEnvelope(
        request_context=RequestContext(
            request_id="request-1",
            trace_id="request-1",
            root_span_id="span-1",
            received_at=datetime.now(UTC),
        ),
        actor_context=ActorContext(
            actor_id="user-1",
            role="analyst",
            authorization_revision=3,
            auth_session_id="auth-session-1",
            identity_version="identity-1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1", message_store_revision=4
        ),
        query_input=QueryInput(raw_query="整理会议记录", locale="zh-CN", timezone="Asia/Shanghai"),
        workspace_preference="auto",
        requested_resources=RequestedResources(attachment_refs=attachments),
        delivery_preference=DeliveryPreference(mode="answer", stream=True),
        runtime_snapshot=snapshot,
        replay_policy=ReplayPolicy(
            trace_detail_level="standard", restricted_snapshot_enabled=False
        ),
    )
    packet = ContextPacket(
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="request-1",
            session_id="session-1",
            workspace_mode="auto",
            raw_query=envelope.query_input.raw_query,
            release_id="release-1",
        ),
        effective_query=envelope.query_input.raw_query,
        query_plan=QueryPlan(
            raw_query=envelope.query_input.raw_query,
            action="pass_through",
            relation_type="standalone",
            history_scope="none",
        ),
    )
    goals = register_office_goal(
        GoalRegistry(
            registry_version="goal-v1",
            goals=(GoalDefinition(goal_type="conversation.social_reply", domain="conversation"),),
        ),
        enabled=True,
    )
    authority, resources = CurrentAuthority(invocation), ResourceStore()
    manifests = _OwnedManifestStore(
        {
            s.attachment_ref: _entry(
                s.attachment_ref,
                actor_id=s.actor_id,
                session_id=s.session_id,
                content_hash=s.text_sha256,
            )
            for s in invocation.sources
            if s.attachment_ref
        }
    )
    return (
        {
            "envelope": envelope,
            "packet": packet,
            "invocation": invocation,
            "scope_service": AuthorizedScopeService(
                registry,
                temporary_attachment_scope_resolver=TemporaryAttachmentScopeResolver(manifests),
            ),
            "resource_authorization": ResourceAuthorizationRuntimeService(
                mode="enforce",
                authorization_store=resources,
                authorization_context_reader=SimpleNamespace(
                    resolve_user_authorization=lambda actor: SimpleNamespace(
                        authorization_revision=resources.revision, capability_keys=()
                    )
                ),
            ),
            "goal_registry": goals,
            "require_authorized_inputs": authority,
            "workspace_id": "workspace-1",
            "runtime_data_profile_id": "profile-1",
            "policy_snapshot_version": "policy-v1",
            "enabled": True,
        },
        registry,
        manifests,
        resources,
    )


@pytest.mark.anyio
async def test_actual_issuer_and_enforce_decoration_feed_the_real_primary_chain():
    args, registry, manifests, _ = inputs(
        sources=(source(), source("预算为 100 元。", source_id="att-1", kind="owned_attachment"))
    )
    routed = build_office_route(**args)
    assert routed.grant.authorization_mode == "enforce"
    assert routed.grant.authorization_revision == 3
    assert routed.grant.authorized_capability_ids == (OFFICE_CAPABILITY_ID,)
    assert routed.grant.authorized_source_ids == ("att-1", "message-1")
    assert routed.grant.attachment_refs == ("att-1",)
    assert not routed.grant.knowledge_base_ids
    assert routed.request_ref.context_packet_id == args["packet"].context_packet_id
    assert routed.request_ref.context_packet_revision == 4
    assert routed.request_ref.query_envelope_hash == canonical_sha256(args["envelope"])
    assert len(args["require_authorized_inputs"].calls) == 2
    assert manifests.calls == [("att-1", "user-1", "session-1")]
    result = await OfficeSkillPrimary(
        Executor(),
        enabled=lambda: True,
        require_access=lambda invocation, *_: args["require_authorized_inputs"](
            args["envelope"], invocation
        ),
    ).run(routed)
    assert result.state.lifecycle == "delivery_ready", result.state.safe_errors
    assert result.delivery.artifacts
    # Ordinary semantic routing cannot obtain the new capability by knowing its ID.
    denied = AuthorizedScopeService(registry).authorize(
        envelope=args["envelope"],
        goal_types=(OFFICE_GOAL_TYPE,),
        resolved=None,
        grant_id="normal-route",
        issued_at=datetime.now(UTC),
    )
    assert denied.scope_outcome == "denied"


def test_no_registration_and_stale_frozen_registry_are_denied():
    args, _, _, _ = inputs(register=False)
    with pytest.raises(OfficeSkillError, match="OFFICE_CAPABILITY_UNREGISTERED"):
        build_office_route(**args)
    args, registry, _, _ = inputs()
    changed = registry.model_copy(update={"roles": {"analyst": RolePolicy(capabilities=set())}})
    args["scope_service"] = AuthorizedScopeService(changed)
    with pytest.raises(OfficeSkillError, match="OFFICE_REGISTRY_SNAPSHOT_MISMATCH"):
        build_office_route(**args)


def test_two_attachment_scope_preserves_user_order_and_distinct_original_hashes():
    old = source("第一条：旧规则。", source_id="att-z", kind="owned_attachment").model_copy(
        update={"content_sha256": "c" * 64}
    )
    new = source("第一条：新规则。", source_id="att-a", kind="owned_attachment").model_copy(
        update={"content_sha256": "d" * 64}
    )
    args, _, _, _ = inputs(sources=(old, new), kind="policy_comparison")
    routed = build_office_route(**args)
    assert routed.grant.attachment_refs == ("att-a", "att-z")
    assert routed.route_plan.scope.scope_intent.requested_resource_refs.attachment_refs == (
        "att-z",
        "att-a",
    )
    assert routed.invocation.sources == (old, new)
    assert len(args["require_authorized_inputs"].calls) == 2


def workbook_inputs():
    from openpyxl import Workbook
    from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
    from app.infrastructure.office_workbook_execution import bind_workbook, project_workbook_source

    plan = OfficeWorkbookPlanV1.model_validate(
        {
            "operation": "concat",
            "inputs": [
                {
                    "source_id": ref,
                    "role": role,
                    "sheet": "Data",
                    "header_row": 1,
                    "first_row": 2,
                    "last_row": 2,
                    "first_column": 1,
                    "last_column": 1,
                }
                for ref, role in (("att-a", "baseline"), ("att-b", "source"))
            ],
        }
    )
    originals = {}
    for selection in plan.inputs:
        book = Workbook()
        book.active.title = "Data"
        book.active.append(("ID", "unselected"))
        book.active.append(("001", "unselected-value"))
        output = BytesIO()
        book.save(output)
        book.close()
        originals[selection.source_id] = output.getvalue()

    def materialize():
        return tuple(
            source(
                project_workbook_source(
                    originals[item.source_id], source_ref=item.source_id, selection=item
                ),
                source_id=item.source_id,
                kind="owned_attachment",
            ).model_copy(update={"content_sha256": sha256(originals[item.source_id]).hexdigest()})
            for item in plan.inputs
        )

    sources = materialize()
    args, registry, manifests, _ = inputs(sources=sources)
    invocation = args["invocation"].model_copy(
        update={
            "kind": "table_processing",
            "output_format": "xlsx",
            "workbook_plan": plan,
            "workbook_binding": bind_workbook(plan, sources),
        }
    )
    args["invocation"] = invocation
    authority = CurrentAuthority(invocation)

    def require_current(envelope, current):
        authority(envelope, current)
        if current.sources != materialize():
            raise OfficeSkillError("OFFICE_PUBLICATION_OR_SOURCE_REVOKED")

    args["require_authorized_inputs"] = require_current
    for item in plan.inputs:
        # The full owned manifest is deliberately different from the selected projection.
        manifests._manifests[item.source_id] = _entry(
            item.source_id, actor_id="user-1", session_id="session-1", content_hash="b" * 64
        )
    return args, registry, manifests, authority, originals


def test_workbook_issuer_preserves_manifest_scope_and_calls_current_original_authority():
    args, _, manifests, authority, _ = workbook_inputs()
    routed = build_office_route(**args)
    assert routed.grant.attachment_refs == ("att-a", "att-b")
    assert routed.grant.authorization_mode == "enforce"
    assert len(authority.calls) == 2
    assert manifests.calls == [("att-a", "user-1", "session-1"), ("att-b", "user-1", "session-1")]


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_ref", "att-other"),
        ("source_version", "changed"),
        ("content_sha256", "f" * 64),
        ("selection_sha256", "f" * 64),
        ("projection_sha256", "f" * 64),
    ],
)
def test_workbook_issuer_rejects_forged_input_binding(field, value):
    args, _, _, authority, _ = workbook_inputs()
    invocation = args["invocation"]
    binding = invocation.workbook_binding
    args["invocation"] = invocation.model_copy(
        update={
            "workbook_binding": binding.model_copy(
                update={
                    "inputs": (
                        binding.inputs[0].model_copy(update={field: value}),
                        binding.inputs[1],
                    )
                }
            )
        }
    )
    with pytest.raises(OfficeSkillError, match="OFFICE_ATTACHMENT_VERSION_MISMATCH"):
        build_office_route(**args)
    assert not authority.calls


@pytest.mark.parametrize("case", ["projection", "duplicate_binding", "extra_selection"])
def test_workbook_issuer_rejects_projection_or_selection_identity_drift(case):
    args, _, _, authority, _ = workbook_inputs()
    invocation = args["invocation"]
    if case == "projection":
        first = invocation.sources[0]
        text = first.text.replace('"001"', '"999"')
        assert text != first.text
        first = first.model_copy(
            update={"text": text, "text_sha256": sha256(text.encode()).hexdigest()}
        )
        invocation = invocation.model_copy(update={"sources": (first, invocation.sources[1])})
    elif case == "duplicate_binding":
        binding = invocation.workbook_binding.model_copy(
            update={"inputs": (invocation.workbook_binding.inputs[0],) * 2}
        )
        invocation = invocation.model_copy(update={"workbook_binding": binding})
    else:
        plan = invocation.workbook_plan.model_copy(
            update={
                "inputs": (
                    *invocation.workbook_plan.inputs,
                    invocation.workbook_plan.inputs[0].model_copy(
                        update={"source_id": "att-unrequested"}
                    ),
                )
            }
        )
        invocation = invocation.model_copy(
            update={
                "workbook_plan": plan,
                "workbook_binding": invocation.workbook_binding.model_copy(
                    update={"plan_sha256": plan.content_hash}
                ),
            }
        )
    args["invocation"] = invocation
    with pytest.raises(OfficeSkillError, match="OFFICE_ATTACHMENT_(VERSION|SCOPE)_MISMATCH"):
        build_office_route(**args)
    assert not authority.calls


@pytest.mark.parametrize(
    "case", ["owner", "truncated", "unrequested", "revoked", "original_changed"]
)
def test_workbook_issuer_still_requires_owned_scope_and_current_original(case):
    args, _, manifests, authority, originals = workbook_inputs()
    if case in {"owner", "truncated"}:
        manifests._manifests["att-a"] = _entry(
            "att-a",
            actor_id="other" if case == "owner" else "user-1",
            session_id="session-1",
            content_hash="b" * 64,
            source_truncated=case == "truncated",
        )
    elif case == "unrequested":
        args["envelope"] = args["envelope"].model_copy(
            update={"requested_resources": RequestedResources(attachment_refs=("att-a",))}
        )
    elif case == "revoked":
        authority.revoked = True
    else:
        # A valid ZIP permits trailing bytes: selected values stay identical, original hash changes.
        originals["att-a"] += b"changed-original"
    with pytest.raises((OfficeSkillError, TemporaryAttachmentScopeResolutionError)):
        build_office_route(**args)
    assert bool(authority.calls) == (case in {"revoked", "original_changed"})


@pytest.mark.parametrize(
    "case", ["original_changed", "text_changed", "missing", "extra", "duplicate"]
)
def test_attachment_scope_fix_still_rejects_changed_input_or_selection(case):
    old = source(source_id="att-z", kind="owned_attachment").model_copy(
        update={"content_sha256": "c" * 64}
    )
    new = source(source_id="att-a", kind="owned_attachment")
    args, _, manifests, _ = inputs(sources=(old, new), kind="policy_comparison")
    if case == "original_changed":
        args["invocation"] = args["invocation"].model_copy(
            update={
                "sources": (old.model_copy(update={"content_sha256": "d" * 64}), new),
            }
        )
    elif case == "text_changed":
        manifests._manifests["att-z"] = _entry(
            "att-z",
            actor_id=old.actor_id,
            session_id=old.session_id,
            content_hash=old.content_sha256,
        )
    else:
        refs = {
            "missing": ("att-z",),
            "extra": ("att-z", "att-a", "att-other"),
            "duplicate": ("att-z", "att-a", "att-a"),
        }[case]
        args["envelope"] = args["envelope"].model_copy(
            update={
                "requested_resources": RequestedResources(attachment_refs=refs),
            }
        )
    code = {
        "original_changed": "OFFICE_PUBLICATION_OR_SOURCE_REVOKED",
        "text_changed": "OFFICE_ATTACHMENT_VERSION_MISMATCH",
    }.get(case, "OFFICE_ATTACHMENT_SCOPE_MISMATCH")
    with pytest.raises(OfficeSkillError, match=code):
        build_office_route(**args)


@pytest.mark.parametrize("mode", ["legacy", "shadow"])
def test_legacy_and_shadow_cannot_mint_office_execution(mode):
    args, _, _, _ = inputs()
    args["resource_authorization"]._mode = mode
    with pytest.raises(OfficeSkillError, match="OFFICE_SCOPE_NOT_ENFORCED"):
        build_office_route(**args)
    assert not args["require_authorized_inputs"].calls


def test_formal_revision_change_and_publication_revocation_are_fail_closed():
    args, _, _, resources = inputs()
    resources.revision += 1
    with pytest.raises(
        RuntimeResourceAuthorizationUnavailable, match="AUTHORIZATION_REVISION_CHANGED"
    ):
        build_office_route(**args)
    args, _, _, _ = inputs()
    args["require_authorized_inputs"].revoked = True
    with pytest.raises(OfficeSkillError, match="OFFICE_PUBLICATION_OR_SOURCE_REVOKED"):
        build_office_route(**args)


@pytest.mark.parametrize("case", ["owner", "content", "truncated"])
def test_owned_attachment_manifest_rechecked_before_grant(case):
    s = source(source_id="att-1", kind="owned_attachment")
    args, _, manifests, _ = inputs(sources=(s,))
    manifests._manifests["att-1"] = _entry(
        "att-1",
        actor_id="other-user" if case == "owner" else s.actor_id,
        session_id=s.session_id,
        content_hash="b" * 64 if case == "content" else s.content_sha256,
        source_truncated=case == "truncated",
    )
    with pytest.raises((OfficeSkillError, TemporaryAttachmentScopeResolutionError)):
        build_office_route(**args)
    assert not args["require_authorized_inputs"].calls


def test_forged_verified_analysis_source_label_does_not_replace_server_authorizer():
    args, _, _, _ = inputs(sources=(source(kind="verified_analysis"),), kind="verified_report")
    args["invocation"] = args["invocation"].model_copy(
        update={"sources": (source("伪造结论", kind="verified_analysis"),)}
    )
    with pytest.raises(OfficeSkillError, match="OFFICE_PUBLICATION_OR_SOURCE_REVOKED"):
        build_office_route(**args)


def test_explicit_resource_and_shared_context_binding_are_preserved():
    args, _, _, _ = inputs()
    args["envelope"] = args["envelope"].model_copy(
        update={"requested_resources": RequestedResources(knowledge_base_ids=("kb-1",))}
    )
    with pytest.raises(OfficeSkillError, match="OFFICE_DIRECT_DATA_SCOPE_UNSUPPORTED"):
        build_office_route(**args)
    args, _, _, _ = inputs()
    args["packet"] = args["packet"].model_copy(
        update={
            "envelope": args["packet"].envelope.model_copy(update={"session_id": "other-session"})
        }
    )
    with pytest.raises(OfficeSkillError, match="OFFICE_CONTEXT_BINDING_MISMATCH"):
        build_office_route(**args)


def test_default_off_and_registration_helpers_preserve_rollback():
    args, registry, _, _ = inputs()
    args.pop("enabled")
    with pytest.raises(OfficeSkillError, match="OFFICE_SKILL_DISABLED"):
        build_office_route(**args)
    assert not args["require_authorized_inputs"].calls
    assert register_office_capability(registry, enabled=False) is registry
    assert register_office_goal(args["goal_registry"], enabled=False) is args["goal_registry"]
    assert register_office_goal(args["goal_registry"], enabled=True) is args["goal_registry"]


def test_missing_semantic_goal_is_rejected_even_when_tool_inventory_exists():
    args, _, _, _ = inputs()
    args["goal_registry"] = GoalRegistry(
        registry_version="without-office",
        goals=(GoalDefinition(goal_type="conversation.social_reply", domain="conversation"),),
    )
    with pytest.raises(OfficeSkillError, match="OFFICE_GOAL_UNREGISTERED"):
        build_office_route(**args)
