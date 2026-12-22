"""Single capability dispatch for a sealed material plan, sharing the Chat request budget."""

import logging
from collections.abc import Callable

import anyio

from app.application.analysis.material_analysis import MaterialAnalysis, analyze_materials
from app.application.evidence.material_evidence import admit_materials
from app.application.execution.material_lookup import MaterialLookupTool
from app.domain.agent_run.material_lookup import MaterialFailure, MaterialPlan, grade_variants
from app.domain.query_routing.query_envelope import QueryEnvelope

logger = logging.getLogger(__name__)


class MaterialLookupRuntime:
    def __init__(self, tool: MaterialLookupTool):
        self.tool = tool

    async def run(
        self, envelope: QueryEnvelope, plan: MaterialPlan, check: Callable[[], None] | None
    ):
        def active():
            if check is not None:
                check()

        try:
            with anyio.fail_after(10):
                active()
                scope, version = await self.tool.catalog(envelope, plan)

                async def query(ids=(), prior=None):
                    active()
                    result = await self.tool.execute(envelope, plan, scope, version, ids)
                    evidence = admit_materials(result, prior)
                    logger.info(
                        "material.lookup trace=%s request=%s release=%s receipt=%s rows=%d",
                        result.trace_id,
                        result.request_id,
                        version.release_id,
                        result.receipt.receipt_id,
                        result.receipt.total,
                    )
                    return evidence

                evidence = await query()
                rows = evidence.result.receipt.items
                outcome = "ok" if rows else "empty"
                candidates = None
                if rows and plan.grades:
                    groups = [
                        [
                            r.record_id
                            for r in rows
                            if r.grade in grade_variants(g) and (not base or r.base == base)
                        ]
                        for g, base in zip(plan.grades, plan.target_bases, strict=True)
                    ]
                    candidates = {rid for group in groups for rid in group}
                    if not all(groups):
                        outcome = "incomplete"
                    elif any(len(group) != 1 for group in groups):
                        outcome = "ambiguous"
                    else:
                        ids = tuple(group[0] for group in groups)
                        if len(set(ids)) != len(ids):
                            outcome = "ambiguous"
                        else:
                            evidence = await query(ids, evidence)
                analysis = (
                    MaterialAnalysis(outcome="incomplete", fields=plan.fields, facts=())
                    if outcome == "incomplete"
                    else analyze_materials(evidence, outcome, candidates)
                )
                active()
                await self.tool.bind(envelope, scope)
                active()
                return analysis
        except TimeoutError as exc:
            raise MaterialFailure("TIMEOUT") from exc
