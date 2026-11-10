#!/usr/bin/env python3
"""Build one real governed V4 snapshot and its four production export formats.

The input is the JSON emitted by ``verify_standard_sales_reports.py``.  The
script re-executes the selected report through the production Oracle tool and
five-layer coordinator, proves its primary KPI values equal the read-only
reconciliation record, then renders HTML/PDF/XLSX/CSV from that one validated
V4 closure. Logistics runs are explicitly local candidate acceptance only.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from typing import Any

import fitz
from openpyxl import load_workbook


REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
for path in (REPO_ROOT, API_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.application.data_services.analytics_data_profile_registry import (  # noqa: E402
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.data_services.analytics_data_quality_gate_registry import (  # noqa: E402
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.application.data_services.analytics_source_binding_registry import (  # noqa: E402
    FileSystemAnalyticsSourceBindingRegistry,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2  # noqa: E402
from app.application.orchestration.current_orchestration_runtime import (  # noqa: E402
    CurrentOrchestrationRuntime,
)
from app.application.orchestration.governed_analytics_chat_primary import (  # noqa: E402
    request_catalog_for_execution_input,
)
from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2  # noqa: E402
from app.application.analysis.governed_logistics_analysis import (  # noqa: E402
    GovernedLogisticsAnalysisCoordinator,
)
from app.application.analysis.governed_sales_analysis import (  # noqa: E402
    GovernedSalesAnalysisCoordinator,
)
from app.application.delivery.governed_sales_delivery import (  # noqa: E402
    GovernedStandardDeliveryCoordinator,
)
from app.application.reporting.governed_standard_report_coordinator import (  # noqa: E402
    GovernedStandardReportCoordinator,
    GovernedStandardReportRuntimeInput,
    _metric_sources,
)
from app.application.data_services.lf_runtime_closure import (  # noqa: E402
    ExactLfRuntimeClosureProvider,
    LfOracleSchemaFingerprintPreflight,
)
from app.application.execution.plan_executor import PlanExecutor  # noqa: E402
from app.application.reporting.report_service import ReportService  # noqa: E402
from app.application.delivery.report_snapshot_v4_export import (  # noqa: E402
    ReportSnapshotV4ExportService,
)
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy  # noqa: E402
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2  # noqa: E402
from app.core.app_config import get_app_config  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.domain.query_routing.hashing import canonical_sha256  # noqa: E402
from app.domain.query_routing.query_envelope import (  # noqa: E402
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)
from app.domain.query_routing.route_plan import (  # noqa: E402
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef as RouteRequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant  # noqa: E402
from app.domain.reporting.render_model import REPORT_LIMITATION_MESSAGES  # noqa: E402
from app.domain.reporting.request_plan_v1 import (  # noqa: E402
    ReportRequestPlanV1,
    ReportingPeriodRequestV1,
    StandardReportRequestV1,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1  # noqa: E402
from app.infrastructure.db.factory import build_sql_executor  # noqa: E402
from app.infrastructure.db.oracle_executor import OracleSqlExecutor  # noqa: E402
from app.infrastructure.persistence.db import (  # noqa: E402
    init_db,
    make_engine,
    make_session_factory,
)
from app.infrastructure.persistence.sqlite_report_schedule_store import (  # noqa: E402
    SqliteReportScheduleStore,
)
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore  # noqa: E402
from app.infrastructure.reporting.pdf_renderer import PdfReportRenderer  # noqa: E402


SALES_QUERY_IDS = (
    "sales_order_count_by_month",
    "sales_amount_total_by_month",
    "sales_actual_payable_by_month",
)
LOGISTICS_QUERY_IDS = (
    "shipment_count_by_outbound_month",
    "delivery_quantity_total_by_outbound_month",
)


@dataclass(frozen=True, slots=True)
class _FamilyConfig:
    slug: str
    label: str
    report_family_id: str
    db_slot: str
    query_ids: tuple[str, ...]
    reconciliation_schema_version: str
    manifest_schema_version: str
    template_id: str
    template_version: str


_FAMILIES = {
    "sales": _FamilyConfig(
        slug="sales",
        label="销售",
        report_family_id="sales_standard_v1",
        db_slot="sales_db",
        query_ids=SALES_QUERY_IDS,
        reconciliation_schema_version="standard-sales-report-reconciliation.v1",
        manifest_schema_version="standard-sales-four-format-acceptance.v1",
        template_id="sales_analysis_v1",
        template_version="2.6.1",
    ),
    "logistics": _FamilyConfig(
        slug="logistics",
        label="物流",
        report_family_id="logistics_standard_v1",
        db_slot="express_db",
        query_ids=LOGISTICS_QUERY_IDS,
        reconciliation_schema_version="standard-logistics-report-reconciliation.v1",
        manifest_schema_version="standard-logistics-four-format-candidate-acceptance.v1",
        template_id="logistics_operations_v1",
        template_version="1.0.1",
    ),
}


class _RecordingOrchestrationRuntime:
    """Record the real delegated Execution budget without changing its behavior."""

    def __init__(self, delegate: CurrentOrchestrationRuntime) -> None:
        self._delegate = delegate
        self.execution_run: dict[str, Any] | None = None

    async def execute_v2(self, plan, *args, **kwargs):
        started = perf_counter()
        batch = await self._delegate.execute_v2(plan, *args, **kwargs)
        self.execution_run = {
            "execution_id": plan.execution_id,
            "plan_node_count": len(plan.nodes),
            "plan_max_calls": plan.max_calls,
            "plan_max_elapsed_ms": plan.max_elapsed_ms,
            "execution_wall_elapsed_ms": round((perf_counter() - started) * 1000, 3),
            "reported_budget_elapsed_ms": batch.budget_usage.elapsed_ms,
            "max_parallel_nodes": batch.dependency_summary.max_parallel_nodes,
            "batch_status": batch.status,
        }
        return batch

    def release(self, agent_run_id: str) -> None:
        self._delegate.release(agent_run_id)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", choices=tuple(_FAMILIES), default="sales")
    parser.add_argument("--reconciliation", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--period", choices=("day", "week", "month"), default="month")
    return parser.parse_args()


def load_reconciliation(
    path: Path,
    period: str,
    *,
    family: _FamilyConfig,
) -> dict[str, Any]:
    record = json.loads(path.read_text(encoding="utf-8"))
    unsigned = dict(record)
    recorded_hash = unsigned.pop("record_hash", None)
    if (
        record.get("schema_version") != family.reconciliation_schema_version
        or record.get("family") != family.slug
        or record.get("readonly") is not True
        or record.get("all_match") is not True
        or period not in record.get("periods", {})
        or record["periods"][period].get("all_match") is not True
        or recorded_hash != canonical_sha256(unsigned)
    ):
        raise ValueError(
            f"{family.slug} reconciliation record is incomplete or invalid"
        )
    if tuple(record.get("query_ids", ())) != family.query_ids:
        raise ValueError(f"{family.slug} reconciliation query closure changed")
    return record


def load_sales_reconciliation(path: Path, period: str) -> dict[str, Any]:
    """Keep the original sales-only loader available to existing callers."""

    return load_reconciliation(path, period, family=_FAMILIES["sales"])


def _build_grant(
    record: dict[str, Any], *, request_id: str, now: datetime
) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id=f"grant:{request_id}",
        request_id=request_id,
        trace_id=request_id,
        actor_id="acceptance-owner",
        role="owner",
        authorization_mode="enforce",
        authorization_revision=1,
        workspace="business",
        capability_registry_version="capability-registry.v1",
        data_profile_version=record["data_profile_version"],
        source_binding_version=record["source_binding_version"],
        requested_goal_types=(
            "business.descriptive_analysis",
            "delivery.report_request",
        ),
        authorized_goal_types=(
            "business.descriptive_analysis",
            "delivery.report_request",
        ),
        authorized_capability_ids=("descriptive_analytics", "report_generation"),
        authorized_source_ids=(record["source_id"],),
        row_policy_refs=("row-policy:admin-smoke-v1",),
        field_policy_refs=("field-policy:admin-smoke-v1",),
        scope_outcome="full",
        issued_at=now - timedelta(minutes=1),
        expires_at=now + timedelta(hours=2),
    )


def _build_request_closure(
    record: dict[str, Any],
    period: str,
    *,
    family: _FamilyConfig,
    request_id: str,
    grant: AuthorizedScopeGrant,
    now: datetime,
) -> tuple[QueryEnvelope, RoutePlan, ReportRequestPlanV1, Any]:
    window = record["periods"][period]["primary"]
    start = datetime.fromisoformat(window["start_at"])
    end = datetime.fromisoformat(window["end_at_exclusive"])
    envelope = QueryEnvelope(
        request_context=RequestContext(
            request_id=request_id,
            trace_id=request_id,
            root_span_id=f"span:{request_id}",
            received_at=now,
        ),
        actor_context=ActorContext(
            actor_id=grant.actor_id,
            role=grant.role,
            authorization_revision=grant.authorization_revision,
            auth_session_id=f"session:{request_id}",
            identity_version="identity-role.v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id=f"conversation:{request_id}",
            message_store_revision=1,
        ),
        query_input=QueryInput(
            raw_query=f"生成{family.label}{period}报",
            locale="zh-CN",
            timezone="Asia/Shanghai",
        ),
        workspace_preference="business",
        requested_resources=RequestedResources(),
        delivery_preference=DeliveryPreference(
            mode="report",
            stream=False,
            export_formats=("pdf", "xlsx"),
        ),
        runtime_snapshot=RuntimeSnapshot(
            release_id=record["release_id"],
            configuration_version=family.manifest_schema_version,
            capability_registry_version=grant.capability_registry_version,
            standard_business_model_version="analytics-registry.v1",
            data_profile_version=grant.data_profile_version,
            source_binding_version=grant.source_binding_version,
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=False,
        ),
    )
    envelope_hash = canonical_sha256(envelope)
    route = RoutePlan(
        route_plan_id=f"route:{request_id}",
        revision=1,
        disposition="proceed",
        request_ref=RouteRequestRef(
            request_id=request_id,
            trace_id=request_id,
            query_envelope_hash=envelope_hash,
            context_packet_id=f"context:{request_id}",
            context_packet_revision=1,
        ),
        query_resolution=QueryResolution(
            effective_query=envelope.query_input.raw_query,
            dialogue_act="request_report",
            conversation_action="new_query",
            relation_type="standalone",
        ),
        goals=(
            GoalSpec(
                goal_id=f"goal:{request_id}",
                ordinal=1,
                domain="business",
                goal_type="delivery.report_request",
                objective=envelope.query_input.raw_query,
                standalone_query=envelope.query_input.raw_query,
                confidence=1.0,
                reason_codes=("STANDARD_REPORT_ACCEPTANCE",),
            ),
        ),
        scope=RouteScope(
            scope_intent=ScopeIntent(
                requested_resource_refs=RequestedResources(),
                derivation="deterministic_slot",
            ),
            authorized_scope_grant_ref=grant.to_ref(),
            scope_outcome="full",
        ),
        delivery_intent=envelope.delivery_preference,
        policy_summary=PolicySummary(
            semantic_confidence=1.0,
            deterministic_rule_hits=("STANDARD_REPORT_ACCEPTANCE",),
            goal_registry_version="goal-registry.v1",
            slot_schema_version="report-request-plan.v1",
            policy_snapshot_version="lf-aggregate-access.2026-08-24.v1",
        ),
    )
    profile_ref = VersionedArtifactRefV1(
        artifact_id=f"report-profile:{family.report_family_id}:{period}",
        artifact_schema_version="report-profile.v1",
        revision=1,
        artifact_hash=canonical_sha256(
            {"family": family.report_family_id, "granularity": period, "revision": 1}
        ),
    )
    report_request = StandardReportRequestV1(
        report_family_id=family.report_family_id,
        main_period=ReportingPeriodRequestV1(
            period_type=period,
            period_start=start.date(),
            period_end=(end - timedelta(microseconds=1)).date(),
        ),
        period_mode="completed",
        timezone="Asia/Shanghai",
        locale="zh-CN",
        report_profile_ref=profile_ref,
    )
    report_plan = ReportRequestPlanV1(
        report_request_plan_id=f"report-request-plan:{request_id}",
        request_id=request_id,
        trace_id=request_id,
        query_envelope_ref=VersionedArtifactRefV1(
            artifact_id=request_id,
            artifact_schema_version="query-envelope.v1",
            revision=1,
            artifact_hash=envelope_hash,
        ),
        route_plan_ref=VersionedArtifactRefV1(
            artifact_id=route.route_plan_id,
            artifact_schema_version="route-plan.v1",
            revision=route.revision,
            artifact_hash=canonical_sha256(route),
        ),
        report_goal_id=route.goals[0].goal_id,
        request=report_request,
    )
    packet = SimpleNamespace(
        envelope=SimpleNamespace(agent_run_id=f"agent-run:{request_id}")
    )
    return envelope, route, report_plan, packet


def _oracle_executor(
    settings: Settings,
    *,
    family: _FamilyConfig,
) -> tuple[OracleSqlExecutor, Any]:
    app_config = get_app_config()
    routing = build_sql_executor(settings, app_config)
    executors = getattr(routing, "_executors", {})
    oracle = executors.get(family.db_slot)
    if type(oracle) is not OracleSqlExecutor:
        raise RuntimeError(
            f"configured production {family.slug} Oracle executor is unavailable"
        )
    return oracle, app_config


async def _generate(
    record: dict[str, Any],
    period: str,
    database_path: Path,
    *,
    family: _FamilyConfig,
):
    now = datetime.now(UTC).replace(microsecond=0)
    request_id = f"acceptance:{family.slug}:{period}:{record['record_hash'][:20]}"
    grant = _build_grant(record, request_id=request_id, now=now)
    envelope, route, report_plan, packet = _build_request_closure(
        record,
        period,
        family=family,
        request_id=request_id,
        grant=grant,
        now=now,
    )
    bootstrap_oracle, _ = _oracle_executor(Settings(), family=family)
    lf_root = API_ROOT / "data" / "analytics-runtime" / "lf-acceptance"
    bootstrap_preflight = LfOracleSchemaFingerprintPreflight(
        readonly_connection_for_source=(
            lambda _source_id: bootstrap_oracle.readonly_metadata_connection()
        )
    )
    bootstrap_closures = ExactLfRuntimeClosureProvider(
        profile_registry=FileSystemAnalyticsDataProfileRegistry(
            lf_root / "data-profiles"
        ),
        source_binding_registry=FileSystemAnalyticsSourceBindingRegistry(
            lf_root / "source-bindings"
        ),
        data_quality_gate_registry=FileSystemAnalyticsDataQualityGateRegistry(
            lf_root / "quality-gates"
        ),
        schema_preflight=bootstrap_preflight,
    )
    resolved = tuple(
        bootstrap_closures.resolve(
            query_id=query_id,
            scope_grant=grant,
            request_id=request_id,
            now=now,
        )
        for query_id in family.query_ids
    )
    _, execution_catalog = _metric_sources(
        request_plan=report_plan,
        closures=resolved,
        grant=grant,
        query_ids=family.query_ids,
    )
    oracle = OracleSqlExecutor(bootstrap_oracle._config, catalog=execution_catalog)
    closure_provider = ExactLfRuntimeClosureProvider(
        profile_registry=FileSystemAnalyticsDataProfileRegistry(
            lf_root / "data-profiles"
        ),
        source_binding_registry=FileSystemAnalyticsSourceBindingRegistry(
            lf_root / "source-bindings"
        ),
        data_quality_gate_registry=FileSystemAnalyticsDataQualityGateRegistry(
            lf_root / "quality-gates"
        ),
        schema_preflight=LfOracleSchemaFingerprintPreflight(
            readonly_connection_for_source=(
                lambda _source_id: oracle.readonly_metadata_connection()
            )
        ),
    )
    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=request_catalog_for_execution_input,
        executor=oracle,
        runtime_closure_provider=closure_provider,
    )
    orchestration = _RecordingOrchestrationRuntime(
        CurrentOrchestrationRuntime(PlanExecutor([], tools_v2=(tool,)))
    )
    engine = make_engine(f"sqlite:///{database_path.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    reports = SqliteReportStore(sessions)
    coordinator = GovernedStandardReportCoordinator(
        orchestration=orchestration,
        closure_provider=closure_provider,
        analysis_coordinator=(
            GovernedLogisticsAnalysisCoordinator
            if family.slug == "logistics"
            else GovernedSalesAnalysisCoordinator
        )(
            strategy=StructuralAnalysisStrategy(),
            verifier=ClaimVerifierV2(),
            snapshot_builder=VerifiedSnapshotBuilderV2(),
        ),
        delivery_coordinator=GovernedStandardDeliveryCoordinator(),
        report_service=ReportService(reports, release_id=record["release_id"]),
        audit_store=SqliteReportScheduleStore(sessions),
        organization_id="acceptance",
        governed_logistics_reports_v1_enabled=family.slug == "logistics",
    )
    try:
        result = await coordinator.generate(
            runtime_input=GovernedStandardReportRuntimeInput(
                query_envelope=envelope,
                context_packet=packet,
                route_plan=route,
            ),
            grant=grant,
            report_request_plan=report_plan,
        )
        if orchestration.execution_run is None:
            raise RuntimeError("standard report execution timing was not recorded")
        return result, orchestration.execution_run
    finally:
        engine.dispose()


def _visible_xlsx_text(content: bytes) -> str:
    workbook = load_workbook(BytesIO(content), data_only=True, read_only=True)
    try:
        return "\n".join(
            str(cell)
            for sheet in workbook.worksheets
            for row in sheet.iter_rows(values_only=True)
            for cell in row
            if cell is not None
        )
    finally:
        workbook.close()


def _pdf_page_text_evidence(content: bytes) -> tuple[str, dict[str, Any]]:
    with fitz.open(stream=content, filetype="pdf") as document:
        page_texts = [page.get_text() for page in document]
    if not page_texts or any(not "".join(text.split()) for text in page_texts):
        raise ValueError("PDF contains an empty page")
    if any("\ufffd" in text or "锟斤拷" in text for text in page_texts):
        raise ValueError("PDF extracted text contains a replacement or mojibake marker")
    return "\n".join(page_texts), {
        "page_count": len(page_texts),
        "all_pages_have_text": True,
        "pages": [
            {
                "page": index,
                "visible_characters": len("".join(text.split())),
                "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
            }
            for index, text in enumerate(page_texts, start=1)
        ],
    }


def _visible_cell(value: Any, *, html: bool = False) -> str:
    if value is None:
        return "—" if html else ""
    return " ".join(str(value).split())


def _expected_table_blocks(model, *, html: bool = False):
    return tuple(
        (
            _visible_cell(table.title),
            tuple(_visible_cell(column) for column in table.columns),
            tuple(
                tuple(_visible_cell(cell, html=html) for cell in row)
                for row in table.rows
            ),
        )
        for table in model.tables
    )


class _HtmlTableBlockParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, tuple[str, ...], tuple[tuple[str, ...], ...]]] = []
        self._depth = 0
        self._block: dict[str, Any] | None = None
        self._capture: str | None = None
        self._text: list[str] = []
        self._row: list[str] | None = None
        self._row_is_header = False
        self.logical_page_count = 0
        self.page_footer_count = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        self._depth += 1
        classes = dict(attrs).get("class", "").split()
        if tag == "section" and "report-page" in classes:
            self.logical_page_count += 1
        elif tag == "footer" and {"page-footer", "cover-footer"}.intersection(classes):
            self.page_footer_count += 1
        if tag == "article" and "table-block" in classes and self._block is None:
            self._block = {
                "depth": self._depth,
                "title": "",
                "columns": (),
                "rows": [],
            }
        if self._block is None:
            return
        if tag == "h3" and not self._block["title"]:
            self._capture, self._text = "title", []
        elif tag == "tr":
            self._row, self._row_is_header = [], False
        elif tag in {"th", "td"} and self._row is not None:
            self._capture, self._text = "cell", []
            self._row_is_header = self._row_is_header or tag == "th"

    def handle_data(self, data: str) -> None:
        if self._capture is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._block is not None:
            if tag == "h3" and self._capture == "title":
                self._block["title"] = _visible_cell("".join(self._text))
                self._capture = None
            elif tag in {"th", "td"} and self._capture == "cell":
                assert self._row is not None
                self._row.append(_visible_cell("".join(self._text)))
                self._capture = None
            elif tag == "tr" and self._row is not None:
                values = tuple(self._row)
                if self._row_is_header:
                    self._block["columns"] = values
                else:
                    self._block["rows"].append(values)
                self._row = None
            if tag == "article" and self._block["depth"] == self._depth:
                self.blocks.append(
                    (
                        self._block["title"],
                        self._block["columns"],
                        tuple(self._block["rows"]),
                    )
                )
                self._block = None
        self._depth -= 1


def _assert_frozen_table_coverage(model, artifacts: dict[str, bytes]) -> dict[str, Any]:
    expected_plain = _expected_table_blocks(model)
    expected_html = _expected_table_blocks(model, html=True)

    parser = _HtmlTableBlockParser()
    parser.feed(artifacts["html"].decode("utf-8"))
    if Counter(parser.blocks) != Counter(expected_html):
        raise ValueError("HTML does not contain the exact frozen table closure")
    if (
        parser.logical_page_count < 1
        or parser.page_footer_count != parser.logical_page_count
    ):
        raise ValueError(
            "HTML logical pages and page footers do not form one exact closure"
        )

    expected_csv = Counter(
        (title, str(row_number), column, value)
        for title, columns, rows in expected_plain
        for row_number, row in enumerate(rows, start=1)
        for column, value in zip(columns, row, strict=True)
    )
    csv_rows = list(csv.reader(StringIO(artifacts["csv"].decode("utf-8-sig"))))
    table_titles = {table[0] for table in expected_plain}
    actual_csv = Counter(
        (row[1], row[2], row[3], _visible_cell(row[4]))
        for row in csv_rows[1:]
        if len(row) >= 5 and row[1] in table_titles
    )
    if actual_csv != expected_csv:
        raise ValueError("CSV does not contain the exact frozen table-cell closure")

    workbook = load_workbook(BytesIO(artifacts["xlsx"]), data_only=True, read_only=True)
    try:
        sheets = [
            [
                tuple(_visible_cell(value) for value in row)
                for row in sheet.iter_rows(values_only=True)
            ]
            for sheet in workbook.worksheets
        ]
    finally:
        workbook.close()
    used_positions: set[tuple[int, int]] = set()
    for title, columns, rows in expected_plain:
        match = next(
            (
                (sheet_index, row_index)
                for sheet_index, sheet in enumerate(sheets)
                for row_index in range(max(0, len(sheet) - len(rows) - 1))
                if (sheet_index, row_index) not in used_positions
                and sheet[row_index][:1] == (title,)
                and sheet[row_index + 1][: len(columns)] == columns
                and tuple(
                    item[: len(columns)]
                    for item in sheet[row_index + 2 : row_index + 2 + len(rows)]
                )
                == rows
            ),
            None,
        )
        if match is None:
            raise ValueError(f"XLSX omits frozen table block: {title}")
        used_positions.add(match)

    return {
        "frozen_table_count": len(expected_plain),
        "frozen_table_rows": sum(len(table[2]) for table in expected_plain),
        "frozen_table_cells": sum(
            len(row) for table in expected_plain for row in table[2]
        ),
        "html_exact": True,
        "csv_exact": True,
        "xlsx_exact": True,
        "html_logical_page_count": parser.logical_page_count,
        "html_page_footer_count": parser.page_footer_count,
    }


def _assert_pdf_pagination(
    pdf_pages: dict[str, Any], table_coverage: dict[str, Any]
) -> None:
    if pdf_pages["page_count"] != table_coverage["html_logical_page_count"]:
        raise ValueError(
            "PDF physical page count differs from the HTML logical page count"
        )
    pdf_pages["matches_html_logical_page_count"] = True


def _assert_reconciled_kpis(
    record: dict[str, Any], period: str, export_set
) -> dict[str, Any]:
    expected = {
        metric_id: item["catalog"]
        for metric_id, item in record["periods"][period]["primary"]["metrics"].items()
    }
    actual = {
        item.metric_id: item.raw_decimal_string for item in export_set.render_model.kpis
    }
    if actual != expected:
        raise ValueError(
            f"V4 primary KPIs differ from reconciliation: {actual!r} != {expected!r}"
        )
    visible: dict[str, str] = {}
    for artifact in export_set.artifacts:
        if artifact.format == "pdf":
            visible[artifact.format], pdf_pages = _pdf_page_text_evidence(
                artifact.content
            )
        elif artifact.format == "xlsx":
            visible[artifact.format] = _visible_xlsx_text(artifact.content)
        else:
            visible[artifact.format] = artifact.content.decode(
                "utf-8-sig" if artifact.format == "csv" else "utf-8"
            )
    display = {
        item.metric_id: item.display_value for item in export_set.render_model.kpis
    }
    for report_format, text in visible.items():
        values = expected if report_format == "xlsx" else display
        missing = [value for value in values.values() if value not in text]
        if missing:
            raise ValueError(f"{report_format} omits reconciled KPI values: {missing}")
    limitation_messages = {
        item.code: REPORT_LIMITATION_MESSAGES.get(item.code, item.message)
        for item in export_set.snapshot.limitations
    }
    for report_format, text in visible.items():
        leaked_codes = [code for code in limitation_messages if code in text]
        missing_messages = [
            message for message in limitation_messages.values() if message not in text
        ]
        if leaked_codes or missing_messages:
            raise ValueError(
                f"{report_format} limitation presentation mismatch: "
                f"codes={leaked_codes}, messages={missing_messages}"
            )
    artifacts = {item.format: item.content for item in export_set.artifacts}
    table_coverage = _assert_frozen_table_coverage(
        export_set.render_model,
        artifacts,
    )
    _assert_pdf_pagination(pdf_pages, table_coverage)
    return {
        "expected_primary_exact": expected,
        "v4_primary_exact": actual,
        "display_values": display,
        "all_formats_contain_all_primary_kpis": True,
        "frozen_table_coverage": table_coverage,
        "pdf_text_evidence": pdf_pages,
        "limitation_presentation": {
            "source_codes": sorted(limitation_messages),
            "display_messages": list(dict.fromkeys(limitation_messages.values())),
            "all_formats_hide_source_codes": True,
            "all_formats_include_display_messages": True,
        },
    }


def _write_outputs(
    record_path: Path,
    output_dir: Path,
    period: str,
    result,
    *,
    family: _FamilyConfig,
    root_env_sha256: str,
    root_logistics_flag: bool,
    execution_run: dict[str, Any],
) -> None:
    record = load_reconciliation(record_path, period, family=family)
    snapshot = result.report_snapshot
    export_set = ReportSnapshotV4ExportService(
        pdf_renderer=PdfReportRenderer()
    ).render_frozen(snapshot)
    model = export_set.render_model
    if (
        model.renderer_version != "report-renderer-2.4.1"
        or model.template_id != family.template_id
        or model.template_version != family.template_version
    ):
        raise ValueError(
            "four-format render identity is not the approved acceptance version"
        )
    comparison = _assert_reconciled_kpis(record, period, export_set)
    output_dir.mkdir(parents=True, exist_ok=True)
    files: list[dict[str, Any]] = []
    for artifact in export_set.artifacts:
        path = output_dir / f"{family.slug}-{period}.{artifact.format}"
        path.write_bytes(artifact.content)
        files.append(
            {
                "path": path.name,
                "format": artifact.format,
                "media_type": artifact.media_type,
                "bytes": len(artifact.content),
                "sha256": sha256(artifact.content).hexdigest(),
                "snapshot_content_hash": artifact.snapshot_content_hash,
                "render_input_hash": artifact.render_input_hash,
            }
        )
    snapshot_path = output_dir / "report-snapshot-v4.json"
    snapshot_path.write_text(
        json.dumps(snapshot.model_dump(mode="json"), ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    manifest: dict[str, Any] = {
        "schema_version": family.manifest_schema_version,
        "family": family.slug,
        "period": period,
        "production_execution": True,
        "logistics_enabled": family.slug == "logistics",
        "reconciliation": {
            "path": record_path.as_posix(),
            "record_hash": record["record_hash"],
        },
        "snapshot": {
            "path": snapshot_path.name,
            "report_snapshot_id": snapshot.report_snapshot_id,
            "revision": snapshot.revision,
            "content_hash": snapshot.content_hash,
            "report_family": snapshot.report_family,
        },
        "content_comparison": comparison,
        "render_identity": {
            "renderer_version": model.renderer_version,
            "template_id": model.template_id,
            "template_version": model.template_version,
            "render_input_hash": model.render_input_hash,
        },
        "execution_run": execution_run,
        "artifacts": files,
    }
    if family.slug == "logistics":
        manifest.update(
            {
                "candidate": True,
                "local_acceptance": True,
                "root_flags_unchanged": True,
                "root_env_sha256": root_env_sha256,
                "root_governed_logistics_reports_v1": root_logistics_flag,
                "isolated_coordinator_logistics_enabled": True,
                "controlled_identity": {
                    "actor_id": "acceptance-owner",
                    "authorization_persistence": "request-local-only",
                    "authorized_source_ids": [record["source_id"]],
                    "formal_rbac_modified": False,
                },
                "service_started": False,
                "worker_started": False,
                "profile_or_binding_published": False,
            }
        )
    manifest["manifest_hash"] = canonical_sha256(manifest)
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    args = _parse_args()
    family = _FAMILIES[args.family]
    record = load_reconciliation(args.reconciliation, args.period, family=family)
    root_env_path = REPO_ROOT / ".env"
    root_env_sha256 = sha256(root_env_path.read_bytes()).hexdigest()
    root_logistics_flag = Settings().flags.governed_logistics_reports_v1
    if family.slug == "logistics" and root_logistics_flag:
        raise ValueError(
            "logistics candidate acceptance requires the root flag to remain false"
        )
    with TemporaryDirectory(
        prefix=f"{family.slug}-four-format-acceptance-"
    ) as temp_dir:
        result, execution_run = asyncio.run(
            _generate(
                record,
                args.period,
                Path(temp_dir) / "acceptance.db",
                family=family,
            )
        )
        if sha256(root_env_path.read_bytes()).hexdigest() != root_env_sha256:
            raise RuntimeError("root .env changed during local acceptance")
        _write_outputs(
            args.reconciliation,
            args.output_dir,
            args.period,
            result,
            family=family,
            root_env_sha256=root_env_sha256,
            root_logistics_flag=root_logistics_flag,
            execution_run=execution_run,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
