"""Analysis projection of verified DB records; no query or field inference."""

from app.domain.agent_run.analysis_output import (
    VerifiedDataCellV1,
    VerifiedDataColumnV1,
    VerifiedDataRowV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.evidence.candidates import BusinessRecordContent
from app.domain.query_routing.analysis_directive import AnalysisDirective
from app.domain.query_routing.hashing import canonical_sha256


class BusinessRecordDataViewProjector:
    def project(
        self,
        directive: AnalysisDirective,
        evidence: GovernedEvidenceBundle,
        snapshot: VerifiedAnalysisSnapshotV2,
    ) -> tuple[VerifiedDataViewV1, ...]:
        if directive.analysis_kind != "grounded_answer":
            return ()
        verified = {ref.evidence_id: ref.evidence_hash for ref in snapshot.evidence_refs}
        items = tuple(
            item
            for item in evidence.items
            if isinstance(item.candidate.content, BusinessRecordContent)
            and verified.get(item.evidence_id) == item.evidence_hash
        )
        if not items:
            return ()
        headers = items[0].candidate.content.columns
        if any(item.candidate.content.columns != headers for item in items):
            raise ValueError("business record column contracts differ")
        column_ids = tuple(f"db-column-{canonical_sha256(column)[:20]}" for column in headers)
        columns = tuple(
            VerifiedDataColumnV1(
                column_id=column_id,
                semantic_field_id=header,
                label_key=header,
                value_type="string",
                sensitivity="internal",
            )
            for column_id, header in zip(column_ids, headers, strict=True)
        )
        rows = tuple(
            VerifiedDataRowV1(
                row_id=item.candidate.content.record_id,
                cells=tuple(
                    VerifiedDataCellV1(
                        column_id=column_id,
                        value=item.candidate.content.values[header],
                        status="supported",
                        evidence_ids=(item.evidence_id,),
                    )
                    if item.candidate.content.values[header] is not None
                    else VerifiedDataCellV1(
                        column_id=column_id, status="missing", reason_code="SOURCE_VALUE_MISSING"
                    )
                    for column_id, header in zip(column_ids, headers, strict=True)
                ),
            )
            for item in items
        )
        return (
            VerifiedDataViewV1.create(
                data_view_id=f"db-record-view-{canonical_sha256([row.model_dump(mode='json') for row in rows])[:24]}",
                kind="record_set",
                title_key="查询记录",
                columns=columns,
                rows=rows,
            ),
        )
