import { defineStore } from "pinia";
import { computed, ref } from "vue";

import { observabilityApi } from "@/api/observability";
import { useAuthStore } from "@/stores/auth";
import type {
  AuditRecord,
  BadCaseRecord,
  ConsoleSection,
  ConsoleStub,
  DonutItem,
  OverviewMetric,
  QueryLogRecord,
} from "@/types/observability";

const ROUTE_COLORS: Record<string, string> = {
  doc: "#1f4a85",
  db: "#7c5c1e",
  hybrid: "#2f6f68",
  chat: "#176b41",
  clarify: "#2368a2",
  unknown: "#8794a8",
};

export const TRACK_B_STUBS: ConsoleStub[] = [
  {
    id: "track-b",
    title: "Track B observability extensions",
    phase: "P4 extension / P6-P7 / P10",
    description:
      "Attribution taxonomy, dataset split, sample weight, multi-flywheel transfer, KPI summary, eval reports, and span-level trace detail require backend DTOs and endpoints before activation.",
    backendReady: false,
  },
  {
    id: "releases",
    title: "Pipeline Releases",
    phase: "P6 / P10",
    description:
      "Immutable release snapshots, manifest hash, activate, rollback, shadow and canary state are reserved here.",
    backendReady: false,
  },
  {
    id: "experiments",
    title: "Experiments",
    phase: "P10",
    description: "Experiment runs and frozen-set metrics will render here after release governance lands.",
    backendReady: false,
  },
  {
    id: "datasets",
    title: "Datasets",
    phase: "P10",
    description: "Dataset registry, split governance, train/eval isolation, and versioned samples.",
    backendReady: false,
  },
  {
    id: "query-catalog",
    title: "Query Catalog",
    phase: "P9",
    description: "Governed NL2Query catalog editor and diff view; backend remains source of truth.",
    backendReady: false,
  },
  {
    id: "policy",
    title: "Access Policy",
    phase: "P9",
    description: "Role-query and role-field matrix. Owner business truth is not guessed by the UI.",
    backendReady: false,
  },
  {
    id: "data-sources",
    title: "Data Sources",
    phase: "P9",
    description: "DataSource Registry and SecretProvider wiring for Oracle and future sources.",
    backendReady: false,
  },
  {
    id: "index-tree",
    title: "Index Tree",
    phase: "P8",
    description: "Corpus, document, chunk and index-version tree for reproducible retrieval.",
    backendReady: false,
  },
];

export const useConsoleStore = defineStore("console", () => {
  const auth = useAuthStore();
  const section = ref<ConsoleSection>("overview");
  const queries = ref<QueryLogRecord[]>([]);
  const audit = ref<AuditRecord[]>([]);
  const badcases = ref<BadCaseRecord[]>([]);
  const loading = ref(false);
  const promoting = ref<string | null>(null);
  const error = ref<string | null>(null);

  const pendingBadcases = computed(() => badcases.value.filter((item) => item.status === "pending"));
  const promotedBadcases = computed(() => badcases.value.filter((item) => item.status === "promoted"));

  const routeDonut = computed<DonutItem[]>(() => {
    const counts = countBy(queries.value, (item) => item.route || "unknown");
    return Object.entries(counts).map(([label, value]) => ({
      label,
      value,
      color: ROUTE_COLORS[label] ?? ROUTE_COLORS.unknown,
    }));
  });

  const latencyDonut = computed<DonutItem[]>(() => {
    const buckets: Record<string, number> = {
      "0-500ms": 0,
      "500-1500ms": 0,
      "1.5-5s": 0,
      "5s+": 0,
    };
    for (const record of queries.value) {
      if (record.latency_ms < 500) buckets["0-500ms"] += 1;
      else if (record.latency_ms < 1500) buckets["500-1500ms"] += 1;
      else if (record.latency_ms < 5000) buckets["1.5-5s"] += 1;
      else buckets["5s+"] += 1;
    }
    return [
      { label: "0-500ms", value: buckets["0-500ms"], color: "#176b41" },
      { label: "500-1500ms", value: buckets["500-1500ms"], color: "#1f4a85" },
      { label: "1.5-5s", value: buckets["1.5-5s"], color: "#a9670f" },
      { label: "5s+", value: buckets["5s+"], color: "#a33b2f" },
    ].filter((item) => item.value > 0);
  });

  const overviewMetrics = computed<OverviewMetric[]>(() => {
    const total = queries.value.length;
    const refused = queries.value.filter((item) => item.refused).length;
    const denied = audit.value.filter((item) => item.outcome === "denied").length;
    const errors = audit.value.filter((item) => item.outcome === "error").length;
    return [
      { label: "Requests", value: String(total), sub: "query log records", tone: "info" },
      { label: "P95 latency", value: formatMs(percentile(queries.value.map((q) => q.latency_ms), 0.95)), sub: "client aggregate", tone: "neutral" },
      { label: "Refused", value: String(refused), sub: percent(refused, total), tone: refused ? "warning" : "success" },
      { label: "DB denied", value: String(denied), sub: "policy guard", tone: denied ? "warning" : "success" },
      { label: "DB errors", value: String(errors), sub: "audit outcome", tone: errors ? "danger" : "success" },
      { label: "Bad cases", value: String(pendingBadcases.value.length), sub: "pending review", tone: pendingBadcases.value.length ? "warning" : "neutral" },
    ];
  });

  const topIssues = computed(() => {
    const reasonCounts: Record<string, number> = {};
    for (const record of queries.value) {
      if (record.refused) {
        reasonCounts.refused = (reasonCounts.refused ?? 0) + 1;
      }
      if (record.table_fact_hits + record.vector_hits + record.rerank_hits === 0) {
        reasonCounts.no_retrieval_hits = (reasonCounts.no_retrieval_hits ?? 0) + 1;
      }
      for (const reason of record.reason_codes) {
        reasonCounts[reason] = (reasonCounts[reason] ?? 0) + 1;
      }
    }
    for (const record of audit.value) {
      if (record.outcome !== "ok") {
        const key = `audit_${record.outcome}_${record.reason}`;
        reasonCounts[key] = (reasonCounts[key] ?? 0) + 1;
      }
    }
    return Object.entries(reasonCounts)
      .sort((left, right) => right[1] - left[1])
      .slice(0, 6)
      .map(([label, value]) => ({ label, value }));
  });

  const activeStub = computed(() => TRACK_B_STUBS.find((item) => item.id === section.value) ?? null);

  async function refresh(): Promise<void> {
    if (!auth.hasUsableApiKey) {
      error.value = "Paste a valid X-API-Key in the left sidebar.";
      return;
    }
    loading.value = true;
    error.value = null;
    try {
      const [nextQueries, nextAudit, nextBadcases] = await Promise.all([
        observabilityApi.queries(auth.apiKey),
        observabilityApi.audit(auth.apiKey),
        observabilityApi.badcases(auth.apiKey),
      ]);
      queries.value = nextQueries;
      audit.value = nextAudit;
      badcases.value = nextBadcases;
    } catch (caught) {
      error.value = caught instanceof Error ? caught.message : String(caught);
    } finally {
      loading.value = false;
    }
  }

  async function promote(caseId: string): Promise<void> {
    if (!auth.hasUsableApiKey) {
      error.value = "Promote requires X-API-Key.";
      return;
    }
    promoting.value = caseId;
    error.value = null;
    try {
      const promoted = await observabilityApi.promoteBadcase(auth.apiKey, caseId);
      badcases.value = badcases.value.map((item) => (item.case_id === caseId ? promoted : item));
    } catch (caught) {
      error.value = caught instanceof Error ? caught.message : String(caught);
    } finally {
      promoting.value = null;
    }
  }

  return {
    section,
    queries,
    audit,
    badcases,
    pendingBadcases,
    promotedBadcases,
    routeDonut,
    latencyDonut,
    overviewMetrics,
    topIssues,
    activeStub,
    loading,
    promoting,
    error,
    refresh,
    promote,
  };
});

function countBy<T>(items: T[], selector: (item: T) => string): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const item of items) {
    const key = selector(item);
    counts[key] = (counts[key] ?? 0) + 1;
  }
  return counts;
}

function percentile(values: number[], target: number): number | null {
  const sorted = values.filter(Number.isFinite).sort((left, right) => left - right);
  if (!sorted.length) {
    return null;
  }
  const index = Math.min(sorted.length - 1, Math.ceil(sorted.length * target) - 1);
  return sorted[index];
}

function formatMs(value: number | null): string {
  return value === null ? "-" : `${Math.round(value)}ms`;
}

function percent(value: number, total: number): string {
  return total ? `${((value / total) * 100).toFixed(1)}%` : "0%";
}
