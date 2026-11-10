from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.config import FeatureFlags
from app.domain.skill_runtime.managed import ManagedSkillArtifactV1, ManagedSkillError
from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
from app.infrastructure.persistence.tables import UserActivityRow
from app.tests.test_managed_skill_api import client_for
from app.tests.test_managed_skill_catalog import run_record, setup as setup, successful_trial


CHECKS = ("goal", "values", "exceptions", "readability")


def prepared(setup):
    service, store, actors, *_ = setup
    version = service.register_official(actors["admin"], "meeting_minutes")
    state = successful_trial(service, store, actors, version)
    service._acceptance_enabled = lambda: True
    service._inspect_trial = lambda actor, run: None
    return service, store, actors, version, state


def review(service, actors, version, state, **changes):
    values = dict(
        run_id=state.trial_run_id,
        session_id="owned-session",
        expected_state_revision=state.revision,
        case_id="meeting-standard",
        expected_result="Known statements and explicit unknowns are retained.",
        decision="accepted",
        checks=CHECKS,
    )
    values.update(changes)
    return service.review_trial(actors["admin"], version.skill_pin, **values)


def test_success_is_not_acceptance_and_rejection_is_persisted(setup):
    service, store, actors, version, state = prepared(setup)
    with pytest.raises(ManagedSkillError, match="skill_acceptance_required"):
        service.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
        )
    state = review(service, actors, version, state, decision="rejected", checks=())
    assert state.trial_reviews[-1].reviewer_id == "admin"
    assert (
        store.get_version(version.skill_pin.skill_id, 1)[1].trial_reviews[-1].decision == "rejected"
    )
    state = review(service, actors, version, state)
    assert len(state.trial_reviews) == 2
    service.publish(
        actors["admin"],
        version.skill_pin,
        expected_revision=1,
        expected_state_revision=state.revision,
    )
    with store._sessions() as session:
        actions = [row.action for row in session.scalars(select(UserActivityRow))]
    assert "managed_skill.trial.review" in actions


def test_latest_rejection_revokes_old_acceptance_and_cas_rejects_stale(setup):
    service, _, actors, version, original = prepared(setup)
    state = review(service, actors, version, original)
    with pytest.raises(ManagedSkillError, match="skill_revision_conflict"):
        review(service, actors, version, original)
    state = review(service, actors, version, state, decision="rejected", checks=())
    with pytest.raises(ManagedSkillError, match="skill_acceptance_required"):
        service.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
        )


def test_review_requires_ownership_and_all_explicit_checks(setup):
    service, _, actors, version, state = prepared(setup)
    with pytest.raises(ManagedSkillError, match="skill_trial_not_succeeded"):
        review(service, actors, version, state, checks=("goal",))
    client = client_for(service, actors["admin"])
    body = dict(
        skillPin=version.skill_pin.model_dump(),
        runId=state.trial_run_id,
        sessionId="owned-session",
        expectedStateRevision=state.revision,
        caseId="case",
        expectedResult="expected",
        decision="accepted",
        checks=list(CHECKS),
    )
    assert (
        client.post(
            "/api/admin/managed-skills/review-trial", json={**body, "reviewerId": "other"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/admin/managed-skills/review-trial", json={**body, "checks": ["goal"]}
        ).status_code
        == 422
    )
    assert (
        client_for(service, actors["employee"])
        .post("/api/admin/managed-skills/review-trial", json=body)
        .status_code
        == 403
    )
    assert (
        client.post(
            "/api/admin/managed-skills/review-trial", json={**body, "sessionId": "other-session"}
        ).status_code
        == 404
    )
    response = client.post("/api/admin/managed-skills/review-trial", json=body)
    assert response.status_code == 200
    read = client.get(f"/api/admin/managed-skills/{version.skill_pin.skill_id}").json()["versions"][
        0
    ]
    assert read["acceptanceRequired"] and read["requiredAcceptanceCases"] == ["document"]


def test_off_preserves_old_publication_and_hides_review_mutation(setup):
    service, _, actors, version, state = prepared(setup)
    service._acceptance_enabled = lambda: False
    with pytest.raises(ManagedSkillError, match="skill_acceptance_disabled"):
        review(service, actors, version, state)
    service.publish(
        actors["admin"],
        version.skill_pin,
        expected_revision=1,
        expected_state_revision=state.revision,
    )
    assert FeatureFlags().office_trial_acceptance_v1 is False


def test_reauthorization_failure_prevents_publication(setup):
    service, _, actors, version, state = prepared(setup)
    state = review(service, actors, version, state)

    def revoked(actor, run):
        raise ManagedSkillError("skill_input_version_changed", status_code=409)

    service._inspect_trial = revoked
    with pytest.raises(ManagedSkillError, match="skill_input_version_changed"):
        service.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
        )


def test_table_requires_each_operation_and_full_copy_separately(setup):
    service, store, actors, *_ = setup
    version = service.register_official(actors["admin"], "table_processing")
    state = service.check(actors["admin"], version.skill_pin, expected_revision=1)
    service._acceptance_enabled = lambda: True
    plans = {}
    service._inspect_trial = lambda actor, run: plans[run.run_id]
    for operation, mode in [
        ("concat", "new_values"),
        ("enrich", "new_values"),
        ("reconcile", "new_values"),
        ("enrich", "baseline_copy"),
    ]:
        plan = OfficeWorkbookPlanV1.model_validate(
            {
                "operation": operation,
                "output_mode": mode,
                "write_mode": "fill_empty" if mode == "baseline_copy" else "append",
                "inputs": [
                    dict(
                        source_id=name,
                        role="baseline" if name == "a" and operation != "concat" else "source",
                        sheet="Sheet1",
                        header_row=1,
                        first_row=2,
                        last_row=4,
                        first_column=1,
                        last_column=2,
                    )
                    for name in ("a", "b")
                ],
                "keys": []
                if operation == "concat"
                else [dict(source_id="b", baseline_column="id", source_column="id")],
                "columns": []
                if operation == "concat"
                else [
                    dict(
                        source_id="b",
                        source_column="value",
                        output_column="result",
                        **({"baseline_column": "value"} if operation == "reconcile" else {}),
                    )
                ],
            }
        )
        run, _ = store.create_run(run_record(version.skill_pin, key=f"{operation}-{mode}"))
        for status in ("running", "verifying", "succeeded"):
            values = (
                {
                    "artifacts": (
                        ManagedSkillArtifactV1(
                            artifact_id="a",
                            filename="result.xlsx",
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            size_bytes=8,
                            sha256="c" * 64,
                            verified_content_hash="d" * 64,
                        ),
                    )
                }
                if status == "succeeded"
                else {}
            )
            run = store.transition_run(
                run.run_id,
                expected_revision=run.revision,
                status=status,
                now=datetime.now(UTC),
                **values,
            )
        plans[run.run_id] = plan
        state = store.update_version_state(
            state.model_copy(update={"trial_run_id": run.run_id, "revision": state.revision + 1}),
            expected_revision=state.revision,
            actor_id="admin",
        )
        state = review(service, actors, version, state)
        if mode != "baseline_copy":
            with pytest.raises(ManagedSkillError, match="skill_acceptance_required"):
                service.publish(
                    actors["admin"],
                    version.skill_pin,
                    expected_revision=1,
                    expected_state_revision=state.revision,
                )
    assert len({item.case_kind for item in state.trial_reviews}) == 4
    service.publish(
        actors["admin"],
        version.skill_pin,
        expected_revision=1,
        expected_state_revision=state.revision,
    )
