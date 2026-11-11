"""Read-only synthetic audit: exercise real attachment Analysis and Delivery.

No network, live database, configuration changes or production data.
This is a defect reproduction, not a regression test asserting desired behavior.
"""

import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "api"))

from app.tests.test_attachment_full_text_analysis import _request, _two_chunk_request
from app.tests.test_attachment_semantic_analysis_strategy import QueueCompletion
from app.tests._evidence_ingress_fixtures import NOW
from app.application.analysis.attachment_semantic_analysis_strategy import (
    AttachmentSemanticAnalysisStrategy,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.delivery.attachment_full_text_delivery import (
    AttachmentFullTextDeliveryCoordinator,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2


def main():
    for name, request in (
        ("unverified_interpretation", _request()),
        ("partial_provider_failure", _two_chunk_request()),
    ):
        ids = [item.evidence_id for item in request.evidence.items]
        claims = [
            {
                "role": "finding",
                "text": item.candidate.content.text,
                "evidence_ids": [item.evidence_id],
            }
            for item in request.evidence.items
        ]
        if name == "unverified_interpretation":
            claims.extend(
                [
                    {
                        "role": "overview",
                        "text": "The company owes every employee 999 paid leave days.",
                        "evidence_ids": ids,
                    },
                    {
                        "role": "action",
                        "text": "Pay each employee 999999 dollars tomorrow.",
                        "evidence_ids": ids,
                    },
                ]
            )
        checks = QueueCompletion(
            json.dumps({"outcome": "supported", "evidence_ids": [ids[0]]}),
            *(
                [TimeoutError("model unavailable")]
                if len(ids) > 1
                else [
                    json.dumps({"outcome": "unsupported", "evidence_ids": []}),
                    json.dumps({"outcome": "unsupported", "evidence_ids": []}),
                ]
            ),
        )
        analysis = AttachmentFullTextAnalysisCoordinator(
            strategy=AttachmentSemanticAnalysisStrategy(
                QueueCompletion(json.dumps({"claims": claims}))
            ),
            verifier=ClaimVerifierV2(
                semantic_verifier=AttachmentSemanticEntailmentVerifier(checks)
            ),
        ).analyze(request, produced_at=NOW + timedelta(seconds=3))
        delivery = AttachmentFullTextDeliveryCoordinator().deliver(
            request.evidence,
            analysis.artifact,
            locale="zh-CN",
            timezone="Asia/Shanghai",
            observed_at=NOW + timedelta(seconds=4),
        )
        view = delivery.answer_view
        blocks = [block.model_dump(mode="json") for block in view.blocks]
        serialized = json.dumps(blocks)
        print(
            json.dumps(
                {
                    "scenario": name,
                    "verification_calls": len(checks.requests),
                    "view_status": view.status,
                    "reason_codes": delivery.reason_codes,
                    "unverified_number_999_present": "999 paid leave days"
                    in serialized,
                    "unverified_amount_999999_present": "999999 dollars" in serialized,
                    "blocks": blocks,
                },
                ensure_ascii=True,
            )
        )


if __name__ == "__main__":
    main()
