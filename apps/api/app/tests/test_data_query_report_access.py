"""Saved report actions retain the same live sales-rule restrictions."""

from types import SimpleNamespace

import pytest

from app.application.data_services.data_platform_runtime import CurrentDataQueryRuleAccess
from app.application.data_services.lf_runtime_closure import LF_SALES_PROFILE_REF
from app.application.access.report_artifact_scope_authorizer import (
    ReportArtifactScopeAuthorizer,
    ReportArtifactScopeDenied,
)
from app.tests.test_report_in_app_delivery import _actor
from app.tests.test_report_snapshot_v4_projection import _v4
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1


def lf_report():
    values = _v4()[0].model_dump(exclude={"schema_version", "content_hash"})
    refs = (LF_SALES_PROFILE_REF,)
    values["data_profile_refs"] = refs
    runtime = values["runtime_ref"]
    runtime.pop("schema_version")
    runtime.pop("lineage_hash")
    runtime["runtime_data_profile_refs"] = refs
    values["runtime_ref"] = RuntimeLineageRefV1.build(**runtime)
    return ReportSnapshotV4.freeze(**values)


@pytest.mark.parametrize("action", ["report.list", "report.preview", "report.export"])
def test_saved_report_rechecks_rules_and_audits_without_executing_sql(action):
    actor = _actor("reader")
    report = lf_report()
    records, required = [], []
    revoked = False

    def require(**values):
        required.append(values["rule_id"])
        if revoked:
            raise PermissionError("revoked rule")

    access = CurrentDataQueryRuleAccess(
        identities=object(),
        capabilities=SimpleNamespace(resolve_actor=lambda _: actor),
        rules=SimpleNamespace(require_query=require),
        record_access=lambda **row: records.append(row),
    )
    authorizer = ReportArtifactScopeAuthorizer(
        SimpleNamespace(is_currently_authorized=lambda **_: True)
    )
    authorizer.attach_query_access_guard(access.require_report_artifact)
    authorizer.require_current_scope(actor=actor, snapshot=report, action=action)
    assert set(required) == {ref.metric_id for ref in report.metric_definition_versions}
    assert all(row["stage"] == "report_artifact" and row["outcome"] == "allowed" for row in records)
    revoked = True
    with pytest.raises(ReportArtifactScopeDenied):
        authorizer.require_current_scope(actor=actor, snapshot=report, action=action)
    assert records[-1]["outcome"] == "denied"


def test_saved_report_keeps_existing_scope_denial_before_rule_guard():
    authorizer = ReportArtifactScopeAuthorizer(
        SimpleNamespace(is_currently_authorized=lambda **_: False)
    )
    authorizer.attach_query_access_guard(lambda *_: pytest.fail("denied scope must stop first"))
    with pytest.raises(ReportArtifactScopeDenied):
        authorizer.require_current_scope(
            actor=_actor("reader"), snapshot=_v4()[0], action="report.read"
        )


def test_sales_report_with_unregistered_metric_fails_closed():
    access = CurrentDataQueryRuleAccess(identities=object(), capabilities=object(), rules=object())
    report = SimpleNamespace(
        report_family="sales_standard_v1",
        data_profile_refs=(LF_SALES_PROFILE_REF,),
        metric_definition_versions=(SimpleNamespace(metric_id="unpublished_sales_metric"),),
    )
    with pytest.raises(PermissionError, match="data_query_rule_scope_unavailable"):
        access.require_report_artifact(_actor("reader"), report, "report.read")


def test_other_source_report_does_not_gain_lf_rules_from_a_shared_metric_name():
    access = CurrentDataQueryRuleAccess(identities=object(), capabilities=object(), rules=object())
    access.require_report_artifact(_actor("reader"), _v4()[0], "report.read")
