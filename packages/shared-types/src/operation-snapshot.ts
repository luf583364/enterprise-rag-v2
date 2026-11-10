export const OPERATION_SNAPSHOT_SCHEMA_VERSION =
  "operation-snapshot.v1" as const;

export const OPERATION_STAGE_LAYERS = [
  "query_routing",
  "execution",
  "evidence",
  "analysis",
  "delivery",
] as const;

export type OperationLayer = (typeof OPERATION_STAGE_LAYERS)[number];
export type OperationOverallStatus =
  | "complete"
  | "partial"
  | "legacy_only"
  | "failed"
  | "refused"
  | "clarification_required";
export type OperationStageStatus =
  | "succeeded"
  | "limited"
  | "failed"
  | "rejected"
  | "clarification_required"
  | "not_recorded"
  | "not_applicable";
export type OperationStageAuthority = "primary" | "legacy" | "none";
export type OperationSourceKind =
  | "query_log"
  | "audit"
  | "runtime_span"
  | "evidence_store";
export type OperationArtifactType =
  | "query_envelope"
  | "route_plan"
  | "execution_plan"
  | "execution_batch"
  | "evidence_bundle"
  | "analysis_output"
  | "delivery_plan"
  | "answer_view";
export type OperationMetricName =
  | "routing.goal_count"
  | "routing.missing_requirement_count"
  | "execution.node_count"
  | "execution.failed_node_count"
  | "execution.round_count"
  | "execution.tool_call_count"
  | "evidence.item_count"
  | "evidence.requirement_count"
  | "evidence.covered_requirement_count"
  | "evidence.conflict_count"
  | "evidence.limitation_count"
  | "analysis.candidate_claim_count"
  | "analysis.verified_claim_count"
  | "analysis.rejected_claim_count"
  | "analysis.limitation_count"
  | "delivery.section_count"
  | "delivery.block_count"
  | "delivery.citation_count";
export type OperationMetricUnit =
  | "count"
  | "ms"
  | "fraction"
  | "tokens"
  | "bytes";
export type OperationAvailabilityStatus =
  | "available"
  | "not_recorded"
  | "disabled"
  | "expired"
  | "unavailable"
  | "rejected";

/** Canonical wire contract returned by GET /api/admin/operations/requests/{request_id}. */
export interface RuntimeVersionProjectionV1 {
  release_id: string | null;
  configuration_version: string | null;
  capability_registry_version: string | null;
  data_profile_version: string | null;
  source_binding_version: string | null;
  policy_snapshot_version: string | null;
  index_versions: string[];
}

export interface SafeArtifactRefV1 {
  artifact_type: OperationArtifactType;
  artifact_id: string;
  artifact_hash: string | null;
  revision: number | null;
}

export interface SafeMetricV1 {
  name: OperationMetricName;
  value: number;
  unit: OperationMetricUnit;
}

export interface OperationStageV1 {
  layer: OperationLayer;
  status: OperationStageStatus;
  authority: OperationStageAuthority;
  source_kinds: OperationSourceKind[];
  duration_ms: number | null;
  artifact_refs: SafeArtifactRefV1[];
  metrics: SafeMetricV1[];
  reason_codes: string[];
}

export type OperationStageSequenceV1 = [
  OperationStageV1 & { layer: "query_routing" },
  OperationStageV1 & { layer: "execution" },
  OperationStageV1 & { layer: "evidence" },
  OperationStageV1 & { layer: "analysis" },
  OperationStageV1 & { layer: "delivery" },
];

export interface AvailabilityV1 {
  source_kind: OperationSourceKind;
  status: OperationAvailabilityStatus;
  reason_codes: string[];
}

export interface AuditSummaryV1 {
  record_count: number;
  allowed_count: number;
  denied_count: number;
  failed_count: number;
  reason_codes: string[];
}

export interface OperationSnapshotV1 {
  schema_version: typeof OPERATION_SNAPSHOT_SCHEMA_VERSION;
  request_id: string;
  trace_id: string;
  generated_at: string;
  overall_status: OperationOverallStatus;
  runtime: RuntimeVersionProjectionV1;
  stages: OperationStageSequenceV1;
  availability: AvailabilityV1[];
  audit_summary: AuditSummaryV1;
}

export interface OperationDiagnosticExportV1 {
  schema_version: "operation-diagnostic-export.v1";
  request_id: string;
  trace_id: string;
  generated_at: string;
  overall_status: OperationOverallStatus;
  runtime: RuntimeVersionProjectionV1;
  stages: Pick<OperationStageV1, "layer" | "status" | "duration_ms" | "reason_codes" | "metrics">[];
  availability: AvailabilityV1[];
}
export interface OperationDiagnosticExportRequest {
  kind: "operation_snapshot";
  fmt: "json";
  requestId: string;
}
