/** Published registry definitions used by both administration and execution. */
export type Cardinality = "one_to_one" | "one_to_many" | "many_to_one" | "many_to_many";
export interface AssociationKey { namespace: string; fields: string[] }
export interface AssociationCapability {
  capability_id: string; source_id: string; display_name: string; version: string;
  output_fields: string[]; grain: string[]; identity_keys: AssociationKey[];
  input_keys: AssociationKey[]; max_input_keys: number;
}
export interface ResultRelation {
  schema_version: "result-relation.v1"; relation_id: string; version: string;
  status: "candidate" | "approved" | "disabled"; approval_ref: string;
  source_capability: string; target_capability: string; entity_namespace: string;
  source_fields: string[]; target_fields: string[]; source_grain: string[];
  target_grain: string[]; cardinality: Cardinality; max_keys: number;
}
export interface DocumentEntityScope {
  entity_id: string; kb_id: string; document_id: string; revision_id: string;
  release_id: string; content_hash: string; source_spans: string[]; heading: string;
}
export interface AssociationDefinition {
  association_id: string; display_name: string; state: "candidate" | "confirmed" | "disabled";
  basis: string; result_relation: ResultRelation | null; document_scope: DocumentEntityScope | null;
  source_versions: Record<string, string>; valid_from: string | null; valid_until: string | null;
}
export interface AssociationDraft {
  definition: AssociationDefinition; revision: number; updated_at: string; updated_by: string;
}
export interface AssociationInspection {
  draft: AssociationDraft; publication: "draft" | "published" | "changed";
  active_definition: AssociationDefinition | null; validation: "valid" | "invalid" | "not_checked";
  reason_codes: string[];
}
export interface AssociationCatalog {
  capabilities: AssociationCapability[]; associations: AssociationInspection[];
  active_release_id: string | null; limitations: string[];
}
export interface AssociationDocumentPreview {
  kb_id: string; document_id: string; display_name: string; revision_id: string;
  release_id: string; content_hash: string;
  chunks: { source_span: string; text: string; truncated: boolean; candidate_entity_ids: string[] }[];
}
