import type {
  AuditRecord,
  BadCaseRecord,
  BadCaseStatus,
  QueryLogRecord,
  QueryActor,
} from "@/types/observability";

import { consoleFetchJson } from "@/modules/console/api/client";
import { datasourcesMock, queryCatalogMock } from "@/modules/console/api/mock/governance";
import {
  auditLogsMock,
  badCandidatesMock,
  badCasesMock,
  queryLogsMock,
} from "@/modules/console/api/mock/observability";
import { overviewMock } from "@/modules/console/api/mock/overview";
import type {
  BadCandidate,
  BadCandidateCapturePayload,
  BadCaseReviewPayload,
  DatasourceInfo,
  KnowledgeBaseRuntimeSnapshot,
  OverviewPayload,
  PoliciesPayload,
  QueryCatalogEntry,
  QueryDetail,
  OperationSnapshotDto,
} from "@/modules/console/api/types";
import type { OperationSnapshotV1 } from "@shared/operation-snapshot";
import type { OperationReviewV1 } from "@shared/operation-review";
import { ConsoleApiError } from "@/modules/console/api/types";

export {
  activateEntityRegistryRelease,
  createEntityDraft,
  getEntityRegistryOverview,
  listEntityRegistryBindingOptions,
  listEntityRegistryBindingSources,
  listEntityDrafts,
  listEntityRegistryReleases,
  publishEntityRegistry,
  updateEntityDraft,
  validateEntityRegistry,
} from "@/modules/console/api/entityRegistry";
export {
  explainEffectiveAccess,
  getAccessReview,
  getAuthorizationCutoverReadiness,
} from "@/modules/console/api/authorizationOperations";
export type { AccessReviewQuery } from "@/modules/console/api/authorizationOperations";

// The operations console is an audit surface, not a demo.  Runtime builds must
// read the API-backed records; mock payloads remain available only to tests.
const useMock = import.meta.env.MODE === "test" && import.meta.env.VITE_AI_CONSOLE_MOCK === "true";
let badCaseState = [...badCasesMock];

async function delay<T>(payload: T): Promise<T> {
  await new Promise((resolve) => window.setTimeout(resolve, 260));
  return payload;
}

export async function getOverview(): Promise<OverviewPayload> {
  if (useMock) {
    return delay(overviewMock);
  }

  return consoleFetchJson<OverviewPayload>("/api/admin/overview");
}

export async function getKnowledgeBaseRuntime(): Promise<KnowledgeBaseRuntimeSnapshot> {
  return consoleFetchJson<KnowledgeBaseRuntimeSnapshot>(
    "/api/admin/knowledge-bases/runtime",
    undefined,
    { credentialMode: "session-only" },
  );
}

export async function getOperationSnapshot(requestId: string): Promise<OperationSnapshotDto> {
  try {
    const snapshot = await consoleFetchJson<OperationSnapshotV1>(
      `/api/admin/operations/requests/${encodeURIComponent(requestId)}`,
      undefined,
      { credentialMode: "session-only" },
    );
    return mapOperationSnapshot(snapshot);
  } catch (error) {
    throw mapOperationSnapshotError(error);
  }
}

export async function downloadOperationDiagnostic(requestId: string): Promise<void> {
  const payload: import("@shared/operation-snapshot").OperationDiagnosticExportRequest = {
    kind: "operation_snapshot", fmt: "json", requestId,
  };
  const result = await consoleFetchJson<import("@shared/operation-snapshot").OperationDiagnosticExportV1>(
    "/api/admin/exports", { method: "POST", body: JSON.stringify(payload) },
    { credentialMode: "session-only" },
  );
  const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "operation-diagnostic.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function getOperationReview(requestId: string): Promise<OperationReviewV1> {
  try {
    return await consoleFetchJson<OperationReviewV1>(
      `/api/admin/operations/requests/${encodeURIComponent(requestId)}/review`,
      undefined,
      { credentialMode: "session-only" },
    );
  } catch (error) {
    if (!(error instanceof ConsoleApiError)) throw error;
    if (error.status === 403) {
      throw new ConsoleApiError(
        "permission-denied",
        "Administrator access is required.",
        403,
        "operation_review_forbidden",
      );
    }
    if (error.status === 404) {
      throw new ConsoleApiError(
        "empty",
        "Operation review is unavailable.",
        404,
        "operation_review_not_found",
      );
    }
    if (error.status === 503) {
      throw new ConsoleApiError(
        "error",
        "Operation review is unavailable.",
        503,
        "operation_review_unavailable",
      );
    }
    throw error;
  }
}

function mapOperationSnapshot(snapshot: OperationSnapshotV1): OperationSnapshotDto {
  return {
    schemaVersion: snapshot.schema_version,
    requestId: snapshot.request_id,
    traceId: snapshot.trace_id,
    generatedAt: snapshot.generated_at,
    overallStatus: snapshot.overall_status,
    runtime: {
      releaseId: snapshot.runtime.release_id,
      configurationVersion: snapshot.runtime.configuration_version,
      capabilityRegistryVersion: snapshot.runtime.capability_registry_version,
      dataProfileVersion: snapshot.runtime.data_profile_version,
      sourceBindingVersion: snapshot.runtime.source_binding_version,
      policySnapshotVersion: snapshot.runtime.policy_snapshot_version,
      indexVersions: [...snapshot.runtime.index_versions],
    },
    stages: snapshot.stages.map((stage) => ({
      layer: stage.layer,
      status: stage.status,
      authority: stage.authority,
      sourceKinds: [...stage.source_kinds],
      durationMs: stage.duration_ms,
      artifactRefs: stage.artifact_refs.map((artifact) => ({
        artifactType: artifact.artifact_type,
        artifactId: artifact.artifact_id,
        artifactHash: artifact.artifact_hash,
        revision: artifact.revision,
      })),
      metrics: stage.metrics.map((metric) => ({
        name: metric.name,
        value: metric.value,
        unit: metric.unit,
      })),
      reasonCodes: [...stage.reason_codes],
    })),
    availability: snapshot.availability.map((source) => ({
      sourceKind: source.source_kind,
      status: source.status,
      reasonCodes: [...source.reason_codes],
    })),
    auditSummary: {
      recordCount: snapshot.audit_summary.record_count,
      allowedCount: snapshot.audit_summary.allowed_count,
      deniedCount: snapshot.audit_summary.denied_count,
      failedCount: snapshot.audit_summary.failed_count,
      reasonCodes: [...snapshot.audit_summary.reason_codes],
    },
  };
}

function mapOperationSnapshotError(error: unknown): unknown {
  if (!(error instanceof ConsoleApiError)) return error;
  if (error.status === 403) {
    return new ConsoleApiError(
      "permission-denied",
      "Administrator access is required.",
      403,
      "operation_snapshot_forbidden",
    );
  }
  if (error.status === 404) {
    return new ConsoleApiError(
      "empty",
      "Operation snapshot is unavailable.",
      404,
      "operation_snapshot_not_found",
    );
  }
  if (error.status === 503) {
    return new ConsoleApiError(
      "error",
      "Operation snapshot is unavailable.",
      503,
      "operation_snapshot_unavailable",
    );
  }
  return error;
}

export async function getTraceQueries(limit = 200, actorId?: string): Promise<QueryLogRecord[]> {
  if (useMock) {
    return delay(queryLogsMock.filter((record) => !actorId || record.actor_id === actorId).slice(0, limit));
  }

  const actorFilter = actorId ? `&actor_id=${encodeURIComponent(actorId)}` : "";
  return consoleFetchJson<QueryLogRecord[]>(`/api/observability/queries?limit=${limit}${actorFilter}`);
}

export async function getQueryActors(): Promise<QueryActor[]> {
  if (useMock) return [];
  return consoleFetchJson<QueryActor[]>("/api/observability/query-actors");
}

export async function getQueryDetail(requestId: string): Promise<QueryDetail> {
  if (useMock) {
    const query = queryLogsMock.find((record) => record.request_id === requestId);
    if (!query) {
      throw new ConsoleApiError("error", "Trace 详情不存在。", 404);
    }
    return delay({
      query,
      audit: auditLogsMock.filter((record) => record.request_id === requestId),
    });
  }

  return consoleFetchJson<QueryDetail>(`/api/observability/queries/${requestId}`);
}

export async function getBadCandidates(limit = 50): Promise<BadCandidate[]> {
  if (useMock) {
    return delay(badCandidatesMock.slice(0, limit));
  }

  return consoleFetchJson<BadCandidate[]>(`/api/observability/bad-candidates?limit=${limit}`);
}

export async function captureBadCandidate(
  requestId: string,
  payload: BadCandidateCapturePayload,
): Promise<BadCaseRecord> {
  if (useMock) {
    const existing = badCaseState.find((record) => record.metadata.source_request_id === requestId);
    if (existing) {
      return delay(existing);
    }
    const candidate = badCandidatesMock.find((record) => record.request_id === requestId);
    if (!candidate) {
      throw new ConsoleApiError("error", "Bad case candidate 不存在。", 404);
    }
    const next: BadCaseRecord = {
      case_id: `bc-${requestId}`,
      status: "pending",
      query: candidate.standalone_query || candidate.answer_preview || candidate.request_id,
      label: payload.label,
      metadata: {
        source_request_id: candidate.request_id,
        candidate_reason: candidate.candidate_reason,
        route: candidate.route,
        query_type: candidate.query_type,
        kb_id: candidate.kb_id,
        db_query_id: candidate.db_query_id,
        latency_ms: candidate.latency_ms,
        table_fact_hits: candidate.table_fact_hits,
        vector_hits: candidate.vector_hits,
        rerank_hits: candidate.rerank_hits,
        refused: candidate.refused,
        reason_codes: candidate.reason_codes,
        answer_preview: candidate.answer_preview,
        target_module: payload.target_module,
        expected_answer: payload.expected_answer ?? "",
        review_note: payload.note ?? "",
      },
      created_at: new Date().toISOString(),
      promoted_at: null,
      schema_version: 1,
    };
    badCaseState = [next, ...badCaseState];
    return delay(next);
  }

  return consoleFetchJson<BadCaseRecord>(
    `/api/observability/bad-candidates/${encodeURIComponent(requestId)}/capture`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function getQueryCatalog(): Promise<QueryCatalogEntry[]> {
  if (useMock) {
    return delay(queryCatalogMock);
  }

  return consoleFetchJson<QueryCatalogEntry[]>("/api/admin/query-catalog");
}

export async function getPolicies(): Promise<PoliciesPayload> {
  return consoleFetchJson<PoliciesPayload>("/api/admin/policies");
}

export async function getDatasources(): Promise<DatasourceInfo[]> {
  if (useMock) {
    return delay(datasourcesMock);
  }

  return consoleFetchJson<DatasourceInfo[]>("/api/admin/datasources");
}

export async function getAuditLogs(limit = 200): Promise<AuditRecord[]> {
  if (useMock) {
    return delay(auditLogsMock.slice(0, limit));
  }

  return consoleFetchJson<AuditRecord[]>(`/api/observability/audit?limit=${limit}`);
}

export async function getBadCases(status?: BadCaseStatus): Promise<BadCaseRecord[]> {
  if (useMock) {
    const cases = status ? badCaseState.filter((record) => record.status === status) : badCaseState;
    return delay(cases);
  }

  const query = status ? `?status=${status}` : "";
  return consoleFetchJson<BadCaseRecord[]>(`/api/observability/badcases${query}`);
}

export async function updateBadCaseReview(
  caseId: string,
  payload: BadCaseReviewPayload,
): Promise<BadCaseRecord> {
  if (useMock) {
    const target = badCaseState.find((record) => record.case_id === caseId);
    if (!target) {
      throw new ConsoleApiError("error", "Bad case 不存在。", 404);
    }
    if (target.status !== "pending") {
      throw new ConsoleApiError("error", "该 Bad Case 已不是 pending 状态。", 409);
    }
    const next: BadCaseRecord = {
      ...target,
      label: payload.label ?? target.label,
      metadata: {
        ...target.metadata,
        ...(payload.target_module !== undefined ? { target_module: payload.target_module } : {}),
        ...(payload.expected_answer !== undefined
          ? { expected_answer: payload.expected_answer }
          : {}),
        ...(payload.note !== undefined ? { review_note: payload.note } : {}),
      },
    };
    badCaseState = badCaseState.map((record) => (record.case_id === caseId ? next : record));
    return delay(next);
  }

  return consoleFetchJson<BadCaseRecord>(
    `/api/observability/badcases/${encodeURIComponent(caseId)}/review`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function promoteBadCase(caseId: string): Promise<BadCaseRecord> {
  if (useMock) {
    const promoted = badCaseState.find((record) => record.case_id === caseId);
    if (!promoted) {
      throw new ConsoleApiError("error", "Bad case 不存在。", 404);
    }
    const next: BadCaseRecord = {
      ...promoted,
      status: "promoted",
      promoted_at: new Date().toISOString(),
    };
    badCaseState = badCaseState.map((record) => (record.case_id === caseId ? next : record));
    return delay(next);
  }

  return consoleFetchJson<BadCaseRecord>(`/api/observability/badcases/${caseId}/promote`, {
    method: "POST",
  });
}

export async function rejectBadCase(caseId: string): Promise<BadCaseRecord> {
  if (useMock) {
    const target = badCaseState.find((record) => record.case_id === caseId);
    if (!target) {
      throw new ConsoleApiError("error", "Bad case 不存在。", 404);
    }
    if (target.status !== "pending") {
      throw new ConsoleApiError("error", "该 Bad Case 已不是 pending 状态。", 409);
    }
    const next: BadCaseRecord = { ...target, status: "rejected" };
    badCaseState = badCaseState.map((record) => (record.case_id === caseId ? next : record));
    return delay(next);
  }

  return consoleFetchJson<BadCaseRecord>(`/api/observability/badcases/${caseId}/reject`, {
    method: "POST",
  });
}

export function isConsoleApiError(error: unknown): error is ConsoleApiError {
  return error instanceof ConsoleApiError;
}
