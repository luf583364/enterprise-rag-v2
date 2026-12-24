"""Deterministic, IO-free Delivery planner for the v1 typed boundary."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import groupby

from app.application.delivery.knowledge_answer_blocks import is_short_fact, prefer_fact_list
from app.domain.agent_run.analysis_output import VerifiedDataViewV1
from app.domain.agent_run.analysis_candidates import (
    ATTACHMENT_BLANK_COUNT_FORMULA,
    ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE,
    ATTACHMENT_TABLE_EVIDENCE_LIMITED,
    ORDER_MONTHLY_FORMULA,
)
from app.domain.agent_run.attachment_document_proposal import (
    AttachmentRecordSetV1,
    attachment_record_from_view,
)
from app.domain.agent_run.attachment_document_template import (
    AttachmentDocumentContentV2,
    document_content,
)
from app.domain.agent_run.attachment_analysis_draft import (
    ATTACHMENT_CITATION_SCOPE_INFO,
    ATTACHMENT_SELECTED_RANGE_ONLY,
)
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2, VerifiedClaimV2
from app.domain.agent_run.delivery_v1 import (
    ActionOptionsV1,
    ArtifactOptionsV1,
    ChartOptionsV1,
    CitationCatalogItemV1,
    CitationsOptionsV1,
    ContentBindingV1,
    DataTableOptionsV1,
    DeliveryPlanRequestV1,
    DeliveryPlanResultV1,
    DeliveryPlanV1,
    DeliverySectionSpecV1,
    KeyFindingsOptionsV1,
    LimitationsOptionsV1,
    MetricGridOptionsV1,
    SummaryOptionsV1,
)
from app.domain.query_routing.hashing import canonical_sha256

_NUMERIC_TYPES = {"integer", "decimal", "percentage", "currency"}
_CATEGORY_TYPES = {"string", "date", "datetime", "status"}
_KEY_FINDINGS_LIMIT_BY_DETAIL = {"concise": 4, "standard": 8, "detailed": 12}
_ATTACHMENT_EXACT_REASON = "ANALYSIS_EXACT_EXCERPT_VERIFIED"
_ATTACHMENT_SEMANTIC_REASON = "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
_NON_MATERIAL_ATTACHMENT_LIMITATIONS = {
    "ANALYSIS_DATA_AS_OF_UNKNOWN",
}
_NON_MATERIAL_PUBLIC_WEB_LIMITATIONS = {
    "CANDIDATE_LIMITATIONS_PRESENT",
    "DELTA_BUDGET_UNAVAILABLE",
    "REQUIREMENT_ONLY_PARTIALLY_USABLE",
}
_PARTIAL_CONTENT_LIMITATIONS = frozenset(
    {
        "SALES_REPORT_EVIDENCE_LIMITED",
        ATTACHMENT_TABLE_EVIDENCE_LIMITED,
        ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE,
        ATTACHMENT_SELECTED_RANGE_ONLY,
        "ATTACHMENT_REQUEST_COVERAGE_INCOMPLETE",
        "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE",
        "KNOWLEDGE_SOURCE_UNAVAILABLE",
        "KNOWLEDGE_SOURCES_PARTIALLY_UNAVAILABLE",
        "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE",
        "ANALYSIS_CANDIDATE_CLAIMS_REJECTED",
        "KNOWLEDGE_INVENTORY_FACET_MISSING",
        "ANALYSIS_COMPARISON_HAS_UNRESOLVED_CELLS",
        "ATTACHMENT_SEMANTIC_INTERPRETATION_WITHOUT_PREMISE",
        "ATTACHMENT_CHUNKS_FAILED",
        "ATTACHMENT_CHUNKS_TIMED_OUT",
        "ATTACHMENT_CHUNKS_UNPROCESSED",
        "ATTACHMENT_SOURCE_TRUNCATED",
        "ATTACHMENT_TARGETED_SOURCE_TRUNCATED",
    }
)


def attachment_summary_parts(text: str) -> tuple[str, str]:
    """Partition an already verified summary; never infer or add document facts."""
    conclusion, _, overview = text.partition("\n\n")
    return conclusion, overview


def _attachment_finding_groups(
    claims: tuple[VerifiedClaimV2, ...],
    selected: tuple[VerifiedClaimV2, ...],
    profiles: dict[str, AttachmentDocumentContentV2 | None],
    *,
    chat: bool,
) -> Iterable[tuple[VerifiedClaimV2, ...]]:
    """Only consecutive, plain facts with the same scope and provenance form a list."""
    selected_ids = {claim.claim_id for claim in selected}

    def context(claim: VerifiedClaimV2):
        # An intervening conclusion or recommendation is a boundary, even
        # though it is projected in a separate section.
        if claim.claim_id not in selected_ids:
            return None
        content = profiles[claim.claim_id]
        if (
            chat
            and claim.statement_kind == "fact"
            and content
            and content.slot == "finding"
            and not (content.title or content.items or content.note)
            and is_short_fact(content.body)
        ):
            return claim.scope, claim.dimension_id, claim.evidence_refs
        return claim.claim_id

    for key, run in groupby(claims, key=context):
        if key is None:
            continue
        group = tuple(run)
        # KeyFindingsBlockV1 holds at most 12 items. Never drop the tail of a run.
        for start in range(0, len(group), 12):
            batch = group[start : start + 12]
            if prefer_fact_list(len(batch)):
                yield batch
            else:
                yield from ((claim,) for claim in batch)


class DeterministicDeliveryPlannerV1:
    """Select blocks from verified shapes; never infer business semantics."""

    def __init__(self, *, report_runtime_enabled: bool = False) -> None:
        self._report_runtime_enabled = report_runtime_enabled

    def plan(
        self,
        request: DeliveryPlanRequestV1,
        snapshot: VerifiedAnalysisSnapshotV2,
    ) -> DeliveryPlanResultV1:
        failure = _closure_failure(request, snapshot)
        if failure is not None:
            return _result(outcome="refused", reason_codes=(failure,))

        output = request.analysis_output
        if output.outcome not in {"deliverable", "deliverable_with_limitations"}:
            return _result(
                outcome="not_deliverable",
                reason_codes=("DELIVERY_ANALYSIS_OUTPUT_NOT_DELIVERABLE",),
            )

        views = tuple(sorted(output.verified_data_views, key=lambda item: item.data_view_id))
        claims = tuple(sorted(snapshot.verified_claims, key=lambda item: item.claim_id))
        if any(claim.dimension_id for claim in claims) and not all(
            claim.dimension_id for claim in claims
        ):
            return _result(outcome="refused", reason_codes=("DELIVERY_MIXED_INVENTORY_CLAIMS",))
        inventory_profile = bool(claims) and all(claim.dimension_id for claim in claims)
        if inventory_profile:
            # Analysis owns the verified dimension identity and proposal order.
            claims = snapshot.verified_claims
        all_evidence = _content_evidence_ids(snapshot, views)
        citation_by_evidence = {
            item.evidence_id: item
            for item in sorted(
                request.citation_catalog.items,
                key=lambda item: (item.evidence_id, item.citation_id),
            )
        }
        if not all_evidence <= set(citation_by_evidence):
            return _result(
                outcome="refused",
                reason_codes=("DELIVERY_CITATION_EVIDENCE_NOT_CLOSED",),
            )
        public_web_source_profile = bool(all_evidence) and all(
            citation_by_evidence[evidence_id].source_type == "public_web"
            for evidence_id in all_evidence
        )
        sections: list[DeliverySectionSpecV1] = []
        degraded_reasons: list[str] = []
        temporary_attachment_source_profile = _is_temporary_attachment_profile(
            all_evidence,
            citation_by_evidence,
            views,
        )
        document_rule_claims = _document_claims_with_record_table(
            claims, views, citation_by_evidence
        )
        mixed_record_rules = bool(document_rule_claims)
        if temporary_attachment_source_profile:
            # The snapshot retains proposal order. Hash IDs identify claims;
            # they do not describe the reading order of topics and procedures.
            claims = snapshot.verified_claims
            views = output.verified_data_views
        exact_attachment_claims = tuple(
            claim for claim in claims if claim.verification_reason_code == _ATTACHMENT_EXACT_REASON
        )
        semantic_attachment_claims = tuple(
            claim
            for claim in claims
            if claim.verification_reason_code == _ATTACHMENT_SEMANTIC_REASON
        )
        record_views = {}
        record_claim_ids = {}
        if temporary_attachment_source_profile:
            for view in views:
                record = attachment_record_from_view(view)
                if record is None:
                    continue
                available = tuple(
                    c for c in semantic_attachment_claims if c.claim_id not in record_views
                )
                matches = _attachment_record_claims(view, record, available)
                if not matches:
                    return _result(
                        outcome="refused", reason_codes=("DELIVERY_ATTACHMENT_RECORD_NOT_VERIFIED",)
                    )
                record_claim_ids[view.data_view_id] = tuple(claim.claim_id for claim in matches)
                record_views.update((claim.claim_id, view) for claim in matches)
        attachment_calculations = {
            c.calculation_id: c
            for c in snapshot.calculations
            if c.formula_id
            in {
                "sales.focused.v1",
                "sales.investigation.v1",
                ORDER_MONTHLY_FORMULA,
                ATTACHMENT_BLANK_COUNT_FORMULA,
            }
        }
        calculation_claims = tuple(
            claim
            for claim in claims
            if claim.statement_kind == "calculation"
            and claim.verification_reason_code == "ANALYSIS_REGISTERED_CALCULATION_VERIFIED"
            and (calc := attachment_calculations.get(claim.calculation_ref)) is not None
            and claim.text == calc.result
            and {item.evidence_id for item in claim.evidence_refs} == set(calc.input_evidence_ids)
        )
        if temporary_attachment_source_profile and len(calculation_claims) + len(
            exact_attachment_claims
        ) + len(semantic_attachment_claims) != len(claims):
            return _result(
                outcome="refused",
                reason_codes=("DELIVERY_ATTACHMENT_CLAIM_PROFILE_UNSUPPORTED",),
            )
        temporary_attachment_exact_excerpt_profile = bool(
            temporary_attachment_source_profile
            and claims
            and len(exact_attachment_claims) == len(claims)
        )
        temporary_attachment_semantic_profile = temporary_attachment_source_profile and bool(
            semantic_attachment_claims
        )
        attachment_answer_unavailable = temporary_attachment_source_profile and any(
            item.code == ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE for item in output.limitations
        )
        summary_limit = {"concise": 2, "standard": 4, "detailed": 8}[
            request.delivery_request.detail_level
        ]
        semantic_conclusion_candidates = tuple(
            claim for claim in semantic_attachment_claims if claim.statement_kind == "inference"
        )
        semantic_finding_candidates = tuple(
            claim
            for claim in semantic_attachment_claims
            if claim.statement_kind in {"fact", "calculation", "comparison"}
            or claim.claim_id in record_views
        )
        semantic_action_candidates = tuple(
            claim
            for claim in semantic_attachment_claims
            if claim.statement_kind == "recommendation" and claim.claim_id not in record_views
        )
        document_profiles = {
            claim.claim_id: document_content(claim.text) for claim in semantic_attachment_claims
        }
        fixed_document = temporary_attachment_semantic_profile and any(document_profiles.values())
        findings_limit = _KEY_FINDINGS_LIMIT_BY_DETAIL[request.delivery_request.detail_level]
        conclusion_claims = tuple(
            claim
            for claim in semantic_conclusion_candidates
            if not fixed_document
            or (
                document_profiles[claim.claim_id]
                and document_profiles[claim.claim_id].slot == "conclusion"
            )
        )[:1]
        finding_candidates = (
            document_rule_claims
            if mixed_record_rules
            else semantic_finding_candidates
            if temporary_attachment_semantic_profile
            else claims
        )
        if attachment_answer_unavailable:
            finding_candidates = ()
        # Typed document sections are already bounded by Analysis and the inline
        # block budget; table rows must not consume the generic highlights quota.
        finding_claims = tuple(
            claim
            for index, claim in enumerate(finding_candidates)
            if fixed_document or index < findings_limit or claim.claim_id in record_views
        )
        action_limit = 12 if fixed_document else min(4, findings_limit)
        action_claims = semantic_action_candidates[:action_limit]
        if temporary_attachment_source_profile and (
            len(finding_candidates) > len(finding_claims)
            or len(semantic_action_candidates) > action_limit
        ):
            degraded_reasons.append(
                "DELIVERY_ATTACHMENT_EXCERPTS_VISIBILITY_LIMITED"
                if temporary_attachment_exact_excerpt_profile
                else "DELIVERY_ATTACHMENT_FINDINGS_VISIBILITY_LIMITED"
            )
        if fixed_document:
            for slot in ("conclusion", "overview"):
                selected = tuple(
                    claim
                    for claim in semantic_conclusion_candidates
                    if document_profiles[claim.claim_id]
                    and document_profiles[claim.claim_id].slot == slot
                )[:1]
                if not selected:
                    continue
                sections.append(
                    _section(
                        "summary",
                        "delivery.answer",
                        _claim_binding_from_claims(selected),
                        SummaryOptionsV1(max_claims=1),
                        suffix=slot,
                    )
                )
        elif temporary_attachment_semantic_profile:
            if conclusion_claims:
                sections.append(
                    _section(
                        "summary",
                        "delivery.attachment_conclusion",
                        _claim_binding_from_claims(conclusion_claims),
                        SummaryOptionsV1(max_claims=1),
                    )
                )
                if attachment_summary_parts(conclusion_claims[0].text)[1]:
                    sections.append(
                        _section(
                            "summary",
                            "delivery.attachment_overview",
                            _claim_binding_from_claims(conclusion_claims),
                            SummaryOptionsV1(max_claims=1),
                        )
                    )
        elif (
            not temporary_attachment_exact_excerpt_profile
            and not calculation_claims
            and not mixed_record_rules
            and not inventory_profile
            and claims
            and not _canonical_table_summary_is_redundant(claims, views)
        ):
            sections.append(
                _section(
                    "summary",
                    "delivery.answer"
                    if request.delivery_request.surface == "chat" and len(claims) == 1 and not views
                    else "delivery.summary",
                    _claim_binding_from_claims(claims[:summary_limit], preserve_order=True),
                    SummaryOptionsV1(max_claims=summary_limit),
                )
            )

        if not temporary_attachment_source_profile:
            # A summary and its findings select the same verified claims, not two analyses.
            summarized = {
                claim_id
                for section in sections
                if section.kind == "summary"
                for claim_id in section.binding.claim_ids[: section.options.max_claims]
            }
            finding_claims = tuple(
                claim for claim in finding_claims if claim.claim_id not in summarized
            )

        comparison_views = tuple(item for item in views if item.kind == "comparison_matrix")
        if (record_views or fixed_document) and temporary_attachment_semantic_profile:
            emitted_record_views = set()
            for group in _attachment_finding_groups(
                semantic_attachment_claims,
                finding_claims,
                document_profiles,
                chat=request.delivery_request.surface == "chat",
            ):
                claim = group[0]
                if (record_view := record_views.get(claim.claim_id)) is not None:
                    if record_view.data_view_id in emitted_record_views:
                        continue
                    emitted_record_views.add(record_view.data_view_id)
                    sections.append(
                        _section(
                            "data_table",
                            record_view.title_key,
                            _view_binding(record_view).model_copy(
                                update={"claim_ids": record_claim_ids[record_view.data_view_id]}
                            ),
                            DataTableOptionsV1(
                                max_inline_rows=request.delivery_request.max_inline_rows
                            ),
                            suffix=claim.claim_id,
                        )
                    )
                else:
                    sections.append(
                        _section(
                            "key_findings",
                            "delivery.answer"
                            if fixed_document
                            else "delivery.attachment_core_findings",
                            _claim_binding_from_claims(group, preserve_order=True),
                            KeyFindingsOptionsV1(max_items=len(group)),
                            suffix=claim.claim_id,
                        )
                    )
        elif inventory_profile:
            for dimension in dict.fromkeys(claim.dimension_id for claim in claims):
                grouped = tuple(claim for claim in claims if claim.dimension_id == dimension)
                sections.append(
                    _section(
                        "key_findings",
                        dimension,
                        _claim_binding_from_claims(grouped, preserve_order=True),
                        KeyFindingsOptionsV1(max_items=len(grouped)),
                        suffix=dimension,
                    )
                )
        elif (
            finding_claims
            and not public_web_source_profile
            and (
                not views
                or comparison_views
                or mixed_record_rules
                or request.delivery_request.surface in {"artifact", "report_preview", "export"}
            )
        ):
            sections.append(
                _section(
                    "key_findings",
                    (
                        "相关制度与规则"
                        if mixed_record_rules
                        else "delivery.verified_excerpts"
                        if temporary_attachment_exact_excerpt_profile
                        else (
                            "delivery.attachment_core_findings"
                            if temporary_attachment_semantic_profile
                            else "delivery.key_findings"
                        )
                    ),
                    _claim_binding_from_claims(
                        finding_claims,
                        preserve_order=temporary_attachment_semantic_profile,
                    ),
                    KeyFindingsOptionsV1(max_items=findings_limit),
                )
            )

        if fixed_document and action_claims:
            action_ids = {claim.claim_id for claim in action_claims}
            for audience, group in groupby(
                semantic_attachment_claims,
                key=lambda claim: (
                    document_profiles[claim.claim_id].audience
                    if claim.claim_id in action_ids
                    else None
                ),
            ):
                if audience is None:
                    continue
                selected = tuple(group)
                sections.append(
                    _section(
                        "key_findings",
                        audience,
                        _claim_binding_from_claims(selected, preserve_order=True),
                        KeyFindingsOptionsV1(max_items=12),
                        suffix=canonical_sha256([audience, selected[0].claim_id])[:16],
                    )
                )
        elif temporary_attachment_semantic_profile and action_claims:
            sections.append(
                _section(
                    "key_findings",
                    "delivery.attachment_actions",
                    _claim_binding_from_claims(action_claims, preserve_order=True),
                    KeyFindingsOptionsV1(max_items=action_limit),
                )
            )

        for view in views:
            if temporary_attachment_semantic_profile and view in record_views.values():
                continue
            binding = _view_binding(view)
            if view.kind in {"metric_set", "time_series"} and _has_metric_lineage(snapshot, view):
                sections.append(
                    _section(
                        "metric_grid",
                        view.title_key,
                        binding,
                        MetricGridOptionsV1(),
                        suffix=view.data_view_id,
                    )
                )
            if view.kind in {"metric_set", "time_series", "comparison_matrix"}:
                chart_type = _chart_type(view)
                if chart_type is None:
                    degraded_reasons.append("DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE")
                else:
                    sections.append(
                        _section(
                            "chart",
                            view.title_key,
                            binding,
                            ChartOptionsV1(chart_type=chart_type),
                            suffix=view.data_view_id,
                        )
                    )
            sections.append(
                _section(
                    "data_table",
                    view.title_key,
                    binding,
                    DataTableOptionsV1(max_inline_rows=request.delivery_request.max_inline_rows),
                    suffix=view.data_view_id,
                )
            )

        if fixed_document:
            claim_order = {
                claim.claim_id: index for index, claim in enumerate(semantic_attachment_claims)
            }
            sections.sort(
                key=lambda section: min(
                    (claim_order.get(cid, len(claim_order)) for cid in section.binding.claim_ids),
                    default=len(claim_order),
                )
            )

        presented_attachment_claims = (
            _unique_claims(
                (
                    *(semantic_conclusion_candidates if fixed_document else conclusion_claims),
                    *finding_claims,
                    *action_claims,
                )
            )
            if temporary_attachment_semantic_profile
            else finding_claims
        )
        presented_evidence = (
            {
                reference.evidence_id
                for claim in presented_attachment_claims
                for reference in claim.evidence_refs
            }
            if temporary_attachment_source_profile
            else all_evidence
        )
        evidence_order = tuple(sorted(presented_evidence))
        if temporary_attachment_source_profile and len(calculation_claims) == 1:
            calculation = attachment_calculations[calculation_claims[0].calculation_ref]
            if (
                calculation.formula_id in {ORDER_MONTHLY_FORMULA, ATTACHMENT_BLANK_COUNT_FORMULA}
                and set(calculation.input_evidence_ids) == presented_evidence
            ):
                evidence_order = calculation.input_evidence_ids
        citation_ids = tuple(
            citation_by_evidence[evidence_id].citation_id for evidence_id in evidence_order
        )

        presentable_limitations = _presentable_limitations(
            output.limitations,
            suppress_attachment_internals=temporary_attachment_semantic_profile,
            suppress_public_web_internals=public_web_source_profile,
            document_content=bool(presented_evidence)
            and all(
                citation_by_evidence[item].source_type in {"chunk", "table_fact"}
                for item in presented_evidence
            ),
        )
        # Analysis has decided there is no semantic answer. Keep that decision
        # separate from incidental warnings so Delivery cannot bury it in details.
        if attachment_answer_unavailable:
            answer_limitations = tuple(
                item
                for item in presentable_limitations
                if item.code == ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE
            )
            sections.append(
                _section(
                    "limitations",
                    "delivery.limitations",
                    ContentBindingV1(
                        limitation_ids=tuple(item.limitation_id for item in answer_limitations)
                    ),
                    LimitationsOptionsV1(),
                    suffix="answer-unavailable",
                )
            )
            presentable_limitations = tuple(
                item
                for item in presentable_limitations
                if item.code != ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE
            )
            degraded_reasons.append("DELIVERY_ANALYSIS_LIMITATIONS_PRESENT")
        if presentable_limitations:
            if any(_limitation_reduces_content(item) for item in presentable_limitations):
                degraded_reasons.append("DELIVERY_ANALYSIS_LIMITATIONS_PRESENT")
            sections.append(
                _section(
                    "limitations",
                    "delivery.citation_scope"
                    if all(
                        item.code == ATTACHMENT_CITATION_SCOPE_INFO
                        for item in presentable_limitations
                    )
                    else "delivery.limitations",
                    ContentBindingV1(
                        limitation_ids=tuple(
                            item.limitation_id
                            for item in sorted(
                                presentable_limitations,
                                key=lambda item: item.limitation_id,
                            )
                        )
                    ),
                    LimitationsOptionsV1(),
                )
            )
        if citation_ids:
            sections.append(
                _section(
                    "citations",
                    "delivery.citations",
                    ContentBindingV1(evidence_ids=evidence_order),
                    CitationsOptionsV1(),
                )
            )

        if not attachment_answer_unavailable and request.delivery_request.surface in {
            "artifact",
            "report_preview",
            "export",
        }:
            # A report covers the full result. Mixed record/rule narratives still
            # select document facts only, without applying them to the DB record.
            artifact_binding = (
                _claim_binding_from_claims(document_rule_claims)
                if mixed_record_rules
                else ContentBindingV1(
                    claim_ids=tuple(item.claim_id for item in claims),
                    data_view_ids=tuple(item.data_view_id for item in views),
                    comparison_matrix_ids=tuple(
                        sorted(item.matrix_id for item in snapshot.comparison_matrices)
                    ),
                    calculation_ids=tuple(
                        sorted(item.calculation_id for item in snapshot.calculations)
                    ),
                    evidence_ids=tuple(sorted(all_evidence)),
                )
            )
            sections.append(
                _section(
                    "artifact",
                    "delivery.report",
                    artifact_binding,
                    ArtifactOptionsV1(),
                )
            )
            allowed_actions = ["open_artifact", "view_evidence"]
            if request.delivery_request.surface != "export":
                allowed_actions.extend(("export_pdf", "export_xlsx", "export_csv"))
            elif request.delivery_request.format in {"pdf", "xlsx", "csv"}:
                allowed_actions.append(f"export_{request.delivery_request.format}")
            else:
                degraded_reasons.append("DELIVERY_EXPORT_FORMAT_NOT_ACTIONABLE")
            sections.append(
                _section(
                    "actions",
                    "delivery.actions",
                    ContentBindingV1(),
                    ActionOptionsV1(allowed_actions=tuple(dict.fromkeys(allowed_actions))),
                )
            )
            if not self._report_runtime_enabled:
                degraded_reasons.append("DELIVERY_REPORT_RUNTIME_NOT_WIRED")

        if len(sections) > request.delivery_request.max_inline_blocks:
            return _result(
                outcome="refused",
                reason_codes=("DELIVERY_INLINE_BLOCK_BUDGET_EXCEEDED",),
            )

        ordered_sections = tuple(
            section.model_copy(update={"order": order}) for order, section in enumerate(sections)
        )
        fingerprint = {
            "idempotency_key": request.idempotency_key,
            "analysis_output_ref": request.analysis_output_ref.model_dump(mode="json"),
            "delivery_request": request.delivery_request.model_dump(mode="json"),
            "sections": tuple(item.model_dump(mode="json") for item in ordered_sections),
            "citation_ids": citation_ids,
        }
        plan = DeliveryPlanV1.create(
            delivery_plan_id=_stable_id("delivery-plan", fingerprint),
            analysis_output_ref=request.analysis_output_ref,
            analysis_output_hash=request.analysis_output.content_hash,
            request_ref=request.delivery_request.request_ref,
            surface=request.delivery_request.surface,
            format=request.delivery_request.format,
            detail_level=request.delivery_request.detail_level,
            locale=request.delivery_request.locale,
            timezone=request.delivery_request.timezone,
            sections=ordered_sections,
            citation_ids=citation_ids,
            created_at=request.delivery_request.requested_at,
        )
        reason_codes = tuple(
            dict.fromkeys(
                (
                    "DELIVERY_PLAN_DEGRADED" if degraded_reasons else "DELIVERY_PLAN_READY",
                    *degraded_reasons,
                )
            )
        )
        return _result(
            outcome="planned_degraded" if degraded_reasons else "planned",
            reason_codes=reason_codes,
            plan=plan,
        )


def _canonical_table_summary_is_redundant(
    claims: tuple,
    views: tuple[VerifiedDataViewV1, ...],
) -> bool:
    if not claims or not any(view.kind == "record_set" for view in views):
        return False
    return all("headers:" in claim.text and "row:" in claim.text for claim in claims)


def _attachment_record_claims(
    view: VerifiedDataViewV1,
    record: AttachmentRecordSetV1,
    claims: tuple[VerifiedClaimV2, ...],
) -> tuple[VerifiedClaimV2, ...]:
    """Bind whole verified row groups, including merged fact/advice records."""
    candidates = []
    for claim in claims:
        if claim.statement_kind not in {"fact", "recommendation"}:
            continue
        if set(view.subject_refs) != set(claim.scope.subject_refs):
            continue
        try:
            original = AttachmentRecordSetV1.model_validate_json(claim.text)
        except ValueError:
            continue
        if original.title == record.title and original.columns == record.columns:
            candidates.append((claim, original))
    matched = []
    offset = 0
    while offset < len(record.rows):
        matches = []
        for claim, original in candidates:
            if (
                claim in matched
                or record.rows[offset : offset + len(original.rows)] != original.rows
            ):
                continue
            evidence_ids = {ref.evidence_id for ref in claim.evidence_refs}
            if all(
                set(cell.evidence_ids) == evidence_ids
                for row in view.rows[offset : offset + len(original.rows)]
                for cell in row.cells
            ):
                matches.append((claim, original))
        if not matches or len({claim.text for claim, _ in matches}) != 1:
            return ()
        claim, original = matches[0]
        matched.append(claim)
        offset += len(original.rows)
    return tuple(matched)


def _is_temporary_attachment_profile(
    evidence_ids: set[str],
    citation_by_evidence: dict[str, CitationCatalogItemV1],
    views: tuple[VerifiedDataViewV1, ...],
) -> bool:
    return (
        bool(evidence_ids)
        and (not views or all(attachment_record_from_view(view) is not None for view in views))
        and all(
            citation_by_evidence[evidence_id].source_type == "temporary_attachment"
            for evidence_id in evidence_ids
        )
    )


def _closure_failure(
    request: DeliveryPlanRequestV1,
    snapshot: VerifiedAnalysisSnapshotV2,
) -> str | None:
    output = request.analysis_output
    expected_snapshot_hash = snapshot.snapshot_hash
    snapshot_ref = output.verified_snapshot_ref
    if (
        snapshot_ref is None
        or snapshot_ref.artifact_id != snapshot.verified_snapshot_id
        or snapshot_ref.revision != 1
        or snapshot_ref.artifact_hash != expected_snapshot_hash
        or output.verified_snapshot_hash != expected_snapshot_hash
    ):
        return "DELIVERY_VERIFIED_SNAPSHOT_REF_HASH_MISMATCH"
    if output.request_ref != snapshot.request_ref or output.plan_ref != snapshot.plan_ref:
        return "DELIVERY_ANALYSIS_LINEAGE_MISMATCH"
    if request.citation_catalog.evidence_bundle_ref != snapshot.evidence_bundle_ref:
        return "DELIVERY_CITATION_BUNDLE_MISMATCH"

    evidence_ids = {item.evidence_id for item in snapshot.evidence_refs}
    calculation_ids = {item.calculation_id for item in snapshot.calculations}
    matrix_ids = {item.matrix_id for item in snapshot.comparison_matrices}
    for view in output.verified_data_views:
        if not set(view.source_calculation_ids) <= calculation_ids:
            return "DELIVERY_DATA_VIEW_CALCULATION_NOT_CLOSED"
        if view.source_matrix_ref is not None and view.source_matrix_ref not in matrix_ids:
            return "DELIVERY_DATA_VIEW_MATRIX_NOT_CLOSED"
        for row in view.rows:
            for cell in row.cells:
                if not set(cell.evidence_ids) <= evidence_ids:
                    return "DELIVERY_DATA_VIEW_EVIDENCE_NOT_CLOSED"
                if cell.calculation_id is not None and cell.calculation_id not in calculation_ids:
                    return "DELIVERY_DATA_VIEW_CALCULATION_NOT_CLOSED"
    return None


def _document_claims_with_record_table(claims, views, citation_by_evidence):
    record_ids = {
        evidence_id
        for view in views
        if view.kind == "record_set"
        for row in view.rows
        for cell in row.cells
        for evidence_id in cell.evidence_ids
    }
    if not record_ids or any(
        citation_by_evidence[evidence_id].source_type != "db_row" for evidence_id in record_ids
    ):
        return ()
    return tuple(
        claim
        for claim in claims
        if claim.evidence_refs
        and all(
            citation_by_evidence[ref.evidence_id].source_type in {"chunk", "table_fact"}
            for ref in claim.evidence_refs
        )
    )


def _content_evidence_ids(
    snapshot: VerifiedAnalysisSnapshotV2,
    views: tuple[VerifiedDataViewV1, ...],
) -> set[str]:
    evidence_ids = {
        reference.evidence_id
        for claim in snapshot.verified_claims
        for reference in claim.evidence_refs
    }
    for calculation in snapshot.calculations:
        evidence_ids.update(calculation.input_evidence_ids)
    for matrix in snapshot.comparison_matrices:
        for cell in matrix.cells:
            evidence_ids.update(cell.evidence_ids)
    for view in views:
        for row in view.rows:
            for cell in row.cells:
                evidence_ids.update(cell.evidence_ids)
    return evidence_ids


def _claim_binding_from_claims(
    claims: Iterable[VerifiedClaimV2],
    *,
    preserve_order: bool = False,
) -> ContentBindingV1:
    claims = (
        tuple(claims) if preserve_order else tuple(sorted(claims, key=lambda item: item.claim_id))
    )
    return ContentBindingV1(
        claim_ids=tuple(item.claim_id for item in claims),
        comparison_matrix_ids=tuple(
            sorted(
                {
                    item.comparison_matrix_ref
                    for item in claims
                    if item.comparison_matrix_ref is not None
                }
            )
        ),
        calculation_ids=tuple(
            sorted({item.calculation_ref for item in claims if item.calculation_ref is not None})
        ),
        evidence_ids=tuple(
            sorted({reference.evidence_id for item in claims for reference in item.evidence_refs})
        ),
    )


def _unique_claims(claims: Iterable[VerifiedClaimV2]) -> tuple[VerifiedClaimV2, ...]:
    return tuple({claim.claim_id: claim for claim in claims}.values())


def _presentable_limitations(
    limitations: Iterable,
    *,
    suppress_attachment_internals: bool,
    suppress_public_web_internals: bool,
    document_content: bool = False,
) -> tuple:
    limitations = tuple(limitations)
    # Consolidate global document metadata only; scoped and blocking limits remain distinct.
    global_codes = {
        item.code
        for item in limitations
        if item.severity != "blocking"
        and not (item.related_claim_ids or item.related_data_view_ids or item.evidence_ids)
    }
    document_details = {"DELTA_BUDGET_UNAVAILABLE"}
    if global_codes - {"CANDIDATE_LIMITATIONS_PRESENT", "DELTA_BUDGET_UNAVAILABLE"}:
        document_details.add("CANDIDATE_LIMITATIONS_PRESENT")
    if "FRESHNESS_UNKNOWN_NOT_COVERED" in global_codes:
        document_details.update({"SOURCE_FRESHNESS_NOT_EXPOSED", "ANALYSIS_DATA_AS_OF_UNKNOWN"})
    elif "SOURCE_FRESHNESS_NOT_EXPOSED" in global_codes:
        document_details.add("ANALYSIS_DATA_AS_OF_UNKNOWN")
    presented = []
    seen: set[tuple[str, str, str]] = set()
    for item in limitations:
        if suppress_attachment_internals and is_non_material_attachment_limitation(item):
            continue
        if (
            document_content
            and item.code in document_details
            and item.severity != "blocking"
            and not (item.related_claim_ids or item.related_data_view_ids or item.evidence_ids)
        ):
            continue
        code = item.message if item.code == "ANALYSIS_LIMITATION_LEGACY_TEXT" else item.code
        if suppress_public_web_internals and code in _NON_MATERIAL_PUBLIC_WEB_LIMITATIONS:
            continue
        identity = (item.code, item.message, item.severity)
        if identity in seen:
            continue
        seen.add(identity)
        presented.append(item)
    return tuple(presented)


def is_non_material_attachment_limitation(item) -> bool:
    """Identify audit-only attachment states that do not constrain delivered content."""

    code = item.message if item.code == "ANALYSIS_LIMITATION_LEGACY_TEXT" else item.code
    return code in _NON_MATERIAL_ATTACHMENT_LIMITATIONS


def _limitation_reduces_content(item) -> bool:
    # Missing metadata can remain visible without calling a complete answer
    # partial. Content/source/verification loss and blocking limits cannot.
    code = item.message if item.code == "ANALYSIS_LIMITATION_LEGACY_TEXT" else item.code
    return item.severity == "blocking" or code in _PARTIAL_CONTENT_LIMITATIONS


def _view_binding(view: VerifiedDataViewV1) -> ContentBindingV1:
    return ContentBindingV1(
        data_view_ids=(view.data_view_id,),
        comparison_matrix_ids=(
            (view.source_matrix_ref,) if view.source_matrix_ref is not None else ()
        ),
        calculation_ids=tuple(sorted(view.source_calculation_ids)),
        evidence_ids=tuple(
            sorted(
                {
                    evidence_id
                    for row in view.rows
                    for cell in row.cells
                    for evidence_id in cell.evidence_ids
                }
            )
        ),
    )


def _has_metric_lineage(
    snapshot: VerifiedAnalysisSnapshotV2,
    view: VerifiedDataViewV1,
) -> bool:
    claim_evidence = {
        reference.evidence_id
        for claim in snapshot.verified_claims
        for reference in claim.evidence_refs
    }
    return any(
        cell.status == "supported"
        and (cell.calculation_id is not None or bool(set(cell.evidence_ids) & claim_evidence))
        for row in view.rows
        for cell in row.cells
        if next(column for column in view.columns if column.column_id == cell.column_id).value_type
        in _NUMERIC_TYPES
    )


def _chart_type(view: VerifiedDataViewV1) -> str | None:
    if not view.rows:
        return None
    category_columns = [item for item in view.columns if item.value_type in _CATEGORY_TYPES]
    value_columns = [item for item in view.columns if item.value_type in _NUMERIC_TYPES]
    if not category_columns or not value_columns:
        return None
    supported_rows = [
        row
        for row in view.rows
        if all(
            next(cell for cell in row.cells if cell.column_id == column.column_id).status
            == "supported"
            for column in (category_columns[0], *value_columns)
        )
    ]
    if not supported_rows:
        return None
    if view.kind == "time_series":
        return "line"
    return "bar"


def _section(
    kind: str,
    label_key: str,
    binding: ContentBindingV1,
    options: object,
    *,
    suffix: str | None = None,
) -> DeliverySectionSpecV1:
    identity = {"kind": kind, "label_key": label_key, "suffix": suffix}
    return DeliverySectionSpecV1(
        section_id=_stable_id("delivery-section", identity),
        kind=kind,
        label_key=label_key,
        order=0,
        binding=binding,
        options=options,
    )


def _result(
    *,
    outcome: str,
    reason_codes: tuple[str, ...],
    plan: DeliveryPlanV1 | None = None,
) -> DeliveryPlanResultV1:
    payload = {
        "outcome": outcome,
        "plan_hash": plan.content_hash if plan is not None else None,
        "reason_codes": reason_codes,
    }
    return DeliveryPlanResultV1(
        result_id=_stable_id("delivery-plan-result", payload),
        outcome=outcome,
        plan=plan,
        reason_codes=reason_codes,
    )


def _stable_id(prefix: str, value: object) -> str:
    return f"{prefix}-{canonical_sha256(value)[:24]}"
