"""Office source closure uses real egress policy/grants with synthetic transport."""

from dataclasses import replace
from hashlib import sha256

import pytest

from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.model_access.model_request_runtime import ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError
from app.domain.network_policy.contracts import TurnAdmissionV1, EgressGrantStatusWriteV1
from app.domain.retrieval.evidence import EvidencePack
from app.domain.skill_runtime.office import OfficeSourceV1
from app.schemas.chat import OfficeSkillSelectionV1
from app.tests.test_chat_model_sources import (
    chat as shared_chat,
    sources as shared_sources,
    configured as shared_configured,
    harness as shared_harness,
    collector,
    complete,
    document_pack,
    metrics,
)
from app.tests.test_model_access_generator import FakeClient, full_reply
from app.tests.test_network_source_service import _grant, _meta
from app.tests.test_office_skill_runtime import request as office_request
from app.tests.test_temporary_attachment_scope_resolver import _entry

chat, sources, configured, harness = shared_chat, shared_sources, shared_configured, shared_harness


def office_sources(h, *, prepared=None, attachments=(), reference=None):
    prepared = prepared or h.prepared
    request = prepared.request.model_copy(
        update={
            "skill_selection": OfficeSkillSelectionV1(pin=office_request().invocation.pin),
            "attachment_refs": [item.attachment_ref for item in attachments],
            "requested_analysis_output_ref": reference,
        }
    )
    return ChatModelSources(
        h.context,
        replace(prepared, request=request),
        h.sources,
        require_owned=h.owned,
        attachments=attachments,
    )


def test_office_current_only_closure_never_selects_or_inherits_old_history(chat):
    first = collector(chat)
    first.for_model("answer", document_pack(chat))
    prepared = complete(chat, first)
    current = office_sources(chat, prepared=prepared)
    selected = current.for_model("answer", None)
    assert current.safe_history == [] and selected.input_sources == (current.user_source,)
    assert not selected.document_lineages

    class ForbiddenHistory:
        def requires_history(self, *_):
            raise AssertionError("Office must not call an LLM for history selection")

    assert current.select_history(ForbiddenHistory()) == []
    current.observe_bundle(metrics())
    assert current.observed == selected
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        current.for_model("query_rewrite", None)


@pytest.mark.parametrize("revoke", ["grant", "recipient"])
def test_office_requires_all_attachment_bindings_and_original_parent_grant_each_round(chat, revoke):
    h = chat
    bindings = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.context.conversation_session_id,
        attachment_refs=("att-1",),
    ).manifest_bindings
    current = office_sources(h, attachments=bindings)
    selected = current.for_model("answer", None)
    assert selected.attachment_bindings == bindings
    assert len(selected.input_sources) == 3
    original = next(item for item in selected.input_sources if item.source_id == "original:att-1")
    h.network_store.record_turn_admission(
        h.network_scope,
        TurnAdmissionV1(
            source=current.user_source,
            request_id=h.context.request_id,
            session_id=h.context.conversation_session_id,
            network_binding_revision=h.context.network_binding_revision,
            recipient_set_hash=h.context.recipient_set_hash,
            purposes=("answer",),
        ),
        actor_id=h.actor.actor_id,
        request_id=h.context.request_id,
        trace_id=h.context.trace_id,
    )
    client = FakeClient(full_reply())
    runtime = ModelRequestRuntime(
        h.context, h.models, h.network, h.sources, current.for_model, client
    )
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        runtime.resolve("answer", None).generate("synthetic first prompt", EvidencePack(query="q"))
    assert client.calls == []
    grant = h.sources.create_grant(h.network_scope, _grant(h, original), **_meta(h))
    assert runtime.resolve("answer", None).generate(
        "synthetic first prompt", EvidencePack(query="q")
    )
    if revoke == "grant":
        h.sources.set_grant_status(
            h.network_scope,
            grant.grant_id,
            EgressGrantStatusWriteV1(expected_revision=grant.revision, status="REVOKED"),
            **_meta(h),
        )
    else:
        h.models.destinations = tuple(
            item.model_copy(update={"destination_revision": item.destination_revision + 1})
            for item in h.models.destinations
        )
    with pytest.raises(NetworkPolicyError):
        runtime.resolve("answer", None).generate(
            "synthetic tool result and next prompt", EvidencePack(query="q")
        )
    assert len(client.calls) == 1


def test_office_analysis_is_not_reclassified_as_user_text(chat):
    with pytest.raises(NetworkPolicyError, match="skill_analysis_egress_unavailable"):
        office_sources(chat, reference=object())


@pytest.mark.parametrize("with_attachment", [False, True])
def test_office_invocation_must_equal_current_owned_input(chat, with_attachment):
    attachments = ()
    file_sources = ()
    if with_attachment:
        text = "Authorized file content"
        digest = sha256(text.encode()).hexdigest()
        (binding,) = chat.attachments.resolve(
            actor_id=chat.actor.actor_id,
            session_id=chat.context.conversation_session_id,
            attachment_refs=("att-1",),
        ).manifest_bindings
        attachments = (binding.model_copy(update={"content_hash": digest}),)
        file_sources = (
            OfficeSourceV1(
                source_id="att-1",
                source_kind="owned_attachment",
                source_version="v1",
                content_sha256=sha256(b"x").hexdigest(),
                text=text,
                text_sha256=digest,
                actor_id=chat.actor.actor_id,
                session_id=chat.context.conversation_session_id,
                locator="attachment:att-1",
                attachment_ref="att-1",
            ),
        )
    current = office_sources(chat, attachments=attachments)
    text = chat.prepared.request.message
    source = OfficeSourceV1(
        source_id="current",
        source_kind="owned_text",
        source_version="v1",
        content_sha256=sha256(text.encode()).hexdigest(),
        text=text,
        text_sha256=sha256(text.encode()).hexdigest(),
        actor_id=chat.actor.actor_id,
        session_id=chat.context.conversation_session_id,
        locator="input",
    )
    invocation = office_request(sources=(*file_sources, source)).invocation
    current.require_office_inputs(invocation)
    changed = source.model_copy(update={"text": "unrelated content"})
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        current.require_office_inputs(
            invocation.model_copy(update={"sources": (*file_sources, changed)})
        )
    other = source.model_copy(update={"actor_id": "other"})
    with pytest.raises(NetworkPolicyError, match="source_not_readable"):
        current.require_office_inputs(
            invocation.model_copy(update={"sources": (*file_sources, other)})
        )
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        current.require_office_inputs(
            invocation.model_copy(
                update={
                    "sources": (
                        *invocation.sources,
                        source.model_copy(update={"source_id": "duplicate"}),
                    )
                }
            )
        )


@pytest.fixture
def projected_office(chat, monkeypatch):
    import sys
    from types import ModuleType, SimpleNamespace
    from app.domain.skill_runtime.workbook import (
        OfficeWorkbookBindingV1,
        OfficeWorkbookInputBindingV1,
        OfficeWorkbookInputV1,
        OfficeWorkbookPlanV1,
    )
    from app.domain.query_routing.hashing import canonical_json

    h = chat
    h.manifests._manifests["att-2"] = _entry(
        "att-2", actor_id=h.actor.actor_id, session_id=h.context.conversation_session_id
    )
    bindings = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.context.conversation_session_id,
        attachment_refs=("att-1", "att-2"),
    ).manifest_bindings
    plan = OfficeWorkbookPlanV1(
        operation="concat",
        inputs=tuple(
            OfficeWorkbookInputV1(
                source_id=ref,
                role=role,
                sheet="Selected",
                header_row=1,
                first_row=2,
                last_row=3,
                first_column=1,
                last_column=2,
            )
            for ref, role in (("att-1", "baseline"), ("att-2", "source"))
        ),
    )
    calls = []

    def projection(data, *, source_ref, selection):
        calls.append((data, source_ref, selection))
        return canonical_json(
            {
                "source": source_ref,
                "selection": selection.model_dump(mode="json"),
                "selected_values": ["permitted"],
                "input_hash": sha256(data).hexdigest(),
            }
        )

    # Only the adjacent selection parser is fake; scope/binding/revalidation are real.
    module = ModuleType("app.infrastructure.office_workbook_execution")
    module.project_workbook_source = projection
    monkeypatch.setitem(sys.modules, module.__name__, module)
    current = office_sources(h, attachments=bindings)
    current._office_selection = OfficeSkillSelectionV1.model_validate(
        {
            **current._office_selection.model_dump(),
            "workbook_plan": plan,
            "output_format": "xlsx",
        }
    )
    inputs = []
    for item in plan.inputs:
        record, raw = h.sources.read_attachment_original(
            item.source_id, h.actor.actor_id, h.context.conversation_session_id
        )
        text = projection(raw, source_ref=item.source_id, selection=item)
        inputs.append(
            OfficeSourceV1(
                source_id=item.source_id,
                source_kind="owned_attachment",
                source_version=record.created_at,
                content_sha256=sha256(raw).hexdigest(),
                text=text,
                text_sha256=sha256(text.encode()).hexdigest(),
                actor_id=h.actor.actor_id,
                session_id=h.context.conversation_session_id,
                locator=f"attachment:{item.source_id}",
                attachment_ref=item.source_id,
            )
        )
    base = office_request(sources=inputs).invocation
    invocation = type(base).model_validate(
        {
            **base.model_dump(),
            "kind": "table_processing",
            "output_format": "xlsx",
            "workbook_plan": plan,
            "workbook_binding": OfficeWorkbookBindingV1(
                plan_sha256=plan.content_hash,
                inputs=tuple(
                    OfficeWorkbookInputBindingV1(
                        source_id=s.source_id,
                        source_ref=s.attachment_ref,
                        source_version=s.source_version,
                        content_sha256=s.content_sha256,
                        selection_sha256=item.selection_sha256,
                        projection_sha256=s.text_sha256,
                    )
                    for s, item in zip(inputs, plan.inputs)
                ),
            ),
        }
    )
    calls.clear()
    return SimpleNamespace(current=current, invocation=invocation, calls=calls, chat=h, plan=plan)


def test_projection_rebuilt_each_round_without_relabeling_manifest_hash(projected_office):
    h = projected_office
    before = h.current.base
    h.current.require_office_inputs(h.invocation)
    h.current.require_office_inputs(h.invocation)
    assert len(h.calls) == 4
    assert h.current.base == before
    assert all(
        binding.content_hash != source.text_sha256
        for binding, source in zip(before.attachment_bindings, h.invocation.sources)
    )
    changed = h.plan.model_copy(
        update={"inputs": (h.plan.inputs[0].model_copy(update={"last_row": 4}), h.plan.inputs[1])}
    )
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        h.current.require_office_inputs(h.invocation.model_copy(update={"workbook_plan": changed}))


@pytest.mark.parametrize(
    "field,value",
    [
        ("text", "unselected hidden data"),
        ("text_sha256", "f" * 64),
        ("source_version", "another-version"),
        ("source_id", "other-file"),
        ("locator", "attachment:other-file"),
    ],
)
def test_projection_cannot_replace_text_identity_or_version(projected_office, field, value):
    h = projected_office
    changed = h.invocation.sources[0].model_copy(update={field: value})
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        h.current.require_office_inputs(
            h.invocation.model_copy(
                update={
                    "sources": (changed, h.invocation.sources[1]),
                }
            )
        )


def test_projection_original_bytes_drift_is_rejected_on_next_round(projected_office, monkeypatch):
    h = projected_office
    h.current.require_office_inputs(h.invocation)
    original = h.chat.sources.read_attachment_original
    monkeypatch.setattr(
        h.chat.sources, "read_attachment_original", lambda *args: (original(*args)[0], b"y")
    )
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        h.current.require_office_inputs(h.invocation)


def test_projection_still_requires_current_original_grant_at_model_send(projected_office):
    p = projected_office
    h, current = p.chat, p.current
    current.require_office_inputs(p.invocation)
    h.network_store.record_turn_admission(
        h.network_scope,
        TurnAdmissionV1(
            source=current.user_source,
            request_id=h.context.request_id,
            session_id=h.context.conversation_session_id,
            network_binding_revision=h.context.network_binding_revision,
            recipient_set_hash=h.context.recipient_set_hash,
            purposes=("answer",),
        ),
        actor_id=h.actor.actor_id,
        request_id=h.context.request_id,
        trace_id=h.context.trace_id,
    )
    parents = [
        source for source in current.base.input_sources if source.source_id.startswith("original:")
    ]
    grants = [
        h.sources.create_grant(h.network_scope, _grant(h, source), **_meta(h)) for source in parents
    ]
    client = FakeClient(full_reply())
    runtime = ModelRequestRuntime(
        h.context, h.models, h.network, h.sources, current.for_model, client
    )
    prompt = p.invocation.sources[0].text
    assert runtime.resolve("answer", None).generate(prompt, EvidencePack(query="q"))
    h.sources.set_grant_status(
        h.network_scope,
        grants[0].grant_id,
        EgressGrantStatusWriteV1(expected_revision=grants[0].revision, status="REVOKED"),
        **_meta(h),
    )
    current.require_office_inputs(p.invocation)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        runtime.resolve("answer", None).generate(prompt, EvidencePack(query="q"))
    assert len(client.calls) == 1
