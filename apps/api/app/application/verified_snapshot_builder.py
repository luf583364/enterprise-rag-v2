"""Freeze only verified Claim projections for later delivery and reporting."""

from __future__ import annotations

import hashlib
import json

from app.domain.agent_run.claim_verifier import ClaimVerificationResult
from app.domain.agent_run.claims import VerifiedAnalysisSnapshot
from app.domain.agent_run.evidence import EvidenceBundle


class VerifiedSnapshotBuilder:
    def build(
        self,
        bundle: EvidenceBundle,
        verification: ClaimVerificationResult,
    ) -> VerifiedAnalysisSnapshot:
        if not verification.verified_claims:
            raise ValueError("cannot build a verified snapshot without verified claims")
        evidence_ids = sorted(
            {item_id for claim in verification.verified_claims for item_id in claim.evidence_ids}
        )
        evidence = [item for item in bundle.items if item.item_id in evidence_ids]
        if len(evidence) != len(evidence_ids):
            raise ValueError("verified claim references absent evidence")
        kpis = [kpi for item in evidence for kpi in _projection_list(item.content, "kpis")]
        charts = [chart for item in evidence for chart in _projection_list(item.content, "charts")]
        tables = [table for item in evidence for table in _projection_list(item.content, "tables")]
        content = {
            "plan_id": bundle.plan_id,
            "claims": [claim.model_dump(mode="json") for claim in verification.verified_claims],
            "evidence_item_ids": evidence_ids,
            "kpis": kpis,
            "charts": charts,
            "tables": tables,
            "limitations": verification.limitations,
            "data_as_of": min(item.data_as_of for item in evidence).isoformat(),
        }
        content_hash = hashlib.sha256(
            json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest()
        return VerifiedAnalysisSnapshot(
            plan_id=bundle.plan_id,
            verified_claims=verification.verified_claims,
            evidence_item_ids=evidence_ids,
            kpis=kpis,
            chart_specs=charts,
            table_previews=tables,
            limitations=verification.limitations,
            data_as_of=min(item.data_as_of for item in evidence),
            content_hash=content_hash,
        )


def _projection_list(content: dict, key: str) -> list[dict]:
    result = content.get("result")
    if not isinstance(result, dict):
        return []
    value = result.get(key)
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []
