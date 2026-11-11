"""Real HTTP/chat/model-proxy wiring with sealed skills and deterministic transport."""

from dataclasses import replace
import json

from sqlalchemy import select

from app.api import chat as api
from app.application.conversation import chat_service
from app.infrastructure.governed_http import GovernedHttpClient
from app.infrastructure.persistence.tables import MessageRow
from app.tests.test_chat_network_runtime import (
    chat_harness as chat_harness,
    configured as configured,
    harness as harness,
    routed as routed,
    _payload,
)
from app.tests.test_managed_instruction_catalog import package
from app.tests.test_managed_skill_catalog import setup as setup
from app.tests.test_model_access_generator import full_reply


def test_real_chat_auto_selection_sealed_prompt_lineage_and_disable(
    chat_harness, setup, monkeypatch
):
    h = chat_harness
    catalog, store, *_ = setup
    h.actor = h.current = replace(
        h.actor,
        capability_keys=h.actor.capability_keys
        | {
            "system.platform.manage",
            "authorization.grant.manage",
            "network.egress_grant.manage",
        },
    )
    catalog._resolve_actor = lambda _: h.actor
    catalog._subject_exists = lambda *_: True
    catalog._instruction_enabled = lambda: True
    source = package(body="Use [style](references/style.md). SEALED_METHOD_SENTINEL")
    version = catalog.import_package(h.actor, source, origin="zip")
    state = catalog.check(h.actor, version.skill_pin, expected_revision=1)
    skill = catalog.publish(
        h.actor,
        version.skill_pin,
        expected_revision=1,
        expected_state_revision=state.revision,
        model_use_scope="configured_models",
    )
    catalog.replace_grants(
        h.actor,
        skill.skill_id,
        ({"subject_type": "USER", "subject_id": h.actor.actor_id},),
        expected_revision=skill.revision,
    )
    h.container.managed_skill_catalog_service = catalog
    for name in ("MANAGED_SKILLS_V1", "MANAGED_INSTRUCTION_SKILLS_V1"):
        monkeypatch.setenv(f"FF_V2_{name}", "true")
    monkeypatch.setattr(api, "get_settings", lambda: h.settings)
    monkeypatch.setattr(chat_service, "get_settings", lambda: h.settings)
    monkeypatch.setattr(api, "run_chat_stream", chat_service.run_chat_stream)
    replies = iter((full_reply(text=json.dumps({"skill_id": skill.skill_id})),))
    original = h.provider.request_json

    def next_reply(*args, **kwargs):
        h.provider.responses = next(replies)
        return original(*args, **kwargs)

    h.provider.request_json = next_reply

    def stream_reply(_client, *args, **kwargs):
        h.provider.responses = [
            {"choices": [{"delta": {"content": "Synthetic answer"}, "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ]
        return h.provider.stream_json(*args, **kwargs)

    monkeypatch.setattr(GovernedHttpClient, "stream_json", stream_reply)
    response = h.client.post(
        "/api/chat", json=_payload(h, message="请把这段话整理清楚：今天完成了测试。")
    )
    assert response.status_code == 200, response.text
    assert "Synthetic answer" in response.text, response.text
    assert len(h.provider.calls) == 2
    prompts = [call[1]["payload"]["messages"][0]["content"] for call in h.provider.calls]
    assert "SEALED_METHOD_SENTINEL" not in prompts[0]
    assert "SEALED_METHOD_SENTINEL" in prompts[1]
    assert "Use short paragraphs. Preserve facts and numbers." in prompts[1]
    with h.sessions() as db:
        rows = db.scalars(
            select(MessageRow)
            .where(MessageRow.session_id == h.chat_session["session_id"])
            .order_by(MessageRow.ordinal)
        ).all()
        assistant = rows[-1]
        assert assistant.role == "assistant" and assistant.delivery_status == "complete"
        lineage = assistant.structured_result_json["_network_model_sources"]
        serialized = json.dumps(lineage)
        assert "skill_package" in serialized and version.skill_pin.content_hash in serialized
        request_id = assistant.request_id
    catalog.disable(
        h.actor, skill.skill_id, expected_revision=store.get_skill(skill.skill_id).revision
    )
    # Ordinary chat remains available, but the previous method and generated
    # answer must not be reused as a new turn's skill authorization.
    second = h.client.post(
        "/api/chat", json=_payload(h, message="继续优化这段文字", correlation="second", revision=2)
    )
    assert second.status_code == 200
    assert len(h.provider.calls) == 3
    last_prompt = h.provider.calls[-1][1]["payload"]["messages"][0]["content"]
    assert "SEALED_METHOD_SENTINEL" not in last_prompt and "Synthetic answer" not in last_prompt
    with h.sessions() as db:
        latest = db.scalars(
            select(MessageRow)
            .where(MessageRow.session_id == h.chat_session["session_id"])
            .order_by(MessageRow.ordinal.desc())
        ).first()
        assert "skill_package" not in json.dumps(
            latest.structured_result_json["_network_model_sources"]
        )
    print(
        json.dumps(
            {
                "evidence": "real HTTP + run_chat_stream + PurposeModelProxy; fake provider",
                "request_id": request_id,
                "pin": version.skill_pin.model_dump(),
                "first_status": response.status_code,
                "disabled_followup_status": second.status_code,
                "provider_calls": len(h.provider.calls),
                "sealed_prompt": True,
                "persisted_skill_lineage": True,
            }
        )
    )
