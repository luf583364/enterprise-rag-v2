from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import managed_skills as routes
from app.api.auth import get_authorization_context
from app.tests.test_managed_skill_catalog import grant, published
from app.tests.test_managed_skill_catalog import setup as setup


def client_for(service, actor):
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(routes.chat_router)
    app.dependency_overrides[routes.get_managed_skill_service] = lambda: service
    app.dependency_overrides[get_authorization_context] = lambda: actor
    # Exercise service revalidation as a second guard behind route dependencies.
    for dependency in (routes._read, routes._write, routes._grant):
        app.dependency_overrides[dependency] = lambda: actor
    return TestClient(app)


def test_employee_only_sees_authorized_active_pin_and_no_admin_records(setup):
    service, _, actors, *_ = setup
    version, skill = published(setup)
    client = client_for(service, actors["employee"])
    assert client.get("/api/chat/managed-skills").json()["entries"] == []
    grant(service, actors, skill)
    response = client.get("/api/chat/managed-skills")
    assert response.headers["cache-control"] == "no-store"
    entry = response.json()["entries"][0]
    assert entry["skillPin"] == version.skill_pin.model_dump()
    assert entry["displayName"] == version.display_name
    assert "inspection" not in entry and "resourceHashes" not in entry
    assert client.get("/api/admin/managed-skills").status_code == 403


def test_client_cannot_declare_trial_passed_or_supply_admin_identity(setup):
    service, _, actors, *_ = setup
    version, _ = published(setup)
    client = client_for(service, actors["admin"])
    response = client.post(
        "/api/admin/managed-skills/publish",
        json={
            "skillPin": version.skill_pin.model_dump(),
            "expectedRevision": 2,
            "expectedStateRevision": 4,
            "trialPassed": True,
        },
    )
    assert response.status_code == 422
    response = client.post(
        "/api/admin/managed-skills/trial",
        json={
            "skillPin": version.skill_pin.model_dump(),
            "sessionId": "owned",
            "message": "synthetic",
            "idempotencyKey": "trial",
            "actorId": "admin",
            "inputPath": "C:/private",
        },
    )
    assert response.status_code == 422


def test_admin_list_preserves_published_and_compatibility_states_separately(setup):
    service, _, actors, *_ = setup
    version, skill = published(setup)
    response = client_for(service, actors["admin"]).get("/api/admin/managed-skills")
    assert response.status_code == 200
    entry = response.json()["entries"][0]
    assert entry["skill"]["active_revision"] == version.skill_pin.revision
    assert entry["versions"][0]["state"]["status"] == "published"
    assert entry["versions"][0]["state"]["compatibility"] == "ready"
    assert entry["grants"] == []


def test_feature_off_closes_both_surfaces(setup):
    service, _, actors, _, _, settings = setup
    settings["enabled"] = False
    client = client_for(service, actors["admin"])
    assert client.get("/api/chat/managed-skills").status_code == 404
    assert client.get("/api/admin/managed-skills").status_code == 404


def test_administrative_routes_use_existing_session_capabilities():
    dependencies = {
        route.path: {dependency.call for dependency in route.dependant.dependencies}
        for route in routes.router.routes
    }
    assert routes._read in dependencies["/api/admin/managed-skills"]
    for path in (
        "register-official",
        "import-zip",
        "import-github",
        "bind-adapter",
        "check",
        "publish",
        "trial",
    ):
        assert routes._write in dependencies[f"/api/admin/managed-skills/{path}"]
    assert routes._grant in dependencies["/api/admin/managed-skills/{skill_id}/grants"]


def test_invalid_grant_period_is_rejected_without_mutation(setup):
    service, store, actors, *_ = setup
    _, skill = published(setup)
    response = client_for(service, actors["admin"]).put(
        f"/api/admin/managed-skills/{skill.skill_id}/grants",
        json={
            "expectedRevision": skill.revision,
            "subjects": [
                {
                    "subjectType": "USER",
                    "subjectId": "employee",
                    "validFrom": "2026-10-23T00:00:00Z",
                    "validUntil": "2026-10-22T00:00:00Z",
                }
            ],
        },
    )
    assert (
        response.status_code == 400 and response.json()["detail"]["code"] == "skill_grants_invalid"
    )
    assert store.list_grants(skill.skill_id) == ()
