import type { VerifiedSectionEvent } from "@shared/events";
import { isDeliveryCitation } from "./citationSources";

export function appendVerifiedSection(
  previous: VerifiedSectionEvent[], event: VerifiedSectionEvent, requestId: string,
): VerifiedSectionEvent[] {
  const section = event.section;
  const finding = section?.finding;
  const ref = section?.analysis_input_ref;
  const text = (value: unknown): value is string => typeof value === "string" && Boolean(value.trim());
  const ids = (value: unknown): value is string[] => Array.isArray(value) && value.length > 0 &&
    value.length <= 256 && value.every(text) && new Set(value).size === value.length;
  if (event.schema_version !== "verified-section-stream.v1" || event.request_id !== requestId ||
      !text(requestId) || !text(event.trace_id) || (previous.length > 0 && event.trace_id !== previous[0].trace_id) ||
      event.sequence !== previous.length + 1 || event.sequence > 128 ||
      section?.schema_version !== "verified-section-view.v1" || !text(section.section_id) ||
      !ref || !text(ref.artifact_id) || ref.revision !== 1 || !/^[a-f0-9]{64}$/.test(ref.artifact_hash) ||
      !finding || finding.statement_kind !== "fact" || !text(finding.claim_id) || !text(finding.finding_id) ||
      !text(finding.text) || finding.text.length > 16000 || !ids(finding.citation_ids) || !ids(finding.evidence_ids) ||
      !Array.isArray(section.citations) || section.citations.length !== finding.citation_ids.length ||
      section.citations.some(c => !isDeliveryCitation(c, "answer-view-model.v1") || !finding.citation_ids.includes(c.citation_id) || !finding.evidence_ids.includes(c.evidence_id)) ||
      new Set(section.citations.map(c => c.citation_id)).size !== section.citations.length ||
      new Set(section.citations.map(c => c.evidence_id)).size !== finding.evidence_ids.length ||
      previous.some(p => p.section.section_id === section.section_id ||
        p.section.analysis_input_ref.artifact_id === ref.artifact_id && p.section.finding.claim_id === finding.claim_id)) {
    throw new Error("Invalid verified section binding or sequence");
  }
  return [...previous, event];
}
