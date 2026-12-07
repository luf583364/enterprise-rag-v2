import type { VerifiedSectionEvent } from "@shared/events";

export function sectionEvent(requestId = "request", sequence = 1): VerifiedSectionEvent {
  return {
    type: "verified_section", schema_version: "verified-section-stream.v1",
    request_id: requestId, trace_id: requestId, sequence,
    section: {
      schema_version: "verified-section-view.v1", section_id: `section-${sequence}`,
      analysis_input_ref: { artifact_id: "analysis-1", revision: 1, artifact_hash: "a".repeat(64) },
      finding: { finding_id: `finding-${sequence}`, claim_id: `claim-${sequence}`, text: `已核验的事实 ${sequence}`,
        statement_kind: "fact", evidence_ids: ["evidence-1"], citation_ids: ["citation-1"] },
      citations: [{ schema_version: "citation-item.v2", citation_id: "citation-1", evidence_id: "evidence-1",
        source_type: "temporary_attachment", file_id: "attachment-1", file_name: "资料.docx", source_span: "paragraph:1" }],
    },
  };
}
