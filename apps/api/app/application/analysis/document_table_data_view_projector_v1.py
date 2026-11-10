"""Project canonical document-table Evidence into a verified Analysis data view."""

from __future__ import annotations

from app.domain.agent_run.analysis_output import (
    VerifiedDataCellV1,
    VerifiedDataColumnV1,
    VerifiedDataRowV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.generation.evidence_table import project_evidence_table
from app.domain.query_routing.analysis_directive import AnalysisDirective
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.retrieval.table_text_renderer import has_repeated_caption_headers


class DocumentTableDataViewProjectorV1:
    """Preserve verified canonical rows without asking an LLM to rebuild them."""

    def project(
        self,
        directive: AnalysisDirective,
        evidence: GovernedEvidenceBundle,
        snapshot: VerifiedAnalysisSnapshotV2,
    ) -> tuple[VerifiedDataViewV1, ...]:
        admitted_ids = {item.evidence_id for item in snapshot.evidence_refs}
        admitted_items = tuple(item for item in evidence.items if item.evidence_id in admitted_ids)
        projection = project_evidence_table(
            directive.resolved_query,
            admitted_items,
            require_query_match=False,
        )
        if projection is None:
            return ()
        # Legacy OCR sometimes used a full-width caption as every column name.
        # The source may still support a verified textual answer, but presenting
        # those names as a governed table would imply a column mapping we lack.
        if has_repeated_caption_headers("headers: " + " / ".join(projection.headers)):
            return ()

        rows = tuple(
            row
            for row in projection.rows
            if row.evidence_id is not None and row.evidence_id in admitted_ids
        )
        if not rows:
            return ()

        column_ids = tuple(
            f"document-table-column-{canonical_sha256({'header': header})[:20]}"
            for header in projection.headers
        )
        columns = tuple(
            VerifiedDataColumnV1(
                column_id=column_id,
                semantic_field_id=f"document_table.{canonical_sha256(header)[:20]}",
                label_key=header,
                value_type="string",
                sensitivity="internal",
            )
            for column_id, header in zip(column_ids, projection.headers, strict=True)
        )
        verified_rows = tuple(
            VerifiedDataRowV1(
                row_id=(
                    "document-table-row-"
                    f"{ordinal:04d}-"
                    f"{canonical_sha256({'table_id': projection.table_id, 'row_id': row.row_id})[:20]}"
                ),
                cells=tuple(
                    VerifiedDataCellV1(
                        column_id=column_id,
                        value=value,
                        status="supported",
                        evidence_ids=(row.evidence_id,),
                    )
                    for column_id, value in zip(column_ids, row.cells, strict=True)
                ),
            )
            for ordinal, row in enumerate(rows, start=1)
        )
        view_fingerprint = {
            "file_id": projection.file_id,
            "table_id": projection.table_id,
            "headers": projection.headers,
            "rows": tuple(row.row_id for row in rows),
        }
        return (
            VerifiedDataViewV1.create(
                data_view_id=(f"document-table-view-{canonical_sha256(view_fingerprint)[:20]}"),
                kind="record_set",
                title_key=projection.title,
                columns=columns,
                rows=verified_rows,
            ),
        )
