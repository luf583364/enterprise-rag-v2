export type ReportNarrativePlacementV1 =
  | "executive"
  | "performance"
  | "dimension"
  | "governance";

export interface ReportNarrativeSnapshotV1 {
  schema_version: "report-narrative-snapshot.v1";
  narrative_id: string;
  placement: ReportNarrativePlacementV1;
  audience: "management";
  title: string;
  body: string;
  claim_text_hash: string;
  claim_ids: string[];
  data_view_ids: string[];
  citation_ids: string[];
  evidence_ids: string[];
}
