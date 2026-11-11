"""A summary permit cannot export rows, other prompts, requests or model purposes."""

import asyncio
from datetime import timedelta
from hashlib import sha256
from pydantic import SecretStr
from types import SimpleNamespace
from threading import Lock

import pytest

from app.application.analysis.analytics_explanation import AnalyticsExplanationService
from app.application.analysis.analytics_summary_scope import current_analytics_summary
from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.model_access.model_request_runtime import ModelCallSources
from app.domain.network_policy.contracts import (
    AnalyticsSummaryInputV1,
    AnalyticsSummaryPermitV1,
    SourceVersionRefV1,
)
from app.tests.test_analytics_explanation import monthly as monthly, Completion
from app.tests.test_network_policy import state, source, authorized_source, evaluate, NOW


def summary_call():
    call, facts, actor, auth = state()
    summary = AnalyticsSummaryInputV1(
        source=SourceVersionRefV1(
            kind="analytics_summary", source_id="summary-1", version="c" * 64, content_hash="d" * 64
        ),
        snapshot_hash="c" * 64,
        scope_grant_hash="e" * 64,
        runtime_lineage_hash="f" * 64,
        query_envelope_hash="a" * 64,
        prompt_hash=sha256(call.input_text.get_secret_value().encode()).hexdigest(),
        metric_ids=("sales_amount_total",),
        source_ids=("sales_lf_2024_2025",),
        authorized_until=NOW + timedelta(minutes=1),
    )
    permit = AnalyticsSummaryPermitV1(summary=summary, context=call.context, binding=call.binding)
    return (
        call.model_copy(update={"input_sources": (summary.source,), "analytics_summary": permit}),
        facts.model_copy(update={"sources": (authorized_source(summary.source),), "grants": ()}),
        actor,
        auth,
    )


def test_only_current_answer_prompt_can_use_the_summary_permit():
    call, facts, actor, auth = summary_call()
    assert evaluate(call, facts, actor, auth).outcome == "allow"
    for changed in (
        call.model_copy(update={"analytics_summary": None}),
        call.model_copy(update={"input_text": SecretStr("different body")}),
        call.model_copy(
            update={"context": call.context.model_copy(update={"request_id": "other"})}
        ),
        call.model_copy(
            update={"binding": call.binding.model_copy(update={"destination_id": "other"})}
        ),
        call.model_copy(
            update={"binding": call.binding.model_copy(update={"purpose": "query_understanding"})}
        ),
        call.model_copy(
            update={
                "analytics_summary": call.analytics_summary.model_copy(
                    update={
                        "summary": call.analytics_summary.summary.model_copy(
                            update={"authorized_until": NOW}
                        ),
                    }
                )
            }
        ),
    ):
        assert evaluate(changed, facts, actor, auth).outcome == "deny"


def test_permit_never_authorizes_raw_database_or_hidden_parents():
    call, facts, actor, auth = summary_call()
    row = source("database_record", "row")
    changed_facts = facts.model_copy(update={"sources": (*facts.sources, authorized_source(row))})
    assert (
        evaluate(
            call.model_copy(update={"input_sources": (*call.input_sources, row)}),
            changed_facts,
            actor,
            auth,
        ).outcome
        == "deny"
    )
    changed_facts = facts.model_copy(
        update={
            "sources": (
                authorized_source(call.input_sources[0], parents=(row,)),
                authorized_source(row),
            )
        }
    )
    assert evaluate(call, changed_facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize(
    "attribute", ["currently_readable", "in_request_scope", "lineage_resolved"]
)
def test_summary_still_requires_current_source_access(attribute):
    call, facts, actor, auth = summary_call()
    facts = facts.model_copy(
        update={"sources": (facts.sources[0].model_copy(update={attribute: False}),)}
    )
    assert evaluate(call, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize("enabled", [False, True])
def test_summary_completion_retains_only_the_current_question_and_projection(monthly, enabled):
    output, _ = monthly
    snapshot = output.verified_snapshot
    collector = object.__new__(ChatModelSources)
    collector.context = SimpleNamespace(
        answer_method="cloud",
        request_id=output.request_ref.request_id,
        actor_id=output.request_ref.actor_id,
        release_id=snapshot.runtime_lineage_ref.release_id,
        authorization_revision=output.scope_grant_ref.authorization_revision,
    )
    collector._query_envelope_hash = output.request_ref.query_envelope_hash
    collector._summary_egress_enabled = enabled
    collector._lock = Lock()
    collector.instruction_sources = None
    collector.office = False
    collector.require_owned = lambda: None
    collector.user_source = source("conversation_turn", "question")
    collector.base = collector.observed = ModelCallSources(
        input_sources=(collector.user_source,),
        conversation_sources=(authorized_source(collector.user_source),),
    )
    port = Completion()

    class GuardedCompletion:
        def complete(self, request):
            selected = collector.for_model("answer", None)
            assert {item.kind for item in selected.input_sources} == {
                "conversation_turn",
                "analytics_summary",
            }
            assert (
                selected.analytics_summaries[0].prompt_hash
                == sha256(request.prompt.encode()).hexdigest()
            )
            for forbidden in (
                "execution_batch",
                "semantic_closure",
                "source_bindings",
                "scope_grant_ref",
                "SELECT ",
            ):
                assert forbidden not in request.prompt
            return port.complete(request)

    result = asyncio.run(
        AnalyticsExplanationService(GuardedCompletion(), summary_egress_enabled=True).enrich(output)
    )
    assert current_analytics_summary() is None
    if enabled:
        assert result.explanation.outcome == "verified"
        assert len(collector.observed.analytics_summaries) == 2
    else:
        assert result.explanation.reason_code == "EXPLANATION_EGRESS_DENIED"
        assert not port.calls


def test_summary_projection_and_candidate_substitution_are_rejected(monthly):
    from app.application.analysis.analytics_summary_scope import analytics_summary_scope
    from app.domain.agent_run.analytics_explanation import explanation_facts, number_tokens
    import json

    output, _ = monthly
    snapshot = output.verified_snapshot
    facts = explanation_facts(snapshot)
    payload = {
        "question": snapshot.analysis_input.directive.resolved_query,
        "facts": facts,
        "number_tokens": number_tokens(facts),
        "limitations": list(snapshot.limitations),
    }
    with analytics_summary_scope(snapshot, "instruction\n" + json.dumps(payload)):
        assert current_analytics_summary().summary.snapshot_hash == snapshot.content_hash
    for changed in (
        {**payload, "rows": [{"customer": "private"}]},
        {**payload, "facts": {"f0": "wrong"}},
    ):
        with pytest.raises(ValueError):
            with analytics_summary_scope(snapshot, "instruction\n" + json.dumps(changed)):
                pass
