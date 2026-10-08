/** Internal Execution binding. Frontend must not use this to grant scope or route. */
export interface GoalExecutionResolutionV1 {
  schema_version: "goal-execution-resolution.v1";
  target: "conversation" | "document" | "record_lookup" | "business_analysis" | "legacy_hybrid" | "knowledge_record" | "web_search";
  goal_ids: string[];
  route_plan_id: string;
  route_plan_revision: number;
  route_plan_hash: string;
  grant_id: string;
  grant_hash: string;
  request_id: string;
  trace_id: string;
  actor_id: string;
  role: string;
  workspace: "knowledge" | "business" | "hybrid" | "conversation";
  release_id: string;
  capability_registry_version: string;
  data_profile_version: string;
  source_binding_version: string;
  authorized_capability_ids: string[];
  authorized_source_ids: string[];
  authorized_entity_ids: string[];
  knowledge_base_ids: string[];
  document_ids: string[];
  attachment_refs: string[];
  row_policy_refs: string[];
  field_policy_refs: string[];
  period_start: string | null;
  period_end: string | null;
  reason_codes: string[];
}
