"""Attachment deployment approval never replaces identity, lineage or transport gates."""

from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.domain.network_policy.contracts import AttachmentModelPreauthorizationRuleV1
from app.tests.test_network_policy import authorized_source, evaluate, source, state


def attachment_state():
    call, facts, actor, auth = state()
    original = source("attachment", "original:synthetic-file").model_copy(
        update={"version": "sha256:" + "a" * 64}
    )
    call = call.model_copy(update={"input_sources": (original,)})
    rule = AttachmentModelPreauthorizationRuleV1(
        policy_id="synthetic-attachment-use",
        revision=1,
        approval_ref="synthetic-deployment-approval",
        workspace_id=call.context.workspace_id,
        data_profile_version=call.context.data_profile_version,
        destination_id=call.binding.destination_id,
        destination_revision=call.binding.destination_revision,
        purposes=("answer",),
    )
    facts = facts.model_copy(
        update={
            "sources": (authorized_source(original),),
            "grants": (),
            "attachment_preauthorizations": (rule,),
        }
    )
    actor = replace(actor, role_keys=("employee",))
    return call, facts, actor, auth


def test_employee_uses_owned_attachment_without_grant_administration():
    call, facts, actor, auth = attachment_state()
    assert not actor.has_capability("network.egress_grant.manage")
    assert not facts.grants
    assert evaluate(call, facts, actor, auth).outcome == "allow"


@pytest.mark.parametrize(
    "field,value",
    [
        ("workspace_id", "another-workspace"),
        ("data_profile_version", "other-profile"),
        ("destination_id", "other-recipient"),
        ("destination_revision", 2),
        ("purposes", ("attachment_analysis",)),
    ],
)
def test_scope_and_recipient_must_match_exactly(field, value):
    call, facts, actor, auth = attachment_state()
    rule = facts.attachment_preauthorizations[0].model_copy(update={field: value})
    facts = facts.model_copy(update={"attachment_preauthorizations": (rule,)})
    assert evaluate(call, facts, actor, auth).reason_code == "egress_source_denied"


@pytest.mark.parametrize("field", ["currently_readable", "in_request_scope", "lineage_resolved"])
def test_preauthorization_requires_fresh_resolver_facts(field):
    call, facts, actor, auth = attachment_state()
    facts = facts.model_copy(
        update={"sources": (facts.sources[0].model_copy(update={field: False}),)}
    )
    assert evaluate(call, facts, actor, auth).reason_code == "egress_source_denied"


@pytest.mark.parametrize("kind", ["document", "database_record"])
def test_mixed_restricted_parent_is_not_laundered_by_attachment_policy(kind):
    call, facts, actor, auth = attachment_state()
    restricted = source(kind, "restricted-parent")
    summary = source("conversation_turn", "derived-summary")
    call = call.model_copy(update={"input_sources": (summary,)})
    facts = facts.model_copy(
        update={
            "sources": (
                *facts.sources,
                authorized_source(restricted),
                authorized_source(summary, parents=(facts.sources[0].source, restricted)),
            )
        }
    )
    assert evaluate(call, facts, actor, auth).reason_code == "egress_source_denied"


def test_derived_attachment_and_summary_inherit_original_policy():
    call, facts, actor, auth = attachment_state()
    extracted = source("attachment", "ready-manifest")
    summary = source("conversation_turn", "derived-summary")
    call = call.model_copy(update={"input_sources": (summary,)})
    facts = facts.model_copy(
        update={
            "sources": (
                *facts.sources,
                authorized_source(extracted, parents=(facts.sources[0].source,)),
                authorized_source(summary, parents=(extracted,)),
            )
        }
    )
    assert evaluate(call, facts, actor, auth).outcome == "allow"


@pytest.mark.parametrize(
    "change,expected",
    [
        ("no_capability", "network_permission_denied"),
        ("disabled_recipient", "egress_destination_denied"),
        ("no_audit", "required_audit_unavailable"),
        ("budget", "egress_budget_exceeded"),
        ("credential", "sensitive_input_detected"),
        ("source_changed", "source_version_changed"),
        ("untrusted_original", "egress_source_denied"),
        ("rollback", "egress_source_denied"),
    ],
)
def test_existing_common_gates_are_not_bypassed(change, expected):
    call, facts, actor, auth = attachment_state()
    if change == "no_capability":
        actor = replace(actor, capability_keys=frozenset())
    elif change == "disabled_recipient":
        facts = facts.model_copy(update={"disabled_connection_ids": (call.binding.connection_id,)})
    elif change == "no_audit":
        facts = facts.model_copy(update={"audit_available": False})
    elif change == "budget":
        call = call.model_copy(update={"max_input_tokens": 1})
    elif change == "credential":
        call = call.model_copy(update={"input_text": SecretStr("password=synthetic-secret-value")})
    elif change == "source_changed":
        facts = facts.model_copy(
            update={
                "sources": (
                    authorized_source(
                        facts.sources[0].source.model_copy(update={"content_hash": "b" * 64})
                    ),
                )
            }
        )
    elif change == "untrusted_original":
        original = facts.sources[0].source.model_copy(update={"version": "unverified-version"})
        call = call.model_copy(update={"input_sources": (original,)})
        facts = facts.model_copy(update={"sources": (authorized_source(original),)})
    else:
        facts = facts.model_copy(update={"attachment_preauthorizations": ()})
    assert evaluate(call, facts, actor, auth).reason_code == expected


def test_embedding_requires_its_own_exact_policy_destination_and_purpose():
    call, facts, actor, auth = attachment_state()
    binding = call.binding.model_copy(
        update={"purpose": "embedding", "destination_id": "embedding-host"}
    )
    call = call.model_copy(update={"binding": binding})
    facts = facts.model_copy(
        update={
            "purpose_bindings": (binding,),
            "destinations": (
                facts.destinations[0].model_copy(update={"destination_id": "embedding-host"}),
            ),
        }
    )
    assert evaluate(call, facts, actor, auth).outcome == "deny"
    policy = facts.attachment_preauthorizations[0].model_copy(
        update={
            "destination_id": "embedding-host",
            "purposes": ("embedding",),
        }
    )
    facts = facts.model_copy(update={"attachment_preauthorizations": (policy,)})
    assert evaluate(call, facts, actor, auth).outcome == "allow"


@pytest.mark.parametrize(
    "purposes",
    [
        ("web_search",),
        ("analysis_planning",),
        ("knowledge_analysis",),
        ("document_rerank",),
        (),
        ("answer", "answer"),
    ],
)
def test_deployment_rule_rejects_unapproved_or_ambiguous_purposes(purposes):
    _, facts, _, _ = attachment_state()
    payload = facts.attachment_preauthorizations[0].model_dump()
    with pytest.raises(ValidationError):
        AttachmentModelPreauthorizationRuleV1.model_validate({**payload, "purposes": purposes})


def test_default_off_and_configuration_mirrors(monkeypatch):
    from app.core.config import FeatureFlags, Settings
    import yaml

    monkeypatch.delenv("FF_V2_ATTACHMENT_MODEL_PREAUTH_V1", raising=False)
    monkeypatch.delenv("ATTACHMENT_MODEL_PREAUTH_RULES", raising=False)
    assert FeatureFlags(_env_file=None).attachment_model_preauth_v1 is False
    assert Settings(_env_file=None).attachment_model_preauth_rules == ()
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_ATTACHMENT_MODEL_PREAUTH_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    # The local mirror records deployment intent and may intentionally be enabled.
    config = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert config["feature_flags"]["attachment_model_preauth_v1"] is False
    assert config["attachment_model_preauth_rules"] == []
    monkeypatch.setenv("FF_V2_ATTACHMENT_MODEL_PREAUTH_V1", "true")
    assert FeatureFlags(_env_file=None).attachment_model_preauth_v1 is True
    _, facts, _, _ = attachment_state()
    monkeypatch.setenv(
        "ATTACHMENT_MODEL_PREAUTH_RULES",
        "[" + facts.attachment_preauthorizations[0].model_dump_json() + "]",
    )
    assert (
        Settings(_env_file=None).attachment_model_preauth_rules
        == facts.attachment_preauthorizations
    )
