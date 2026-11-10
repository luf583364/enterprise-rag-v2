"""Sealed methods and current model authorization; all transports are deterministic fakes."""

from types import SimpleNamespace

import pytest

from app.application.skills.instruction_skill_loader import (
    load_instruction_skill,
    load_instruction_summary,
)
from app.application.skills.managed_skill_import import inspect_skill_files
from app.application.model_access.model_request_runtime import ModelCallSources
from app.application.access.network_policy_service import NetworkPolicyError
from app.domain.network_policy.contracts import (
    SkillPackagePermitV1,
    SkillPackageSourceV1,
    SourceVersionRefV1,
)
from app.domain.retrieval.evidence import EvidencePack
from app.domain.skill_runtime.managed import ManagedSkillError
from app.domain.skill_runtime.manifest import SkillPinV1
from app.tests.test_model_access_generator import FakeClient, full_reply
from app.tests.test_model_request_runtime import (
    configured as configured,
    harness as harness,
    runtime,
)
from app.tests.test_network_policy import authorized_source, evaluate, state
from app.tests.test_chat_model_sources import (
    chat as chat,
    sources as sources,
    collector,
    complete,
    document_pack,
)


def package_catalog(body="Use the user's wording.", refs=None, flags=""):
    package = inspect_skill_files(
        {
            "SKILL.md": f"---\nname: writing-method\ndescription: Preserve meaning.\n{flags}---\n{body}".encode(),
            **(refs or {}),
        }
    )
    pin = SkillPinV1(
        skill_id="method.writing", revision=1, skill_version="1.0.0", content_hash="a" * 64
    )
    version = SimpleNamespace(
        skill_pin=pin, inspection=package.inspection, display_name="Writing method"
    )
    publication = SimpleNamespace(revision=2, model_use_scope="intranet_only")
    calls = []

    def authorize(actor, actual_pin, **kwargs):
        calls.append((actor, actual_pin, kwargs))
        return version, publication, package

    return SimpleNamespace(authorize_instruction=authorize), pin, calls


def test_summary_is_lazy_and_invocation_flags_come_from_sealed_frontmatter():
    catalog, pin, calls = package_catalog(
        "[Missing](references/missing.md)",
        flags="user-invocable: false\ndisable-model-invocation: true\n",
    )
    summary = load_instruction_summary(catalog, "actor", pin)
    assert not summary.user_invocable and summary.disable_model_invocation
    assert summary.description == "Preserve meaning."
    assert not hasattr(summary, "instructions")
    assert summary.model_source().state_revision == 2
    with pytest.raises(ManagedSkillError, match="reference_missing"):
        load_instruction_skill(catalog, "actor", pin)
    assert len(calls) == 2


def test_loader_only_expands_linked_references_and_retains_exact_hashes():
    from hashlib import sha256

    catalog, pin, _ = package_catalog(
        "Use [style](references/style.md).",
        {
            "references/style.md": b"Keep concise. [More](nested/more.txt)",
            "references/nested/more.txt": b"Use short paragraphs.",
            "references/unrelated.txt": b"NOT_LOADED",
        },
    )
    loaded = load_instruction_skill(catalog, "actor", pin)
    assert loaded.loaded_paths == ("SKILL.md", "references/style.md", "references/nested/more.txt")
    assert loaded.references[1].sha256 == sha256(b"Use short paragraphs.").hexdigest()
    assert "NOT_LOADED" not in loaded.render()
    assert "not business evidence or permission" in loaded.render()
    assert loaded.source.content_hash == pin.content_hash
    assert loaded.model_source().model_use_scope == "intranet_only"


@pytest.mark.parametrize(
    "body,refs,reason",
    [
        ("[x](../../outside.md)", {}, "reference_invalid"),
        ("[x](%2Foutside.md)", {}, "reference_invalid"),
        ("[x](references/a.md)", {"references/a.md": b"[x](a.md)"}, "reference_cycle"),
        ("[x](references/missing.md)", {}, "reference_missing"),
        ("", {}, "instruction_empty"),
    ],
)
def test_reference_failures_are_explicit(body, refs, reason):
    catalog, pin, _ = package_catalog(body, refs)
    with pytest.raises(ManagedSkillError, match=reason):
        load_instruction_skill(catalog, "actor", pin)


def test_external_links_are_never_fetched_and_revocation_is_not_cached():
    catalog, pin, calls = package_catalog("[External](https://example.invalid/ref.md)")
    assert load_instruction_skill(catalog, "actor", pin).references == ()

    def revoked(*_, **__):
        raise ManagedSkillError("skill_not_authorized", status_code=403)

    catalog.authorize_instruction = revoked
    with pytest.raises(ManagedSkillError, match="not_authorized"):
        load_instruction_skill(catalog, "actor", pin)
    assert len(calls) == 1


def test_reference_style_links_do_not_expand_unused_definitions():
    catalog, pin, _ = package_catalog(
        "Use [guide][style].\n[style]: references/style.md\n[unused]: references/missing.md",
        {
            "references/style.md": b"Use active voice.",
        },
    )
    loaded = load_instruction_skill(catalog, "actor", pin)
    assert loaded.loaded_paths == ("SKILL.md", "references/style.md")
    assert tuple(item.path for item in loaded.loaded_files) == loaded.loaded_paths


def skill_fact(scope="configured_models"):
    return SkillPackageSourceV1(
        source=SourceVersionRefV1(
            kind="skill_package", source_id="writing-method", version="1", content_hash="a" * 64
        ),
        model_use_scope=scope,
        state_revision=2,
        in_request_scope=True,
        currently_readable=True,
        lineage_resolved=True,
    )


@pytest.mark.parametrize(
    "method,scope,allowed",
    [
        ("cloud", "intranet_only", False),
        ("cloud", "configured_models", True),
        ("intranet", "intranet_only", True),
    ],
)
def test_package_scope_and_destination_policy_are_independent(method, scope, allowed):
    call, facts, actor, auth = state(method=method, internal=method == "intranet")
    skill = skill_fact(scope)
    call = call.model_copy(
        update={
            "input_sources": (skill.source,),
            "skill_packages": SkillPackagePermitV1(
                sources=(skill,),
                context=call.context,
                binding=call.binding,
            ),
        }
    )
    facts = facts.model_copy(update={"sources": (authorized_source(skill.source),)})
    assert (evaluate(call, facts, actor, auth).outcome == "allow") == allowed


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "wrong_request",
        "wrong_binding",
        "unreadable",
        "wrong_hash",
        "duplicate",
        "other_source",
        "route_purpose",
    ],
)
def test_skill_permit_never_grants_other_sources_or_purposes(change):
    call, facts, actor, auth = state(
        purpose="query_understanding" if change == "route_purpose" else "answer"
    )
    skill = skill_fact()
    permit = SkillPackagePermitV1(sources=(skill,), context=call.context, binding=call.binding)
    inputs = (skill.source,)
    sources = (authorized_source(skill.source),)
    if change == "missing":
        permit = None
    elif change == "wrong_request":
        permit = permit.model_copy(
            update={"context": call.context.model_copy(update={"request_id": "different"})}
        )
    elif change == "wrong_binding":
        permit = permit.model_copy(
            update={"binding": call.binding.model_copy(update={"model_revision": 2})}
        )
    elif change == "unreadable":
        sources = (sources[0].model_copy(update={"currently_readable": False}),)
    elif change == "wrong_hash":
        sources = (
            sources[0].model_copy(
                update={"source": skill.source.model_copy(update={"content_hash": "b" * 64})}
            ),
        )
    elif change == "duplicate":
        permit = permit.model_copy(update={"sources": (skill, skill)})
    elif change == "other_source":
        inputs += (call.input_sources[0],)
        sources += tuple(facts.sources)
    call = call.model_copy(update={"input_sources": inputs, "skill_packages": permit})
    facts = facts.model_copy(update={"sources": sources, "grants": ()})
    assert evaluate(call, facts, actor, auth).outcome == "deny"


def skill_runtime(h, *, scope="configured_models", client=None):
    actual = runtime(h, client=client)
    fact = skill_fact(scope)
    h.accepted = ModelCallSources(
        input_sources=(*h.accepted.input_sources, fact.source),
        conversation_sources=h.accepted.conversation_sources,
        skill_sources=(fact,),
    )
    actual.sources.original_scope_contains = lambda _call, ref, _kb: ref in h.accepted.input_sources
    return actual


def test_real_model_runtime_uses_skill_fact_and_current_user_turn(configured):
    actual = skill_runtime(configured)
    assert (
        actual.resolve("answer", None).generate(
            "Method plus current query", EvidencePack(query="q")
        )
        == "Synthetic answer"
    )
    assert len(actual.client.calls) == 1


@pytest.mark.parametrize("scope", ["intranet_only", "configured_models"])
def test_transport_checks_scope_and_pre_send_revocation(configured, scope):
    h = configured

    class RevokingClient(FakeClient):
        def request_json(self, *args, **kwargs):
            current = h.accepted.skill_sources[0]
            h.accepted = h.accepted.model_copy(
                update={"skill_sources": (current.model_copy(update={"state_revision": 3}),)}
            )
            return super().request_json(*args, **kwargs)

    actual = skill_runtime(h, scope=scope, client=RevokingClient(full_reply()))
    with pytest.raises(NetworkPolicyError):
        actual.resolve("answer", None).generate(
            "Method plus current query", EvidencePack(query="q")
        )
    assert actual.client.calls == []


def test_chat_method_closure_keeps_current_turn_and_blocks_document_mixing(chat):
    h = chat
    first = collector(h)
    prepared = complete(h, first)
    current = collector(h, prepared)
    fact = skill_fact()
    current.instruction_sources = lambda: (fact,)
    actual = current.for_model("answer", EvidencePack(query=prepared.request.message))
    assert actual.input_sources == (current.user_source, fact.source)
    assert actual.skill_sources == (fact,)
    assert tuple(item.source for item in actual.conversation_sources) == (current.user_source,)
    assert fact in current.observed.skill_sources
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        current.for_model("answer", document_pack(h))
    assert not current.for_model("query_understanding", None).skill_sources


def test_stored_method_output_does_not_reauthorize_package_in_next_turn(chat):
    h = chat
    first = collector(h)
    fact = skill_fact()
    first.instruction_sources = lambda: (fact,)
    first.for_model("answer", EvidencePack(query=h.prepared.request.message))
    prepared = complete(h, first)
    following = collector(h, prepared)
    assert following.safe_history == []
    assert following.for_model("answer", None).input_sources == (following.user_source,)
    assert following.for_model("answer", None).skill_sources == ()
