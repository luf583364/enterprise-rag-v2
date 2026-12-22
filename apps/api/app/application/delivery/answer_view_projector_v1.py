"""Pure Delivery view projection and attachment compatibility text."""

from __future__ import annotations

from datetime import date, datetime
import re

from app.application.delivery.delivery_planner_v1 import attachment_summary_parts
from app.application.delivery.knowledge_answer_blocks import ORDERED_ITEM_MARKER
from app.domain.agent_run.analysis_candidates import ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE
from app.domain.agent_run.attachment_document_template import (
    ATTACHMENT_TEMPLATE_VERSION,
    ATTACHMENT_OUTPUT_POLICY_VERSION,
    document_content,
)
from app.domain.agent_run.attachment_document_proposal import attachment_record_from_view
from app.domain.agent_run.analysis_output import (
    AnalysisOutputEnvelopeV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.answer_view_model import (
    ActionsBlockV1,
    AnswerViewModelV1,
    ArtifactBlockV1,
    ArtifactDescriptorV1,
    ChartBlockV1,
    ChartSeriesV1,
    CitationItemV2,
    CitationsBlockV1,
    DataTableBlockV1,
    DataTableCellV1,
    DataTableColumnV1,
    DataTableRowV1,
    DeliveryActionV1,
    DeliveryCapabilityV1,
    FindingItemV1,
    KeyFindingsBlockV1,
    LimitationItemV1,
    LimitationsBlockV1,
    MetricGridBlockV1,
    MetricItemV1,
    SummaryBlockV1,
)
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2, VerifiedClaimV2
from app.domain.agent_run.delivery_v1 import (
    ActionOptionsV1,
    ChartOptionsV1,
    CitationCatalogItemV1,
    CitationCatalogV1,
    CitationsOptionsV1,
    DataTableOptionsV1,
    DeliveryPlanResultV1,
    KeyFindingsOptionsV1,
    SummaryOptionsV1,
)
from app.domain.agent_run.delivery_ports import ServerCitationCatalogV1
from app.domain.query_routing.hashing import canonical_sha256

_NUMERIC_TYPES = {"integer", "decimal", "percentage", "currency"}
_CATEGORY_TYPES = {"string", "date", "datetime", "status"}


class DeterministicAnswerViewProjectorV1:
    """Render only values already bound by the Delivery plan."""

    def __init__(
        self,
        *,
        report_runtime_enabled: bool = False,
        attachment_document_template_enabled: bool = False,
    ) -> None:
        self._report_runtime_enabled = report_runtime_enabled
        self._attachment_document_template_enabled = attachment_document_template_enabled

    def project(
        self,
        result: DeliveryPlanResultV1,
        analysis_output: AnalysisOutputEnvelopeV1,
        snapshot: VerifiedAnalysisSnapshotV2,
        citation_catalog: CitationCatalogV1,
        *,
        server_citation_catalog: ServerCitationCatalogV1 | None = None,
    ) -> AnswerViewModelV1:
        plan = result.plan
        if plan is None or result.outcome not in {"planned", "planned_degraded"}:
            raise ValueError("Answer View projection requires a planned Delivery result")
        _validate_projection_inputs(plan, analysis_output, snapshot, citation_catalog)
        if (
            server_citation_catalog is not None
            and server_citation_catalog.public_catalog != citation_catalog
        ):
            raise ValueError("server Citation catalog does not match Delivery input")

        claims = {item.claim_id: item for item in snapshot.verified_claims}
        views = {item.data_view_id: item for item in analysis_output.verified_data_views}
        limitations = {item.limitation_id: item for item in analysis_output.limitations}
        catalog_by_id = {item.citation_id: item for item in citation_catalog.items}
        catalog_by_evidence = {item.evidence_id: item for item in citation_catalog.items}
        citations = tuple(
            CitationItemV2.model_validate(catalog_by_id[citation_id].model_dump())
            for citation_id in plan.citation_ids
        )
        table_block_by_view = {
            section.binding.data_view_ids[0]: _block_id(section.section_id)
            for section in plan.sections
            if section.kind == "data_table" and section.binding.data_view_ids
        }

        blocks = []
        artifact_descriptor: ArtifactDescriptorV1 | None = None
        for section in plan.sections:
            block_id = _block_id(section.section_id)
            section_citations = _citation_ids(
                section.binding.evidence_ids,
                catalog_by_evidence,
                plan.citation_ids,
            )
            common = {
                "block_id": block_id,
                "label": None
                if section.label_key == "delivery.answer"
                else _label(section.label_key, plan.locale),
                "order": section.order,
                "binding": section.binding,
                "citation_ids": section_citations,
            }
            if section.kind == "summary":
                options = section.options
                if not isinstance(options, SummaryOptionsV1):
                    raise ValueError("summary section options mismatch")
                selected = _bound_claims(section.binding.claim_ids, claims)[: options.max_claims]
                # Older plans bound the entire report to the summary. Preserve the
                # signed plan, but cite only evidence of the claims actually shown.
                visible = {ref.evidence_id for claim in selected for ref in claim.evidence_refs}
                if not visible.issubset(section.binding.evidence_ids):
                    raise ValueError("summary Claim Evidence is outside its section binding")
                common["citation_ids"] = tuple(
                    item for item in section_citations if catalog_by_id[item].evidence_id in visible
                )
                typed_document = any(document_content(item.text) for item in selected)
                body = "\n\n".join(
                    _document_text(item.text) for item in selected
                ) or _empty_summary(plan.locale)
                if not selected and section.label_key.startswith("delivery.attachment_"):
                    body = "—"
                if section.label_key in {
                    "delivery.attachment_conclusion",
                    "delivery.attachment_overview",
                }:
                    companion_label = (
                        "delivery.attachment_overview"
                        if section.label_key == "delivery.attachment_conclusion"
                        else "delivery.attachment_conclusion"
                    )
                    if (
                        selected
                        and not typed_document
                        and any(
                            other.label_key == companion_label and other.binding == section.binding
                            for other in plan.sections
                        )
                    ):
                        conclusion, overview = attachment_summary_parts(body)
                        body = (
                            overview
                            if section.label_key == "delivery.attachment_overview"
                            else conclusion
                        )
                if (
                    self._attachment_document_template_enabled
                    and not typed_document
                    and section.label_key == "delivery.attachment_overview"
                ):
                    body = _document_outline(body)
                blocks.append(SummaryBlockV1(**common, body=body))
            elif section.kind == "key_findings":
                options = section.options
                if not isinstance(options, KeyFindingsOptionsV1):
                    raise ValueError("key findings section options mismatch")
                selected = _bound_claims(section.binding.claim_ids, claims)[: options.max_items]
                if (
                    self._attachment_document_template_enabled
                    and plan.surface == "chat"
                    and selected
                    and all(claim.statement_kind == "recommendation" for claim in selected)
                    and all(
                        (content := document_content(claim.text)) is not None
                        and content.slot == "recommendation"
                        and claim.evidence_refs
                        for claim in selected
                    )
                    and all(
                        catalog_by_evidence[reference.evidence_id].source_type
                        == "temporary_attachment"
                        for claim in selected
                        for reference in claim.evidence_refs
                    )
                ):
                    # Preserve the verified source category in both typed UI and
                    # text-only history, independently of the candidate wording.
                    category = (
                        "补充建议"
                        if plan.locale.startswith("zh")
                        else "Supplementary recommendations"
                    )
                    audience = common["label"]
                    common["label"] = (
                        category
                        if audience == _label("delivery.attachment_actions", plan.locale)
                        else f"{category} · {audience}"
                    )
                blocks.append(
                    KeyFindingsBlockV1(
                        **common,
                        items=tuple(
                            FindingItemV1(
                                finding_id=_stable_id(
                                    "finding",
                                    {"block_id": block_id, "claim_id": claim.claim_id},
                                ),
                                text=(
                                    _inventory_finding_text(
                                        claim, catalog_by_evidence, server_citation_catalog
                                    )
                                    if claim.dimension_id
                                    else _document_text(claim.text)
                                    if document_content(claim.text)
                                    else _document_outline(
                                        claim.text, ordered=claim.statement_kind == "recommendation"
                                    )
                                    if self._attachment_document_template_enabled
                                    and section.label_key
                                    in {
                                        "delivery.attachment_core_findings",
                                        "delivery.attachment_actions",
                                    }
                                    else claim.text
                                ),
                                statement_kind=claim.statement_kind,
                                claim_id=claim.claim_id,
                                citation_ids=_citation_ids(
                                    tuple(item.evidence_id for item in claim.evidence_refs),
                                    catalog_by_evidence,
                                    plan.citation_ids,
                                ),
                                evidence_ids=tuple(
                                    dict.fromkeys(item.evidence_id for item in claim.evidence_refs)
                                ),
                            )
                            for claim in selected
                        ),
                    )
                )
            elif section.kind == "metric_grid":
                view = _single_view(section.binding.data_view_ids, views)
                blocks.append(
                    MetricGridBlockV1(
                        **common,
                        items=_metric_items(view, snapshot),
                    )
                )
            elif section.kind == "chart":
                options = section.options
                if not isinstance(options, ChartOptionsV1):
                    raise ValueError("chart section options mismatch")
                view = _single_view(section.binding.data_view_ids, views)
                blocks.append(
                    _chart_block(
                        common,
                        view,
                        options,
                        table_block_by_view[view.data_view_id],
                        plan.locale,
                    )
                )
            elif section.kind == "data_table":
                options = section.options
                if not isinstance(options, DataTableOptionsV1):
                    raise ValueError("data table section options mismatch")
                view = _single_view(section.binding.data_view_ids, views)
                blocks.append(
                    _table_block(
                        common,
                        view,
                        options,
                        catalog_by_evidence,
                    )
                )
            elif section.kind == "limitations":
                selected = tuple(limitations[item] for item in section.binding.limitation_ids)
                blocks.append(
                    LimitationsBlockV1(
                        **common,
                        items=tuple(
                            LimitationItemV1(
                                limitation_id=item.limitation_id,
                                code=item.code,
                                message=item.message,
                                severity=item.severity,
                            )
                            for item in selected
                        ),
                        visibility=(
                            "primary"
                            if len(selected) == 1
                            and selected[0].code == ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE
                            else "secondary"
                        ),
                    )
                )
            elif section.kind == "citations":
                options = section.options
                if not isinstance(options, CitationsOptionsV1):
                    raise ValueError("citations section options mismatch")
                blocks.append(
                    CitationsBlockV1(
                        **common,
                        display=options.display,
                        visibility="details",
                    )
                )
            elif section.kind == "artifact":
                artifact_id = _stable_id(
                    "delivery-artifact",
                    {"delivery_plan_ref": plan.to_ref().model_dump(mode="json")},
                )
                artifact_descriptor = ArtifactDescriptorV1(
                    artifact_id=artifact_id,
                    kind="report",
                    version="report-snapshot.v1-planned",
                    title=_label("delivery.report", plan.locale),
                    status="pending",
                    snapshot_ref=plan.to_ref(),
                    available_formats=(),
                    created_at=plan.created_at,
                )
                blocks.append(
                    ArtifactBlockV1(
                        **common,
                        artifact_id=artifact_id,
                        title=artifact_descriptor.title,
                        status="pending",
                    )
                )
            elif section.kind == "actions":
                options = section.options
                if not isinstance(options, ActionOptionsV1):
                    raise ValueError("actions section options mismatch")
                artifact_id = (
                    artifact_descriptor.artifact_id
                    if artifact_descriptor is not None
                    else _stable_id(
                        "delivery-artifact",
                        {"delivery_plan_ref": plan.to_ref().model_dump(mode="json")},
                    )
                )
                blocks.append(
                    ActionsBlockV1(
                        **common,
                        actions=tuple(
                            _action(
                                item,
                                artifact_id,
                                plan.locale,
                                report_runtime_enabled=self._report_runtime_enabled,
                            )
                            for item in options.allowed_actions
                        ),
                        visibility="secondary",
                    )
                )
            else:
                raise ValueError(f"unsupported planned section kind: {section.kind}")

        capabilities = [DeliveryCapabilityV1(capability_id="answer_view_v1", enabled=True)]
        if self._attachment_document_template_enabled and (
            any(document_content(claim.text) for claim in claims.values())
            or any(attachment_record_from_view(view) for view in views.values())
        ):
            capabilities.append(
                DeliveryCapabilityV1(capability_id=ATTACHMENT_OUTPUT_POLICY_VERSION, enabled=True)
            )
        if self._attachment_document_template_enabled and any(
            document_content(claim.text) for claim in claims.values()
        ):
            capabilities.append(
                DeliveryCapabilityV1(capability_id=ATTACHMENT_TEMPLATE_VERSION, enabled=True)
            )
        if "DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE" in result.reason_codes:
            capabilities.append(
                DeliveryCapabilityV1(
                    capability_id="chart",
                    enabled=False,
                    disabled_reason="DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE",
                )
            )
        if "DELIVERY_REPORT_RUNTIME_NOT_WIRED" in result.reason_codes:
            capabilities.append(
                DeliveryCapabilityV1(
                    capability_id="report_runtime",
                    enabled=False,
                    disabled_reason="DELIVERY_REPORT_RUNTIME_NOT_WIRED",
                )
            )
        elif artifact_descriptor is not None and self._report_runtime_enabled:
            capabilities.append(
                DeliveryCapabilityV1(
                    capability_id="report_runtime",
                    enabled=True,
                )
            )
        fingerprint = {
            "result_id": result.result_id,
            "plan_ref": plan.to_ref().model_dump(mode="json"),
            "analysis_output_hash": analysis_output.content_hash,
            "snapshot_hash": snapshot.snapshot_hash,
        }
        return AnswerViewModelV1.create(
            view_model_id=_stable_id("answer-view", fingerprint),
            delivery_plan_ref=plan.to_ref(),
            request_id=plan.request_ref.request_id,
            trace_id=plan.request_ref.trace_id,
            status="partial" if result.outcome == "planned_degraded" else "ready",
            locale=plan.locale,
            timezone=plan.timezone,
            data_as_of=analysis_output.data_as_of,
            blocks=tuple(blocks),
            citations=citations,
            artifacts=(artifact_descriptor,) if artifact_descriptor is not None else (),
            capabilities=tuple(capabilities),
            reason_codes=result.reason_codes,
            created_at=plan.created_at,
        )


def _document_text(text: str) -> str:
    content = document_content(text)
    if content is None:
        return text
    parts = [f"### {content.title}" if content.title else "", content.body]
    if content.items:
        lines = []
        for item in content.items:
            marker = ORDERED_ITEM_MARKER.match(item.text)
            lines.append(item.text if marker else f"- {item.text}")
            indent = " " * (marker.end() if marker else 2)
            lines.extend(f"{indent}- {child}" for child in item.children)
        parts.append("\n".join(lines))
    if content.note:
        parts.append(content.note)
    return "\n\n".join(part for part in parts if part)


def _document_outline(text: str, *, ordered: bool = False) -> str:
    """Layout-only list markers; retain the wording, order and indentation of every line."""
    lines = text.splitlines()
    if len(lines) < 2:
        return text
    result = [lines[0], ""]
    index = 0
    for line in lines[1:]:
        if not line.strip():
            continue
        indentation = line[: len(line) - len(line.lstrip())]
        body = re.sub(r"^(?:[-*+] |\d+[.)] )", "", line.strip())
        if body.startswith(("（", "(")):
            result.extend(("", body, ""))
        else:
            index += 1
            result.append(f"{indentation}{str(index) + '.' if ordered else '-'} {body}")
    return "\n".join(result)


def attachment_compatibility_text(view: AnswerViewModelV1) -> str:
    """Project an attachment Delivery view into continuous-reading Markdown."""

    sections: list[str] = []
    finding_index = 0
    actions_started = False
    demand_output = any(
        capability.capability_id == ATTACHMENT_OUTPUT_POLICY_VERSION and capability.enabled
        for capability in view.capabilities
    )
    blocks = sorted(
        view.blocks,
        key=lambda block: (
            False if demand_output else block.kind in {"limitations", "refusal"},
            block.order,
        ),
    )
    for block in blocks:
        if block.kind == "summary":
            body = block.body.strip()
            if demand_output and not block.headline and not block.label:
                sections.append(body)
                continue
            title = (block.headline or "").strip() or (block.label or "").strip() or "结论"
            sections.append(f"## {title}\n\n{body}" if body else f"## {title}")
        elif block.kind == "key_findings":
            if demand_output:
                if not block.label and len(block.items) > 1:
                    sections.append("\n".join(f"- {item.text}" for item in block.items))
                    continue
                sections.append(
                    "\n\n".join(
                        part
                        for part in (
                            f"## {block.label}" if block.label else "",
                            *(item.text.strip() for item in block.items),
                        )
                        if part
                    )
                )
                continue
            title = (block.label or "").strip() or "核心发现"
            lines = []
            is_findings = title == "核心发现"
            heading = f"## {title}" if not is_findings or finding_index == 0 else ""
            if title != "行动建议" and all(
                item.statement_kind == "recommendation" for item in block.items
            ):
                heading = ("## 行动建议\n\n" if not actions_started else "") + f"**{title}**"
                actions_started = True
            for index, item in enumerate(block.items, start=1):
                if not item.text.strip():
                    continue
                if is_findings:
                    finding_index += 1
                text_lines = item.text.strip().splitlines()
                if title == "行动建议" and len(text_lines) > 1:
                    lines.append(f"**{text_lines[0]}**\n" + "\n".join(text_lines[1:]))
                else:
                    marker = f"{finding_index if is_findings else index}."
                    lines.append(
                        f"{marker} {text_lines[0]}\n"
                        + "\n".join(f"   {line}" if line else "" for line in text_lines[1:])
                    )
            sections.append("\n\n".join(part for part in (heading, "\n\n".join(lines)) if part))
        elif block.kind == "limitations":
            items = "\n".join(
                f"- {item.message.strip()}" for item in block.items if item.message.strip()
            )
            heading = block.label or "限制说明"
            sections.append(f"## {heading}\n\n{items}" if items else f"## {heading}")
        elif block.kind == "data_table":

            def cell_text(value):
                return (
                    str(value if value is not None else "—").replace("|", "\\|").replace("\n", " ")
                )

            header = "| " + " | ".join(cell_text(column.label) for column in block.columns) + " |"
            separator = "| " + " | ".join("---" for _ in block.columns) + " |"
            rows = []
            for row in block.rows:
                by_id = {cell.column_id: cell for cell in row.cells}
                cells = [by_id[column.column_id] for column in block.columns]
                rows.append(
                    "| "
                    + " | ".join(
                        cell_text(cell.formatted_value or cell.value)
                        if cell.status == "supported"
                        else "—"
                        for cell in cells
                    )
                    + " |"
                )
            prefix = ""
            title = f"### {block.label or '表格'}"
            if block.binding.claim_ids and not demand_output:
                if finding_index == 0:
                    prefix = "## 核心发现\n\n"
                finding_index += 1
                title = f"{finding_index}. **{block.label or '表格'}**"
            sections.append(prefix + title + "\n\n" + "\n".join((header, separator, *rows)))
        elif block.kind == "refusal":
            sections.append(f"## {block.title.strip()}\n\n{block.message.strip()}")
    return "\n\n".join(section for section in sections if section.strip()).strip()


def _validate_projection_inputs(
    plan,
    output: AnalysisOutputEnvelopeV1,
    snapshot: VerifiedAnalysisSnapshotV2,
    catalog: CitationCatalogV1,
) -> None:
    if plan.analysis_output_ref != output.to_ref():
        raise ValueError("Delivery Plan Analysis output ref mismatch")
    if output.verified_snapshot_ref is None:
        raise ValueError("Answer View requires a verified Analysis Snapshot")
    if (
        output.verified_snapshot_ref.artifact_id != snapshot.verified_snapshot_id
        or output.verified_snapshot_ref.artifact_hash != snapshot.snapshot_hash
    ):
        raise ValueError("Answer View Snapshot ref/hash mismatch")
    if catalog.evidence_bundle_ref != snapshot.evidence_bundle_ref:
        raise ValueError("Answer View Citation Bundle mismatch")
    catalog_ids = {item.citation_id for item in catalog.items}
    if not set(plan.citation_ids) <= catalog_ids:
        raise ValueError("Delivery Plan references undeclared Citation")


def _bound_claims(
    claim_ids: tuple[str, ...],
    claims: dict[str, VerifiedClaimV2],
) -> tuple[VerifiedClaimV2, ...]:
    return tuple(claims[item] for item in claim_ids)


def _single_view(
    data_view_ids: tuple[str, ...],
    views: dict[str, VerifiedDataViewV1],
) -> VerifiedDataViewV1:
    if len(data_view_ids) != 1:
        raise ValueError("Delivery section requires exactly one Data View")
    return views[data_view_ids[0]]


def _metric_items(
    view: VerifiedDataViewV1,
    snapshot: VerifiedAnalysisSnapshotV2,
) -> tuple[MetricItemV1, ...]:
    claims = tuple(sorted(snapshot.verified_claims, key=lambda item: item.claim_id))
    items = []
    for row in sorted(view.rows, key=lambda item: item.row_id):
        for cell in row.cells:
            column = next(item for item in view.columns if item.column_id == cell.column_id)
            if cell.status != "supported" or column.value_type not in _NUMERIC_TYPES:
                continue
            claim = next(
                (
                    item
                    for item in claims
                    if set(cell.evidence_ids)
                    <= {reference.evidence_id for reference in item.evidence_refs}
                ),
                None,
            )
            if claim is None and cell.calculation_id is None:
                continue
            items.append(
                MetricItemV1(
                    metric_id=_stable_id(
                        "metric",
                        {
                            "view_id": view.data_view_id,
                            "row_id": row.row_id,
                            "column_id": column.column_id,
                        },
                    ),
                    label=column.label_key,
                    value=cell.value,
                    formatted_value=_format_value(cell.value, column.unit),
                    unit=column.unit,
                    claim_id=claim.claim_id if claim is not None else None,
                    calculation_id=cell.calculation_id,
                    evidence_ids=cell.evidence_ids,
                )
            )
    if not items:
        raise ValueError("planned metric grid has no supported metric lineage")
    return tuple(items)


def _table_block(
    common: dict,
    view: VerifiedDataViewV1,
    options: DataTableOptionsV1,
    catalog_by_evidence,
) -> DataTableBlockV1:
    rows = tuple(sorted(view.rows, key=lambda item: item.row_id))
    preview = rows[: options.max_inline_rows]
    artifact_id = (
        _stable_id("table-artifact", {"data_view_hash": view.content_hash})
        if len(rows) > len(preview)
        else None
    )
    columns = tuple(
        DataTableColumnV1(
            column_id=item.column_id,
            label=item.label_key,
            value_type=item.value_type,
            unit=item.unit,
            width_hint="wide" if item.value_type == "string" else "normal",
        )
        for item in view.columns
    )
    return DataTableBlockV1(
        **common,
        data_view_id=view.data_view_id,
        columns=columns,
        rows=tuple(
            DataTableRowV1(
                row_id=row.row_id,
                cells=tuple(
                    DataTableCellV1(
                        column_id=cell.column_id,
                        value=cell.value,
                        formatted_value=(
                            _format_value(
                                cell.value,
                                next(
                                    item.unit
                                    for item in view.columns
                                    if item.column_id == cell.column_id
                                ),
                            )
                            if cell.status == "supported"
                            else None
                        ),
                        status=cell.status,
                        citation_ids=_citation_ids(
                            cell.evidence_ids,
                            catalog_by_evidence,
                        ),
                    )
                    for cell in row.cells
                ),
            )
            for row in preview
        ),
        row_count=len(rows),
        preview_row_count=len(preview),
        artifact_id=artifact_id,
    )


def _chart_block(
    common: dict,
    view: VerifiedDataViewV1,
    options: ChartOptionsV1,
    accessible_table_block_id: str,
    locale: str,
) -> ChartBlockV1:
    category = next(item for item in view.columns if item.value_type in _CATEGORY_TYPES)
    value_columns = tuple(item for item in view.columns if item.value_type in _NUMERIC_TYPES)
    supported_rows = tuple(
        row
        for row in sorted(view.rows, key=lambda item: item.row_id)
        if all(
            next(cell for cell in row.cells if cell.column_id == column.column_id).status
            == "supported"
            for column in (category, *value_columns)
        )
    )
    categories = tuple(
        _format_value(
            next(cell for cell in row.cells if cell.column_id == category.column_id).value,
            None,
        )
        for row in supported_rows
    )
    series = []
    for column in value_columns:
        cells = tuple(
            next(cell for cell in row.cells if cell.column_id == column.column_id)
            for row in supported_rows
        )
        series.append(
            ChartSeriesV1(
                series_id=_stable_id(
                    "chart-series",
                    {"view_id": view.data_view_id, "column_id": column.column_id},
                ),
                label=column.label_key,
                values=tuple(cell.value for cell in cells),
                data_view_id=view.data_view_id,
                evidence_ids=tuple(
                    sorted({evidence_id for cell in cells for evidence_id in cell.evidence_ids})
                ),
            )
        )
    return ChartBlockV1(
        **common,
        chart_type=options.chart_type,
        title=_label(view.title_key, locale),
        unit=value_columns[0].unit if len({item.unit for item in value_columns}) == 1 else None,
        categories=categories,
        series=tuple(series),
        accessible_summary=_chart_summary(locale),
        accessible_table_block_id=accessible_table_block_id,
    )


def _action(
    action_type: str,
    artifact_id: str,
    locale: str,
    *,
    report_runtime_enabled: bool,
) -> DeliveryActionV1:
    is_evidence = action_type == "view_evidence"
    enabled = is_evidence
    return DeliveryActionV1(
        action_id=_stable_id(
            "delivery-action",
            {"action_type": action_type, "artifact_id": artifact_id},
        ),
        action_type=action_type,
        label=_label(f"delivery.action.{action_type}", locale),
        enabled=enabled,
        disabled_reason=(
            None
            if enabled
            else (
                "DELIVERY_REPORT_PERSISTENCE_PENDING"
                if report_runtime_enabled
                else "DELIVERY_REPORT_RUNTIME_NOT_WIRED"
            )
        ),
        target_artifact_id=(
            artifact_id
            if action_type == "open_artifact" or action_type.startswith("export_")
            else None
        ),
    )


def _citation_ids(evidence_ids, catalog_by_evidence, plan_order=()) -> tuple[str, ...]:
    ids = tuple(catalog_by_evidence[item].citation_id for item in sorted(set(evidence_ids)))
    # A full-answer binding must follow the same numbering as its public catalog.
    if len(ids) == len(plan_order) and set(ids) == set(plan_order):
        return plan_order
    return ids


def _format_value(value, unit: str | None) -> str:
    if isinstance(value, datetime):
        text = value.isoformat()
    elif isinstance(value, date):
        text = value.isoformat()
    elif isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, float):
        text = format(value, ".15g")
    else:
        text = str(value)
    return f"{text} {unit}" if unit else text


def _inventory_finding_text(
    claim: VerifiedClaimV2,
    citations: dict[str, CitationCatalogItemV1],
    server_catalog: ServerCitationCatalogV1 | None,
) -> str:
    """Present governed source identity without copying it into Analysis Claims."""
    source_items = tuple(citations[ref.evidence_id] for ref in claim.evidence_refs)
    identities = {(item.file_id, item.file_name) for item in source_items}
    if len(identities) != 1 or any(
        item.file_id is None or item.source_type not in {"chunk", "table_fact"}
        for item in source_items
    ):
        raise ValueError("inventory finding requires one closed document source")
    first = source_items[0]
    title = first.file_name or first.file_id
    pages = sorted({item.page for item in source_items if item.page is not None})
    locator = f"第{'、'.join(map(str, pages))}页" if pages else first.source_span or ""
    version = None
    if server_catalog is not None:
        lineages = tuple(
            server_catalog.entry_for_evidence(ref.evidence_id).knowledge_base_lineage
            for ref in claim.evidence_refs
        )
        versions = {
            (
                lineage.kb_id,
                lineage.kb_release_id,
                lineage.content_version_id,
                lineage.document_revision_id,
            )
            for lineage in lineages
            if lineage is not None
        }
        if len(versions) != 1 or any(lineage is None for lineage in lineages):
            raise ValueError("inventory finding requires one closed document version")
        version = next(iter(versions))[2]
    details = "；".join(part for part in (f"版本 {version}" if version else "", locator) if part)
    return f"《{title}》{f'（{details}）' if details else ''}：{claim.text}"


def _label(key: str, locale: str) -> str:
    labels = {
        "delivery.summary": ("摘要", "Summary"),
        "delivery.key_findings": ("关键发现", "Key findings"),
        "delivery.verified_excerpts": ("已验证原文片段", "Verified excerpts"),
        "delivery.attachment_conclusion": ("结论", "Conclusion"),
        "delivery.attachment_overview": ("文件概览", "File overview"),
        "delivery.attachment_core_findings": ("核心发现", "Core findings"),
        "delivery.attachment_actions": ("行动建议", "Recommended actions"),
        "delivery.limitations": ("限制说明", "Limitations"),
        "delivery.citation_scope": ("引用说明", "Citation note"),
        "delivery.citations": ("引用来源", "Sources"),
        "delivery.report": ("分析报告", "Analysis report"),
        "delivery.actions": ("可用操作", "Actions"),
        "delivery.action.open_artifact": ("查看报告", "Open report"),
        "delivery.action.export_pdf": ("导出 PDF", "Export PDF"),
        "delivery.action.export_xlsx": ("导出 XLSX", "Export XLSX"),
        "delivery.action.export_csv": ("导出 CSV", "Export CSV"),
        "delivery.action.view_evidence": ("查看证据", "View evidence"),
    }
    translated = labels.get(key)
    if translated is None:
        return key
    return translated[0] if locale.lower().startswith("zh") else translated[1]


def _empty_summary(locale: str) -> str:
    if locale.lower().startswith("zh"):
        return "已生成经验证的结构化结果。"
    return "A verified structured result is available."


def _chart_summary(locale: str) -> str:
    if locale.lower().startswith("zh"):
        return "图表数据与下方可访问表格完全一致。"
    return "The chart uses the same values as the accessible data table."


def _block_id(section_id: str) -> str:
    return _stable_id("answer-block", {"section_id": section_id})


def _stable_id(prefix: str, value: object) -> str:
    return f"{prefix}-{canonical_sha256(value)[:24]}"
