import type { AuditRecord, BadCaseRecord, QueryLogRecord } from "@/types/observability";
import type {
  OperationArtifactType,
  OperationAvailabilityStatus,
  OperationLayer,
  OperationMetricName,
  OperationMetricUnit,
  OperationOverallStatus,
  OperationSourceKind,
  OperationStageAuthority,
  OperationStageStatus,
} from "@shared/operation-snapshot";
export type {
  AuditSummaryV1,
  AvailabilityV1,
  OperationArtifactType,
  OperationAvailabilityStatus,
  OperationLayer,
  OperationMetricName,
  OperationMetricUnit,
  OperationOverallStatus,
  OperationSnapshotV1,
  OperationSourceKind,
  OperationStageAuthority,
  OperationStageStatus,
  OperationStageSequenceV1,
  OperationStageV1,
  RuntimeVersionProjectionV1,
  SafeArtifactRefV1,
  SafeMetricV1,
} from "@shared/operation-snapshot";
export type {
  AnswerQualityReviewV1,
  ComparisonAssessment,
  ComparisonVerdict,
  EvidencePreviewV1,
  ExecutionComparisonV1,
  LinkedBadCaseV1,
  OperationComparisonRowV1,
  OperationQuerySummaryV1,
  OperationReviewV1,
  QualityCheckId,
  QualityCheckStatus,
  QualityCheckV1,
  QualityVerdict,
} from "@shared/operation-review";
export type PageState = "loading" | "ready" | "empty" | "error" | "permission-denied";

export type RunStatus = "completed" | "running" | "failed";
export type IndexStatus = "ready" | "active" | "building" | "failed";

export interface EvidenceItem {
  id: string;
  source: string;
  score: number;
  preview: string;
}

export interface KpiItem {
  id: string;
  label: string;
  value: string;
  delta: string;
  deltaUp: boolean;
  tone: "blue" | "success" | "warning" | "danger" | "purple";
  icon: string;
}

export interface FailureSample {
  id: string;
  query: string;
  reason: string;
  expected: string;
  actual: string;
  evidence: EvidenceItem[];
}

export interface NamedOption {
  id: string;
  name: string;
  summary: string;
}

export interface IndexOption extends NamedOption {
  status: IndexStatus;
}

export interface DatasetOption {
  id: string;
  name: string;
  size: number;
  summary: string;
}

export interface OverviewTrendPoint {
  date: string;
  requests: number;
  p95: number;
  avg: number;
}

export interface OverviewRouteShare {
  route: string;
  label: string;
  value: number;
}

export type KbHealthStatus =
  | "ready"
  | "partial_ready"
  | "indexing"
  | "staging_only"
  | "no_vectors"
  | "index_unavailable"
  | "stale"
  | "needs_attention"
  | "empty"
  | "healthy"
  | "degraded";

export interface OverviewKbHealth {
  kbId: string;
  name: string;
  status: KbHealthStatus;
  fileCount: number;
  indexNote: string;
  canQuery?: boolean;
  reason?: string;
  actionHint?: string | null;
  activeChunkCount?: number;
  storedChunkCount?: number;
  uniqueChunkCount?: number;
  activeCollection?: string | null;
  registryCollection?: string | null;
  stagingCollection?: string | null;
}

export interface OverviewPayload {
  metrics: KpiItem[];
  trend: OverviewTrendPoint[];
  routeShare: OverviewRouteShare[];
  anomalies: QueryLogRecord[];
  pendingBadCases: BadCaseRecord[];
  kbHealth: OverviewKbHealth[];
}

export type ComparisonCoverageStageCode =
  | "received"
  | "routed"
  | "authorized"
  | "executed"
  | "retrieved"
  | "compared";

export interface ComparisonCoverageStage {
  code: ComparisonCoverageStageCode;
  count: number;
}

export interface ComparisonCoverageResponse {
  schema_version: "execution-evidence-coverage.v1";
  query_log_window: number;
  comparison_records_total: number;
  stages: ComparisonCoverageStage[];
  terminal_dispositions: Record<string, number>;
}

export type KnowledgeBaseRuntimeHealth = KbHealthStatus;
export type KnowledgeBaseDocumentState =
  | "active"
  | "staged_only"
  | "multi_collection"
  | "missing"
  | "processing"
  | "failed"
  | "index_unavailable";

export interface KnowledgeBaseCollectionStat {
  collection: string;
  chunkCount: number;
  roles: string[];
}

export interface KnowledgeBaseRuntimeDocument {
  jobId: string;
  fileId: string;
  filename: string;
  contentType: string;
  contentHash: string | null;
  status: string;
  stage: string | null;
  progress: number;
  enabled: boolean;
  error: string | null;
  createdAt: string;
  updatedAt: string;
  activeChunkCount: number;
  storedChunkCount: number;
  uniqueChunkCount: number;
  collectionStats: KnowledgeBaseCollectionStat[];
  dataState: KnowledgeBaseDocumentState;
  retrievable: boolean;
}

export interface KnowledgeBaseRuntimeIndex {
  indexId: string;
  version: number;
  collection: string;
  status: string;
  chunkCount: number;
  embeddingFingerprint: string;
  createdAt: string;
  activatedAt: string | null;
}

export interface KnowledgeBaseRuntimeItem {
  kbId: string;
  name: string;
  ownerActorId: string | null;
  ownerDisplayName: string | null;
  registryCollection: string;
  activeCollection: string;
  stagingCollection: string;
  health: KnowledgeBaseRuntimeHealth;
  healthNote: string;
  fileCount: number;
  readyFileCount: number;
  processingFileCount: number;
  attentionFileCount: number;
  activeChunkCount: number;
  storedChunkCount: number;
  uniqueChunkCount: number;
  createdAt: string | null;
  updatedAt: string | null;
  documents: KnowledgeBaseRuntimeDocument[];
  indexes: KnowledgeBaseRuntimeIndex[];
}

export interface KnowledgeBaseRuntimeSnapshot {
  generatedAt: string;
  source: "runtime_state";
  persistenceBackend: string;
  embeddingModel: string;
  embeddingFingerprint: string;
  kpis: {
    totalKnowledgeBases: number;
    healthyKnowledgeBases: number;
    indexingKnowledgeBases: number;
    attentionDocuments: number;
  };
  knowledgeBases: KnowledgeBaseRuntimeItem[];
}

// Batch 6 is deliberately a diagnostic projection. These payloads come from
// the authorization control plane and must never be re-derived in the browser.
export type AuthorizationDecision = "ALLOW" | "DENY";
export type AuthorizationRuntimeMode = "legacy" | "shadow" | "enforce";
export type AccessReviewSeverity = "INFO" | "WARNING" | "HIGH" | "BLOCKER";
export type AccessReviewCategory =
  | "SECURITY"
  | "DATA_GOVERNANCE"
  | "LEGACY_COMPATIBILITY"
  | "EXPIRY"
  | "OPERATIONAL";

export interface AuthorizationExplainRequest {
  user_id: string;
  resource_type: "KNOWLEDGE_BASE" | "DATABASE_SOURCE" | "DATA_QUERY_RULE";
  resource_id: string;
  action: "QUERY";
}

export interface AuthorizationExplainResponse {
  actor_id: string;
  resource_type: "KNOWLEDGE_BASE" | "DATABASE_SOURCE" | "DATA_QUERY_RULE";
  resource_id: string;
  action: "QUERY";
  decision: AuthorizationDecision;
  runtime_mode: AuthorizationRuntimeMode;
  authorization_revision: number;
  effective_decision_source: "V1" | "V2";
  account_status: string;
  functional_capability: string;
  functional_capability_allowed: boolean;
  roles: Array<{ role_id: string; role_key: string; name: string }>;
  memberships: Array<{
    membership_id: string;
    department_id: string;
    department_code: string | null;
    department_name: string | null;
    department_status: string | null;
    membership_type: string;
    membership_status: string;
    access_enabled: boolean;
    valid_from: string | null;
    valid_until: string | null;
    participates_in_v2: boolean;
    reason_codes: string[];
  }>;
  v1_allowed: boolean;
  v2_allowed: boolean;
  resource_available: boolean;
  availability_reason: string | null;
  resource_sources: Array<{
    source_kind: string;
    grant_id: string;
    subject_type: string;
    subject_id: string;
    membership_id: string | null;
    membership_type: string | null;
    status: string | null;
    valid_from: string | null;
    valid_until: string | null;
    grant_reason: string | null;
  }>;
  reason_codes: string[];
  evaluated_at: string;
  data_query_rule?: {
    rule_id: string;
    source_id: string;
    source_authorized: boolean;
    rule_authorized: boolean;
    enabled: boolean;
    ready: boolean;
    source_ready: boolean;
    source_sources: AuthorizationExplainResponse["resource_sources"];
  } | null;
}

export interface AccessReviewFinding {
  code: string;
  severity: AccessReviewSeverity;
  category: AccessReviewCategory;
  subject_id: string | null;
  resource_id: string | null;
  summary: string;
  evidence: string[];
  recommended_action: string;
}

export interface AccessReviewSummary {
  BLOCKER: number;
  HIGH: number;
  WARNING: number;
  INFO: number;
}

export interface AccessReviewResponse {
  findings: AccessReviewFinding[];
  summary: AccessReviewSummary;
  evaluated_revision: number;
  evaluated_at: string;
}

export interface AuthorizationCutoverReadiness {
  status: "READY" | "NOT_READY";
  runtime_mode: AuthorizationRuntimeMode;
  blocker_codes: string[];
  high_impact_count: number;
  unexpected_count: number;
  evaluated_revision: number;
  evaluated_at: string;
}

export interface OperationRuntimeVersionDto {
  releaseId: string | null;
  configurationVersion: string | null;
  capabilityRegistryVersion: string | null;
  dataProfileVersion: string | null;
  sourceBindingVersion: string | null;
  policySnapshotVersion: string | null;
  indexVersions: string[];
}

export interface OperationArtifactRefDto {
  artifactType: OperationArtifactType;
  artifactId: string;
  artifactHash: string | null;
  revision: number | null;
}

export interface OperationMetricDto {
  name: OperationMetricName;
  value: number;
  unit: OperationMetricUnit;
}

export interface OperationStageDto {
  layer: OperationLayer;
  status: OperationStageStatus;
  authority: OperationStageAuthority;
  sourceKinds: OperationSourceKind[];
  durationMs: number | null;
  artifactRefs: OperationArtifactRefDto[];
  metrics: OperationMetricDto[];
  reasonCodes: string[];
}

export interface OperationAvailabilityDto {
  sourceKind: OperationSourceKind;
  status: OperationAvailabilityStatus;
  reasonCodes: string[];
}

export interface OperationAuditSummaryDto {
  recordCount: number;
  allowedCount: number;
  deniedCount: number;
  failedCount: number;
  reasonCodes: string[];
}

export interface OperationSnapshotDto {
  schemaVersion: "operation-snapshot.v1";
  requestId: string;
  traceId: string;
  generatedAt: string;
  overallStatus: OperationOverallStatus;
  runtime: OperationRuntimeVersionDto;
  stages: OperationStageDto[];
  availability: OperationAvailabilityDto[];
  auditSummary: OperationAuditSummaryDto;
}

// P2-1: query + its joined audit rows (GET /api/observability/queries/{id}).
export interface QueryDetail {
  query: QueryLogRecord;
  audit: AuditRecord[];
  conversation?: import("@shared/observability").QueryConversationV1 | null;
}

// P2-2: auto-screened bad-case candidate (read-only; capturing into the
// BadCase queue stays a human action outside this endpoint).
export type BadCandidateReason = "refused" | "no_hits" | "slow" | "evidence_answer_conflict";

export interface BadCandidate extends QueryLogRecord {
  candidate_reason: BadCandidateReason;
}

export interface BadCandidateCapturePayload {
  label: string;
  target_module: string;
  expected_answer?: string;
  note?: string;
}

export interface BadCaseReviewPayload {
  label?: string;
  target_module?: string;
  expected_answer?: string;
  note?: string;
}

// P4-1: governance read views — pure projections, no mutation endpoint.
export interface QueryCatalogEntry {
  queryId: string;
  queryType: string;
  description: string;
  requiredSlots: string[];
  allowedRoles: string[];
  datasource: string;
}

export interface PolicyRoleSummary {
  role: string;
  label: string;
  userCount: number;
  activeUserCount: number;
  allowedQueryCount: number;
  restrictedFieldCount: number;
  isBuiltin: boolean;
}

export interface RowFilterPolicy {
  queryId: string;
  queryType: string;
  datasource: string;
  column: string;
  expression: string;
}

export interface FieldPolicy {
  queryId: string;
  datasource: string;
  field: string;
  kind: "masked" | "role_restricted";
  roles: string[];
}

export interface PolicyOverview {
  roleCount: number;
  policyCount: number;
  protectedDatasourceCount: number;
  deniedRecentCount: number;
  deniedWindowDays: number;
}

export interface PoliciesPayload {
  overview: PolicyOverview;
  roles: PolicyRoleSummary[];
  rowFilters: RowFilterPolicy[];
  fieldPolicies: FieldPolicy[];
  datasources: DatasourceInfo[];
}

export type DatasourceStatus = "configured" | "unreachable" | "disabled";

export interface DatasourceInfo {
  name: string;
  dialect: string;
  hostMasked: string;
  status: DatasourceStatus;
}

export type ConsoleApiErrorKind = "permission-denied" | "empty" | "error";

export class ConsoleApiError extends Error {
  readonly kind: ConsoleApiErrorKind;
  readonly status?: number;
  readonly code?: string;

  constructor(kind: ConsoleApiErrorKind, message: string, status?: number, code?: string) {
    super(message);
    this.name = "ConsoleApiError";
    this.kind = kind;
    this.status = status;
    this.code = code;
  }
}
