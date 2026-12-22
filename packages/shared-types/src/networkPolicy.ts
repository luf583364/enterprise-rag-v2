/** Preferences are client input; all resolved context/provenance is server-owned. */
import type { ModelKind, ModelNetworkMode, ModelPurposeId } from "./modelAccess";

export type AnswerMethod = "intranet" | "cloud" | "web_search";
export type EgressPurpose = ModelPurposeId | "web_search";
export type NetworkSourceKind = "document" | "attachment" | "conversation_turn" | "public_web" | "database_record" | "analytics_summary" | "synthetic_tool_observation" | "business_tool_observation" | "skill_package";

export interface NetworkPreferenceV1 {
  contract_version: "network-policy.v1";
  answer_method: AnswerMethod;
  answer_model_entry_id?: string | null;
  expected_availability_revision: string;
}

export interface SessionNetworkBindingV1 {
  session_id: string;
  actor_id: string;
  workspace_id: string;
  data_profile_version: string;
  answer_method: AnswerMethod;
  answer_model_entry_id?: string | null;
  recipient_set_hash: string;
  revision: number;
  created_at: string;
}

export interface ResolvedNetworkContextV1 {
  schema_version: "resolved-network-context.v1";
  request_id: string;
  trace_id: string;
  actor_id: string;
  auth_session_id: string;
  workspace_id: string;
  conversation_session_id: string;
  network_binding_revision: number;
  answer_method: AnswerMethod;
  answer_model_entry_id?: string | null;
  recipient_set_hash: string;
  release_id: string;
  data_profile_version: string;
  source_binding_version: string;
  model_access_release_id: string;
  authorization_revision: number;
  network_policy_revision: number;
}

export interface SourceVersionRefV1 {
  kind: NetworkSourceKind;
  source_id: string;
  version: string;
  content_hash: string;
}

export interface EgressGrantCreateV1 {
  source_kind: "document" | "attachment";
  source_id: string;
  source_version: string;
  content_hash: string;
  destination_id: string;
  destination_revision: number;
  purpose: EgressPurpose;
  reason: string;
  expires_at?: string | null;
}

export interface EgressGrantV1 extends EgressGrantCreateV1 {
  grant_id: string;
  status: "ACTIVE" | "REVOKED";
  revision: number;
  approved_by: string;
  approved_at: string;
  revoked_by?: string | null;
  revoked_at?: string | null;
}

export interface EgressGrantStatusWriteV1 {
  expected_revision: number;
  status: "ACTIVE" | "REVOKED";
}

export interface SourceAuthorizationV1 {
  source: SourceVersionRefV1;
  in_request_scope: boolean;
  currently_readable: boolean;
  lineage_resolved: boolean;
  parents: SourceVersionRefV1[];
}

export interface TurnAdmissionV1 {
  source: SourceVersionRefV1;
  request_id: string;
  session_id: string;
  network_binding_revision: number;
  recipient_set_hash: string;
  purposes: EgressPurpose[];
}

export interface PurposeDestinationBindingV1 {
  model_access_release_id: string;
  purpose: EgressPurpose;
  network_mode: ModelNetworkMode;
  connection_id: string;
  connection_revision: number;
  credential_revision?: number | null;
  model_entry_id?: string | null;
  model_revision?: number | null;
  destination_id: string;
  destination_revision: number;
}

export interface EgressDecisionV1 {
  schema_version: "egress-decision.v1";
  outcome: "allow" | "deny";
  reason_code: string;
  policy_revision: number;
  checked_at: string;
  call_id: string;
}

/** Server-only, request-bound summary projection identity; never client authority. */
export interface AnalyticsSummaryInputV1 {
  schema_version: "analytics-summary-input.v1";
  source: SourceVersionRefV1;
  snapshot_hash: string;
  scope_grant_hash: string;
  runtime_lineage_hash: string;
  query_envelope_hash: string;
  prompt_hash: string;
  metric_ids: string[];
  source_ids: string[];
  authorized_until: string;
}

export interface AnalyticsSummaryPermitV1 {
  schema_version: "analytics-summary-permit.v1";
  summary: AnalyticsSummaryInputV1;
  context: ResolvedNetworkContextV1;
  binding: PurposeDestinationBindingV1;
}

/** Server-only synthetic projection identity; refs never prove origin on their own. */
export interface SyntheticPlanningInputV1 {
  schema_version: "synthetic-planning-input.v1";
  source: SourceVersionRefV1;
  producer_ref_hash: string;
  scenario_ref_hash: string;
  request_ref_hash: string;
  scope_grant_hash: string;
  runtime_lineage_hash: string;
  request_id: string;
  trace_id: string;
  actor_id: string;
  workspace_id: string;
  data_profile_version: string;
  release_id: string;
  source_binding_version: string;
  authorization_revision: number;
  grant_issued_at: string;
  grant_expires_at: string;
  grant_revalidate_at: string | null;
  planner_request_hash: string;
  step_index: number;
  result_ref_hashes: string[];
  observation_ref_hashes: string[];
  prompt_hash: string;
  authorized_until: string;
}

export interface SyntheticPlanningPermitV1 {
  schema_version: "synthetic-planning-permit.v1";
  input: SyntheticPlanningInputV1;
  context: ResolvedNetworkContextV1;
  binding: PurposeDestinationBindingV1;
}

export interface NetworkRecipientV1 {
  destination_id: string;
  destination_revision: number;
  display_name: string;
  service_host: string;
  purposes: EgressPurpose[];
}

export interface NetworkModelSummaryV1 {
  purpose_id: ModelPurposeId;
  display_name: string;
  model_id: string;
  model_kind: ModelKind;
}

export interface AnswerMethodAvailabilityV1 {
  answer_method: AnswerMethod;
  available: boolean;
  reason_code?: string | null;
  recipients: NetworkRecipientV1[];
  model_summary: NetworkModelSummaryV1[];
  answer_model_options?: AnswerModelOptionV1[];
}

export interface AnswerModelOptionV1 {
  reasoning_levels?: import("./modelAccess").ReasoningEffort[];
  reasoning_effort?: import("./modelAccess").ReasoningEffort | null;
  provider_key?: string | null;
  provider_display_name?: string | null;
  logo_asset_id?: string | null;
  model_entry_id: string;
  display_name: string;
  model_id: string;
  is_default: boolean;
}

export interface NetworkAvailabilityV1 {
  contract_version: "model-access.v1";
  availability_revision: string;
  default_answer_method?: AnswerMethod | null;
  methods: AnswerMethodAvailabilityV1[];
  network_binding_revision?: number | null;
  attachment_preauthorization?: AttachmentModelPreauthorizationV1 | null;
}

/** PUT /network-binding may return this projection only for the confirmed binding. */
export interface BoundNetworkAvailabilityV1 extends NetworkAvailabilityV1 {
  network_binding_revision: number;
}

/** Read-only preparation hint. Every actual send is authorized again server-side. */
export interface AttachmentModelPreauthorizationV1 {
  schema_version: "attachment-model-preauthorization.v1";
  policy_hash: string;
  recipients: {
    destination_id: string;
    destination_revision: number;
    purposes: ModelPurposeId[];
  }[];
}

/** Server-only request approval. No production issuer is configured by default. */
export interface BusinessPlanningApprovalV1 {
  schema_version: "business-planning-approval.v1";
  approval_id: string;
  revision: number;
  input_contract: "business-planning-observation.v1";
  context: ResolvedNetworkContextV1;
  binding: PurposeDestinationBindingV1;
  request_ref_hash: string;
  scope_grant_hash: string;
  runtime_lineage_hash: string;
  max_call_seconds: number;
  issued_at: string;
  expires_at: string;
}
export interface BusinessPlanningInputV1 {
  schema_version: "business-planning-input.v1";
  source: SourceVersionRefV1;
  approval_hash: string;
  planner_request_hash: string;
  prompt_hash: string;
  authorized_until: string;
}
export interface BusinessPlanningPermitV1 {
  schema_version: "business-planning-permit.v1";
  input: BusinessPlanningInputV1;
  approval: BusinessPlanningApprovalV1;
}
