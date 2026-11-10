from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import get_authorization_context
from app.api.knowledge_bases import get_readable_knowledge_base_service
from app.api.skill_catalog import chat_router
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.knowledge_base.readable_knowledge_base_service import (
    ReadableKnowledgeBaseUnavailable,
)
from app.core.config import FeatureFlags, get_settings
from app.domain.identity.models import UserStatus
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)

REPO = Path(__file__).resolve().parents[4]
ACTOR = AuthorizationContext(
    actor_id="viewer-1",
    actor_username="viewer",
    user_status=UserStatus.ACTIVE,
    role_keys=("viewer",),
    capability_keys=frozenset({"knowledge.query.execute", "knowledge.kb.read"}),
    authorization_revision=7,
)


class Knowledge:
    def __init__(self, *, count=1, fails=False):
        self.count, self.fails, self.calls = count, fails, []

    def list_accessible(self, *, actor):
        self.calls.append(actor)
        if self.fails:
            raise ReadableKnowledgeBaseUnavailable("private provider detail")
        return SimpleNamespace(
            knowledge_bases=(SimpleNamespace(published_document_count=self.count),)
        )


def client(knowledge, *, actor=ACTOR, flag=True, path=True):
    flags = FeatureFlags(_env_file=None, **local_application_config(REPO)["feature_flags"])
    flags = flags.model_copy(update={"chat_skill_shortcuts_v1": flag, "chat_api": path})
    app = FastAPI()
    app.include_router(chat_router)
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(flags=flags)
    app.dependency_overrides[get_authorization_context] = lambda: actor
    app.dependency_overrides[get_readable_knowledge_base_service] = lambda: knowledge
    return TestClient(app)


def test_shortcuts_only_project_existing_authorized_chat_adapter():
    knowledge = Knowledge()
    response = client(knowledge).get("/api/chat/skills")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert knowledge.calls == [ACTOR]
    payload = response.json()
    assert payload["contractVersion"] == "chat-skill-shortcuts.v1"
    assert payload["entries"] == [
        {
            "skillId": "knowledge.answer-policy",
            "displayName": "授权知识问答",
            "safeDescription": "在已授权的知识范围内检索并回答问题。",
            "prompt": "请根据我有权限访问的知识库回答：",
            "available": True,
            "reasonCode": None,
        }
    ]
    for forbidden in (
        "external.aihot",
        "scopeGrant",
        "actorId",
        "toolContract",
        "kb_id",
        "contentHash",
    ):
        assert forbidden not in response.text


@pytest.mark.parametrize("flag,path,code", [(False, True, 503), (True, False, 200)])
def test_flag_off_and_chat_path_off_never_read_resources(flag, path, code):
    knowledge = Knowledge()
    response = client(knowledge, flag=flag, path=path).get("/api/chat/skills")
    assert response.status_code == code
    assert knowledge.calls == []
    if flag:
        assert response.json()["entries"][0]["available"] is False
        assert response.json()["entries"][0]["reasonCode"] == "skill_chat_path_unavailable"
    else:
        assert "entries" not in response.text


@pytest.mark.parametrize(
    "actor,status",
    [
        (replace(ACTOR, capability_keys=frozenset()), 200),
        (replace(ACTOR, user_status=UserStatus.DISABLED), 403),
        (replace(ACTOR, credential_kind="legacy_api_key"), 403),
    ],
)
def test_permission_or_session_denial_never_reads_resources(actor, status):
    knowledge = Knowledge()
    response = client(knowledge, actor=actor).get("/api/chat/skills")
    assert response.status_code == status
    assert knowledge.calls == []
    if status == 200:
        assert response.json()["entries"] == []


def test_empty_published_document_scope_disables_shortcut():
    response = client(Knowledge(count=0)).get("/api/chat/skills")
    assert response.json()["entries"][0]["reasonCode"] == "knowledge_scope_empty"
    assert response.json()["entries"][0]["available"] is False


def test_source_failure_returns_explicit_failure_without_cached_or_static_entries():
    response = client(Knowledge(fails=True)).get("/api/chat/skills")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "skill_shortcuts_unavailable"
    assert "private provider detail" not in response.text


def test_shortcuts_configuration_is_default_off_and_local_verification_intent_is_explicit():
    assert FeatureFlags(_env_file=None).chat_skill_shortcuts_v1 is False
    assert "FF_V2_CHAT_SKILL_SHORTCUTS_V1=false" in (REPO / ".env.example").read_text(
        encoding="utf-8"
    )
    assert "chat_skill_shortcuts_v1: false" in (
        REPO / "apps/api/config/application.example.yaml"
    ).read_text(encoding="utf-8")
    assert "FF_V2_CHAT_SKILL_SHORTCUTS_V1=true" in local_environment_text(REPO)
    assert local_application_config(REPO)["feature_flags"]["chat_skill_shortcuts_v1"] is True
