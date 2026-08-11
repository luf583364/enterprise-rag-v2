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
  ComparisonRestrictedViewResponse,
  ComparisonVerdict,
  ExecutionEvidenceComparisonPage,
  ExecutionEvidenceComparisonQuery,
  ExecutionEvidenceComparisonRecord,
  ExecutionEvidenceComparisonSummary,
  OrchestrationGraphView,
  ReplayAccessPurpose,
} from "@shared/execution-evidence-comparison";

export type PageState = "loading" | "ready" | "empty" | "error" | "permission-denied";

export type RunStatus = "completed" | "running" | "failed";
export type IndexStatus = "ready" | "active" | "building" | "failed";

export interface EvidenceItem {
  id: string;
  source: string;
  score: number;
  preview: string;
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

export interface ModelExperimentOptions {
  datasets: DatasetOption[];
  indexes: IndexOption[];
  baselines: NamedOption[];
}

export interface ExperimentCandidate {
  id: string;
  name: string;
  summary: string;
  status: RunStatus;
  routeAcc: number;
  recall5: number;
  recall10: number;
  mrr: number;
  ndcg: number;
  citation: number;
  unsupported: number;
  p95: number;
}

export interface ExperimentRun {
  id: string;
  name: string;
  datasetId: string;
  dataset: string;
  baselineId: string;
  indexId: string;
  status: RunStatus;
  createdAt: string;
  summary: string;
  candidates: ExperimentCandidate[];
  failures: FailureSample[];
}

export interface TrendPoint {
  date: string;
  routeAcc: number;
  recall5: number;
  p95: number;
  unsupported: number;
}

export interface ModelExperimentsPayload {
  options: ModelExperimentOptions;
  experiments: ExperimentRun[];
  trend: TrendPoint[];
}

export interface ModelExperimentRunRequest {
  datasetId: string;
  indexId: string;
  baselineId: string;
  routerMode: string;
  topK: number;
  reranker: string;
  generatorModel: string;
}

export interface RetrievalFilters {
  datasetId: string;
  kbId: string;
  indexId: string;
  strategy: string;
  reranker: string;
  model: string;
  timeRange: string;
  clusterId: string;
}

export interface RetrievalKpi {
  id: string;
  label: string;
  value: string;
  delta: string;
  deltaUp: boolean;
  tone: "blue" | "success" | "warning" | "danger" | "purple";
  icon: string;
}

export interface RetrievalConfigResult {
  id: string;
  name: string;
  description: string;
  recall5: number;
  recall10: number;
  mrr: number;
  ndcg: number;
  citation: number;
  unsupported: number;
  p95: number;
}

export interface QueryCluster {
  id: string;
  name: string;
  total: number;
  failRate: number;
  topReason: string;
}

export interface FunnelStep {
  name: string;
  count: number;
  lossRate: number;
}

export interface RetrievalAnalysisPayload {
  filters: RetrievalFilters;
  kpis: RetrievalKpi[];
  configResults: RetrievalConfigResult[];
  topConfigs: RetrievalConfigResult[];
  clusters: QueryCluster[];
  funnel: FunnelStep[];
  failures: FailureSample[];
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
  metrics: RetrievalKpi[];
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
