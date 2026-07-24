<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  getExecutionEvidenceComparisonDetail,
  getExecutionEvidenceComparisonCoverage,
  getExecutionEvidenceComparisonGraph,
  getExecutionEvidenceComparisons,
  getExecutionEvidenceComparisonSummary,
  isConsoleApiError,
} from "@/modules/console/api";
import ComparisonDiffMatrix from "@/modules/console/components/execution-evidence/ComparisonDiffMatrix.vue";
import ComparisonCoverageFunnel from "@/modules/console/components/execution-evidence/ComparisonCoverageFunnel.vue";
import ComparisonFilters from "@/modules/console/components/execution-evidence/ComparisonFilters.vue";
import ComparisonMetricRow from "@/modules/console/components/execution-evidence/ComparisonMetricRow.vue";
import ComparisonRequestList from "@/modules/console/components/execution-evidence/ComparisonRequestList.vue";
import ComparisonTrendChart from "@/modules/console/components/execution-evidence/ComparisonTrendChart.vue";
import EvidenceFlowPipeline from "@/modules/console/components/execution-evidence/EvidenceFlowPipeline.vue";
import ExecutionDagGraph from "@/modules/console/components/execution-evidence/ExecutionDagGraph.vue";
import RestrictedReplayDrawer from "@/modules/console/components/execution-evidence/RestrictedReplayDrawer.vue";
import RuntimeProvenancePanel from "@/modules/console/components/execution-evidence/RuntimeProvenancePanel.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import type {
  ComparisonVerdict,
  ExecutionEvidenceComparisonPage,
  ExecutionEvidenceComparisonRecord,
  ExecutionEvidenceComparisonSummary,
  OrchestrationGraphView,
} from "@shared/execution-evidence-comparison";
import type { ComparisonCoverageResponse } from "@/modules/console/api/types";

type WorkbenchState =
  | "loading"
  | "ready"
  | "empty"
  | "error"
  | "permission-denied"
  | "feature-disabled";
type DetailTab = "diff" | "dag" | "evidence" | "provenance";
const emptySummary: ExecutionEvidenceComparisonSummary = {
  schema_version: "execution-evidence-comparison-summary.v1",
  total: 0,
  comparable: 0,
  match: 0,
  expected_governance_delta: 0,
  mismatch: 0,
  incomplete: 0,
  comparison_error: 0,
  data_control_blocks: 0,
  match_rate: 0,
  p95_latency_delta_ms: 0,
  updated_at: null,
};
const emptyPage: ExecutionEvidenceComparisonPage = {
  schema_version: "execution-evidence-comparison-page.v1",
  items: [],
  page: 1,
  page_size: 20,
  total: 0,
  pages: 0,
};
const emptyCoverage: ComparisonCoverageResponse = {
  schema_version: "execution-evidence-coverage.v1",
  query_log_window: 0,
  comparison_records_total: 0,
  stages: [
    "received",
    "routed",
    "authorized",
    "executed",
    "retrieved",
    "compared",
  ].map((code) => ({ code: code as ComparisonCoverageResponse["stages"][number]["code"], count: 0 })),
  terminal_dispositions: { proceed: 0, clarify: 0, reject: 0 },
};

const state = ref<WorkbenchState>("loading");
const errorMessage = ref("");
const summary = ref(emptySummary);
const coverage = ref(emptyCoverage);
const resultPage = ref(emptyPage);
const verdict = ref<ComparisonVerdict | "">("");
const capabilityId = ref("");
const pageSize = ref(20);
const page = ref(1);
const selectedId = ref<string | null>(null);
const detail = ref<ExecutionEvidenceComparisonRecord | null>(null);
const detailBusy = ref(false);
const detailError = ref("");
const graph = ref<OrchestrationGraphView | null>(null);
const graphState = ref<"ready" | "loading" | "missing" | "error">("missing");
const activeTab = ref<DetailTab>("diff");
const drawerOpen = ref(false);
const isStale = computed(() =>
  summary.value.updated_at
    ? Date.now() - new Date(summary.value.updated_at).getTime() > 86_400_000
    : false,
);
const isPartial = computed(
  () =>
    detail.value?.v1.result_status === "partial" ||
    (detail.value?.graph_ref && graphState.value === "missing"),
);

onMounted(() => {
  void loadWorkbench();
});
function classify(error: unknown): WorkbenchState {
  if (isConsoleApiError(error)) {
    if (error.status === 401 || error.status === 403) return "permission-denied";
    if (error.status === 503) return "feature-disabled";
  }
  return "error";
}
async function loadWorkbench(): Promise<void> {
  state.value = "loading";
  errorMessage.value = "";
  try {
    const [nextSummary, nextCoverage, nextPage] = await Promise.all([
      getExecutionEvidenceComparisonSummary(),
      getExecutionEvidenceComparisonCoverage(),
      getExecutionEvidenceComparisons({
        page: page.value,
        pageSize: pageSize.value,
        verdict: verdict.value || undefined,
        capabilityId: capabilityId.value || undefined,
      }),
    ]);
    summary.value = nextSummary;
    coverage.value = nextCoverage;
    resultPage.value = nextPage;
    state.value = nextPage.total ? "ready" : "empty";
    const nextId = nextPage.items.some((x) => x.comparison_id === selectedId.value)
      ? selectedId.value
      : (nextPage.items[0]?.comparison_id ?? null);
    selectedId.value = nextId;
    if (nextId) await loadDetail(nextId);
    else {
      detail.value = null;
      graph.value = null;
    }
  } catch (error) {
    state.value = classify(error);
    errorMessage.value = error instanceof Error ? error.message : "能力对比接口不可用";
  }
}
async function loadDetail(id: string): Promise<void> {
  selectedId.value = id;
  detailBusy.value = true;
  detailError.value = "";
  graph.value = null;
  graphState.value = "loading";
  try {
    detail.value = await getExecutionEvidenceComparisonDetail(id);
    try {
      graph.value = await getExecutionEvidenceComparisonGraph(id);
      graphState.value = "ready";
    } catch (error) {
      graphState.value = isConsoleApiError(error) && error.status === 404 ? "missing" : "error";
    }
  } catch (error) {
    detail.value = null;
    graphState.value = "missing";
    detailError.value = error instanceof Error ? error.message : "详情加载失败";
  } finally {
    detailBusy.value = false;
  }
}
function applyFilters(): void {
  page.value = 1;
  void loadWorkbench();
}
function changePage(next: number): void {
  page.value = next;
  void loadWorkbench();
}
function selectRecord(record: ExecutionEvidenceComparisonRecord): void {
  activeTab.value = "diff";
  void loadDetail(record.comparison_id);
}
function formatTime(value: string | null): string {
  if (!value) return "尚无运行记录";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString("zh-CN", { hour12: false });
}
</script>

<template>
  <div class="comparison-page">
    <section class="runtime-strip" aria-live="polite">
      <div>
        <strong>Execution / Evidence Comparison v1</strong><span>真实 Store · 管理员只读 · 普通视图不含原始数据</span>
      </div>
      <div>
        <StatusBadge v-if="isStale" tone="warning">数据可能陈旧</StatusBadge><StatusBadge v-else tone="success">后端实时状态</StatusBadge><span>更新：{{ formatTime(summary.updated_at) }}</span><button type="button" class="ghost" :disabled="state === 'loading'" @click="loadWorkbench">
          刷新
        </button>
      </div>
    </section>
    <section v-if="state === 'loading'" class="comparison-state" role="status">
      正在读取真实能力对比数据…
    </section>
    <section v-else-if="state === 'permission-denied'" class="comparison-state">
      <strong>无权访问能力对比</strong>
      <p>该工作台要求管理员身份，后端已拒绝本次读取。</p>
    </section>
    <section v-else-if="state === 'feature-disabled'" class="comparison-state">
      <strong>能力对比功能未启用</strong>
      <p>请检查 FF_V2_EXECUTION_EVIDENCE_COMPARISON，并重启 API；页面不会回退演示数据。</p>
    </section>
    <section v-else-if="state === 'error'" class="comparison-state error">
      <strong>能力对比接口不可用</strong>
      <p>{{ errorMessage }}</p>
      <button type="button" class="ghost" @click="loadWorkbench">重试</button>
    </section>
    <template v-else>
      <ComparisonMetricRow :summary="summary" />
      <ComparisonCoverageFunnel :coverage="coverage" />
      <ComparisonFilters
        v-model:verdict="verdict"
        v-model:capability-id="capabilityId"
        v-model:page-size="pageSize"
        @apply="applyFilters"
      />
      <section v-if="state === 'empty'" class="comparison-state">
        <strong>尚无真实对比运行</strong>
        <p>EE-13 接入被动 Shadow 后才会产生记录；当前空态不是前端故障。</p>
      </section>
      <div v-else class="comparison-workbench">
        <ComparisonRequestList
          :items="resultPage.items"
          :selected-id="selectedId"
          :page="resultPage.page"
          :pages="resultPage.pages"
          :total="resultPage.total"
          :busy="detailBusy"
          @select="selectRecord"
          @page="changePage"
        />
        <section class="detail-panel" :aria-busy="detailBusy">
          <header class="detail-header">
            <div>
              <h3>单请求详情</h3>
              <p v-if="detail" class="mono" :title="detail.comparison_id">
                {{ detail.comparison_id }}
              </p>
            </div>
            <div>
              <StatusBadge v-if="isPartial" tone="warning">部分数据</StatusBadge><button type="button" class="ghost" :disabled="!detail" @click="drawerOpen = true">
                受限审计
              </button>
            </div>
          </header>
          <p v-if="detailBusy" class="detail-state" role="status">正在加载详情与真实 DAG…</p>
          <p v-else-if="detailError" class="detail-state error">{{ detailError }}</p>
          <template v-else-if="detail">
            <nav class="detail-tabs" aria-label="对比详情">
              <button
                v-for="tab in [
                  ['diff', '差异摘要'],
                  ['dag', '执行 DAG'],
                  ['evidence', 'Evidence 流转'],
                  ['provenance', '版本与数据控制'],
                ] as const"
                :key="tab[0]"
                type="button"
                :class="{ active: activeTab === tab[0] }"
                @click="activeTab = tab[0]"
              >
                {{ tab[1] }}
              </button>
            </nav>
            <div class="detail-content">
              <ComparisonDiffMatrix
                v-if="activeTab === 'diff'"
                :record="detail"
              /><ExecutionDagGraph
                v-else-if="activeTab === 'dag'"
                :graph="graph"
                :state="graphState"
              /><EvidenceFlowPipeline
                v-else-if="activeTab === 'evidence'"
                :record="detail"
              /><RuntimeProvenancePanel v-else :record="detail" />
            </div>
            <aside class="page-distribution">
              <h4>当前页结论分布</h4>
              <ComparisonTrendChart :items="resultPage.items" />
            </aside>
          </template>
        </section>
      </div>
    </template>
    <RestrictedReplayDrawer
      v-if="detail"
      :open="drawerOpen"
      :comparison-id="detail.comparison_id"
      :available="Boolean(detail.restricted_replay_ref)"
      @close="drawerOpen = false"
    />
  </div>
</template>

<style scoped>
.comparison-page {
  --comparison-workbench-height: 760px;
  min-width: 0;
}
.runtime-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 15px;
  margin-bottom: var(--console-section-gap);
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}
.runtime-strip > div {
  display: flex;
  align-items: center;
  gap: 10px;
}
.runtime-strip span {
  color: var(--console-text-secondary);
  font-size: 12px;
}
.comparison-state {
  display: grid;
  place-items: center;
  min-height: 320px;
  padding: 30px;
  text-align: center;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}
.comparison-state p {
  margin: 6px 0;
  color: var(--console-text-secondary);
}
.error {
  color: var(--console-danger);
}
.comparison-workbench {
  display: grid;
  grid-template-columns: minmax(300px, 340px) minmax(0, 1fr);
  gap: var(--console-section-gap);
  align-items: stretch;
  min-height: 0;
}
.detail-panel {
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  height: var(--comparison-workbench-height);
  min-height: 0;
  padding: 16px 18px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
.detail-header {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}
.detail-header > div {
  display: flex;
  align-items: center;
  gap: 8px;
}
h3,
h4,
p {
  margin: 0;
}
.detail-header p {
  margin-top: 4px;
  color: var(--console-text-muted);
  font-size: 11px;
}
.mono {
  max-width: 500px;
  overflow: hidden;
  font-family: var(--font-mono);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.detail-tabs {
  display: flex;
  gap: 4px;
  padding: 14px 0 8px;
  border-bottom: 1px solid var(--console-border);
}
.detail-tabs button {
  padding: 7px 10px;
  color: var(--console-text-secondary);
  background: transparent;
  border: 0;
  border-bottom: 2px solid transparent;
}
.detail-tabs button.active {
  color: var(--console-primary);
  border-bottom-color: var(--console-primary);
  font-weight: 700;
}
.detail-content {
  flex: 1;
  min-height: 0;
  padding: 14px 0;
  overflow: auto;
}
.detail-state {
  display: grid;
  flex: 1;
  place-items: center;
  color: var(--console-text-muted);
}
.page-distribution {
  flex: 0 0 auto;
  padding-top: 12px;
  border-top: 1px solid var(--console-border);
}
.page-distribution h4 {
  margin-bottom: 8px;
  font-size: 13px;
}
.ghost {
  min-height: 34px;
  padding: 0 11px;
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
}
@media (min-width: 1920px) {
  .comparison-workbench {
    grid-template-columns: 360px minmax(0, 1fr);
  }
}
@media (max-width: 1280px) {
  .runtime-strip,
  .runtime-strip > div {
    align-items: flex-start;
    flex-direction: column;
  }
  .comparison-workbench {
    grid-template-columns: 1fr;
  }
  .detail-panel {
    height: auto;
    min-height: 620px;
  }
}
</style>
