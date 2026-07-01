<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import type { EChartsCoreOption } from "echarts/core";

import {
  getModelExperiments,
  isConsoleApiError,
  runModelExperiment,
} from "@/modules/console/api";
import type {
  ExperimentCandidate,
  ExperimentRun,
  FailureSample,
  ModelExperimentsPayload,
  PageState,
  RunStatus,
} from "@/modules/console/api/types";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import EvidenceDrawer from "@/modules/console/components/EvidenceDrawer.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

interface MetricRow {
  key: keyof Pick<
    ExperimentCandidate,
    "routeAcc" | "recall5" | "recall10" | "mrr" | "ndcg" | "citation" | "unsupported" | "p95"
  >;
  label: string;
  unit: string;
  higherBetter: boolean;
  baseline: number;
}

const payload = ref<ModelExperimentsPayload | null>(null);
const pageState = ref<PageState>("loading");
const errorMessage = ref("");
const isRunning = ref(false);
const selectedExperimentId = ref("");
const selectedCandidateIds = ref<string[]>([]);
const selectedSample = ref<FailureSample | null>(null);

const form = ref({
  datasetId: "",
  indexId: "",
  baselineId: "",
  routerMode: "two-stage",
  topK: 12,
  reranker: "bge-reranker",
  generatorModel: "glm-main",
});

const metricRows: MetricRow[] = [
  { key: "routeAcc", label: "Route Acc", unit: "%", higherBetter: true, baseline: 0.948 },
  { key: "recall5", label: "Recall@5", unit: "%", higherBetter: true, baseline: 0.812 },
  { key: "recall10", label: "Recall@10", unit: "%", higherBetter: true, baseline: 0.884 },
  { key: "mrr", label: "MRR", unit: "", higherBetter: true, baseline: 0.692 },
  { key: "ndcg", label: "nDCG", unit: "", higherBetter: true, baseline: 0.731 },
  { key: "citation", label: "Citation", unit: "%", higherBetter: true, baseline: 0.918 },
  { key: "unsupported", label: "Unsupported", unit: "%", higherBetter: false, baseline: 0.034 },
  { key: "p95", label: "P95", unit: "ms", higherBetter: false, baseline: 1180 },
];

const readyIndexes = computed(
  () => payload.value?.options.indexes.filter((item) => item.status === "ready" || item.status === "active") ?? [],
);

const experiments = computed(() => payload.value?.experiments ?? []);

const selectedExperiment = computed<ExperimentRun | null>(
  () => experiments.value.find((item) => item.id === selectedExperimentId.value) ?? experiments.value[0] ?? null,
);

const selectedCandidates = computed(() => {
  const experiment = selectedExperiment.value;
  if (!experiment) {
    return [];
  }

  return experiment.candidates.filter((candidate) => selectedCandidateIds.value.includes(candidate.id));
});

const selectedBaseline = computed(
  () => payload.value?.options.baselines.find((item) => item.id === form.value.baselineId) ?? null,
);

const selectedIndex = computed(
  () => readyIndexes.value.find((item) => item.id === form.value.indexId) ?? null,
);

const trendOption = computed<EChartsCoreOption>(() => {
  const points = payload.value?.trend ?? [];
  return {
    xAxis: { type: "category", data: points.map((item) => item.date) },
    yAxis: [
      {
        type: "value",
        min: 0.7,
        max: 1,
        axisLabel: { formatter: "{value}" },
      },
      {
        type: "value",
        name: "ms",
        axisLabel: { formatter: "{value}" },
      },
    ],
    series: [
      {
        name: "Route Acc",
        type: "line",
        smooth: true,
        data: points.map((item) => item.routeAcc),
      },
      {
        name: "Recall@5",
        type: "line",
        smooth: true,
        data: points.map((item) => item.recall5),
      },
      {
        name: "P95",
        type: "line",
        yAxisIndex: 1,
        smooth: true,
        data: points.map((item) => item.p95),
      },
      {
        name: "Unsupported",
        type: "line",
        smooth: true,
        data: points.map((item) => item.unsupported),
      },
    ],
  };
});

onMounted(() => {
  void loadPage();
});

async function loadPage(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";

  try {
    const data = await getModelExperiments();
    payload.value = data;
    if (data.experiments.length === 0) {
      pageState.value = "empty";
      return;
    }

    const firstExperiment = data.experiments[0];
    selectedExperimentId.value = firstExperiment.id;
    selectedCandidateIds.value = firstExperiment.candidates.slice(0, 2).map((item) => item.id);
    form.value.datasetId = data.options.datasets[0]?.id ?? "";
    form.value.indexId = data.options.indexes.find((item) => item.status === "active")?.id ?? readyIndexes.value[0]?.id ?? "";
    form.value.baselineId = data.options.baselines[0]?.id ?? "";
    pageState.value = "ready";
  } catch (error) {
    if (isConsoleApiError(error) && error.kind === "permission-denied") {
      pageState.value = "permission-denied";
    } else {
      pageState.value = "error";
    }
    errorMessage.value = error instanceof Error ? error.message : "加载模型实验失败。";
  }
}

async function runExperiment(): Promise<void> {
  if (isRunning.value) {
    return;
  }

  isRunning.value = true;
  try {
    payload.value = await runModelExperiment(form.value);
    pageState.value = payload.value.experiments.length > 0 ? "ready" : "empty";
  } catch (error) {
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = error instanceof Error ? error.message : "运行实验失败。";
  } finally {
    isRunning.value = false;
  }
}

function selectExperiment(experiment: ExperimentRun): void {
  selectedExperimentId.value = experiment.id;
  selectedCandidateIds.value = experiment.candidates.slice(0, 2).map((item) => item.id);
}

function toggleCandidate(candidate: ExperimentCandidate): void {
  if (selectedCandidateIds.value.includes(candidate.id)) {
    selectedCandidateIds.value = selectedCandidateIds.value.filter((id) => id !== candidate.id);
    return;
  }

  selectedCandidateIds.value = [...selectedCandidateIds.value, candidate.id].slice(-2);
}

function openEvidence(sample: FailureSample): void {
  selectedSample.value = sample;
}

function closeEvidence(): void {
  selectedSample.value = null;
}

function formatMetric(value: number, row: MetricRow): string {
  if (row.unit === "%") {
    return `${(value * 100).toFixed(1)}%`;
  }
  if (row.unit === "ms") {
    return `${Math.round(value)} ms`;
  }
  return value.toFixed(3);
}

function candidateClass(row: MetricRow, candidate: ExperimentCandidate): string {
  const current = candidate[row.key];
  const passed = row.higherBetter ? current >= row.baseline : current <= row.baseline;
  return passed ? "good" : "bad";
}

function statusTone(status: RunStatus): "success" | "warning" | "danger" | "neutral" {
  if (status === "completed") {
    return "success";
  }
  if (status === "running") {
    return "warning";
  }
  if (status === "failed") {
    return "danger";
  }
  return "neutral";
}
</script>

<template>
  <div>
    <ConsolePageHeader crumb="分析与优化" title="模型参数实验">
      <template #actions>
        <StatusBadge tone="info">实验不修改线上 Release</StatusBadge>
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel">加载模型实验数据...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      当前 API key 无权访问模型实验，请在控制台配置有效密钥。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>模型实验接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <button type="button" class="ghost" @click="loadPage">重试</button>
    </section>
    <section v-else-if="pageState === 'empty'" class="state-panel">
      暂无实验记录。选择数据集、索引和 baseline 后运行一次实验。
    </section>

    <template v-else>
      <div class="top-grid">
        <section class="panel config-panel">
          <div class="panel-title">
            <h3>实验配置</h3>
            <span>5 组参数，默认仅展示关键字段</span>
          </div>

          <details open class="config-group">
            <summary>数据与基线</summary>
            <label>
              数据集
              <select v-model="form.datasetId">
                <option v-for="dataset in payload?.options.datasets" :key="dataset.id" :value="dataset.id">
                  {{ dataset.name }} · {{ dataset.size }} cases
                </option>
              </select>
            </label>
            <label>
              Index
              <select v-model="form.indexId">
                <option v-for="index in readyIndexes" :key="index.id" :value="index.id">
                  {{ index.name }} ({{ index.status }})
                </option>
              </select>
            </label>
            <p v-if="selectedIndex" class="field-note">{{ selectedIndex.summary }}</p>
            <label>
              Baseline
              <select v-model="form.baselineId">
                <option v-for="baseline in payload?.options.baselines" :key="baseline.id" :value="baseline.id">
                  {{ baseline.name }}
                </option>
              </select>
            </label>
            <p v-if="selectedBaseline" class="field-note">{{ selectedBaseline.summary }}</p>
          </details>

          <details open class="config-group">
            <summary>Router</summary>
            <label>
              路由模式
              <select v-model="form.routerMode">
                <option value="two-stage">two-stage governed router</option>
                <option value="doc-first">doc-first shadow</option>
              </select>
            </label>
            <details class="advanced">
              <summary>高级参数</summary>
              <label>
                Clarify threshold
                <input type="number" min="0" max="1" step="0.01" value="0.62">
              </label>
            </details>
          </details>

          <details open class="config-group">
            <summary>Retrieval</summary>
            <label>
              TopK
              <input v-model.number="form.topK" type="number" min="1" max="40">
            </label>
            <details class="advanced">
              <summary>高级参数</summary>
              <label>
                Hybrid weight
                <input type="number" min="0" max="1" step="0.05" value="0.55">
              </label>
            </details>
          </details>

          <details class="config-group">
            <summary>Reranker</summary>
            <label>
              Reranker
              <select v-model="form.reranker">
                <option value="bge-reranker">bge-reranker</option>
                <option value="none">disabled</option>
              </select>
            </label>
          </details>

          <details class="config-group">
            <summary>Generation</summary>
            <label>
              Model
              <select v-model="form.generatorModel">
                <option value="glm-main">GLM main</option>
                <option value="ollama-fallback">Ollama fallback</option>
                <option value="extractive">Extractive baseline</option>
              </select>
            </label>
          </details>

          <button type="button" class="primary full" :disabled="isRunning" @click="runExperiment">
            {{ isRunning ? "运行中..." : "运行实验" }}
          </button>
        </section>

        <section class="panel list-panel">
          <div class="panel-title">
            <h3>实验列表</h3>
            <span>{{ experiments.length }} runs</span>
          </div>
          <button
            v-for="experiment in experiments"
            :key="experiment.id"
            type="button"
            class="experiment-row"
            :class="{ active: selectedExperiment?.id === experiment.id }"
            @click="selectExperiment(experiment)"
          >
            <div class="row-head">
              <strong>{{ experiment.name }}</strong>
              <StatusBadge :tone="statusTone(experiment.status)">{{ experiment.status }}</StatusBadge>
            </div>
            <p>{{ experiment.summary }}</p>
            <div class="row-meta">
              <span>{{ experiment.dataset }}</span>
              <span>{{ experiment.createdAt }}</span>
            </div>
          </button>
        </section>

        <section class="panel detail-panel">
          <div class="panel-title">
            <h3>实验详情</h3>
            <span>最多对比 2 个 candidate</span>
          </div>
          <template v-if="selectedExperiment">
            <div class="detail-summary">
              <strong>{{ selectedExperiment.name }}</strong>
              <p>{{ selectedExperiment.summary }}</p>
              <dl>
                <div>
                  <dt>Dataset</dt>
                  <dd>{{ selectedExperiment.dataset }}</dd>
                </div>
                <div>
                  <dt>Index</dt>
                  <dd>{{ selectedExperiment.indexId }}</dd>
                </div>
                <div>
                  <dt>Baseline</dt>
                  <dd>{{ selectedExperiment.baselineId }}</dd>
                </div>
              </dl>
            </div>
            <div class="candidate-list">
              <button
                v-for="candidate in selectedExperiment.candidates"
                :key="candidate.id"
                type="button"
                :class="{ selected: selectedCandidateIds.includes(candidate.id) }"
                @click="toggleCandidate(candidate)"
              >
                <span>{{ candidate.name }}</span>
                <small>{{ candidate.summary }}</small>
              </button>
            </div>
          </template>
        </section>
      </div>

      <div class="bottom-grid">
        <section class="panel metric-table-panel">
          <div class="panel-title">
            <h3>指标对比</h3>
            <span>准确率类越高越好，Unsupported / P95 越低越好</span>
          </div>
          <div class="metric-table">
            <div class="metric-head">
              <span>Metric</span>
              <span>Baseline</span>
              <span v-for="candidate in selectedCandidates" :key="candidate.id">{{ candidate.name }}</span>
            </div>
            <div v-for="row in metricRows" :key="row.key" class="metric-line">
              <span>{{ row.label }}</span>
              <span>{{ formatMetric(row.baseline, row) }}</span>
              <span
                v-for="candidate in selectedCandidates"
                :key="candidate.id"
                :class="candidateClass(row, candidate)"
              >
                {{ formatMetric(candidate[row.key], row) }}
              </span>
            </div>
          </div>
        </section>

        <ChartPanel
          title="关键指标趋势"
          subtitle="最近 7 次实验"
          unit="score / ms"
          time-range="06-25 至 07-01"
          :height="232"
          :option="trendOption"
        />

        <section class="panel failures-panel">
          <div class="panel-title">
            <h3>失败样本 Top 5</h3>
            <span>点击查看证据</span>
          </div>
          <ol v-if="selectedExperiment?.failures.length" class="failure-list">
            <li v-for="sample in selectedExperiment.failures.slice(0, 5)" :key="sample.id">
              <div>
                <strong>{{ sample.query }}</strong>
                <span>{{ sample.reason }}</span>
              </div>
              <button type="button" class="ghost compact" @click="openEvidence(sample)">证据</button>
            </li>
          </ol>
          <div v-else class="empty-inline">当前实验暂无失败样本。</div>
        </section>
      </div>
    </template>

    <EvidenceDrawer :open="selectedSample !== null" :sample="selectedSample" @close="closeEvidence" />
  </div>
</template>

<style scoped>
.state-panel {
  display: grid;
  gap: 10px;
  place-items: center;
  min-height: 360px;
  padding: 28px;
  color: var(--console-text-secondary);
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.state-panel.error {
  color: var(--console-danger);
}

.top-grid {
  display: grid;
  grid-template-columns: 300px minmax(360px, 1fr) 360px;
  gap: 12px;
  height: 392px;
  margin-bottom: var(--console-section-gap);
}

.bottom-grid {
  display: grid;
  grid-template-columns: minmax(430px, 1.1fr) minmax(360px, 0.9fr) minmax(320px, 0.85fr);
  gap: 12px;
}

.panel {
  min-width: 0;
  padding: 15px 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.panel-title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}

.panel-title h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}

.panel-title span {
  color: var(--console-text-muted);
  font-size: 12px;
}

.config-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow: auto;
}

.config-group {
  padding: 10px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
}

.config-group summary {
  cursor: pointer;
  color: var(--console-text-primary);
  font-size: 13px;
  font-weight: 600;
}

.config-group label {
  display: grid;
  gap: 5px;
  margin-top: 9px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

select,
input {
  width: 100%;
  height: 32px;
  padding: 0 9px;
  color: var(--console-text-primary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 7px;
}

.field-note {
  margin: 6px 0 0;
  color: var(--console-text-muted);
  font-size: 12px;
  line-height: 1.45;
}

.advanced {
  margin-top: 8px;
}

.advanced summary {
  color: var(--console-text-muted);
  font-size: 12px;
}

.primary,
.ghost {
  height: 34px;
  padding: 0 14px;
  border-radius: 8px;
  font-size: 13px;
}

.primary {
  color: #fff;
  background: var(--console-primary);
  border: 0;
}

.primary:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

.primary.full {
  width: 100%;
  margin-top: auto;
}

.ghost {
  color: var(--console-text-secondary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
}

.ghost.compact {
  flex: none;
  height: 28px;
  padding: 0 10px;
  font-size: 12px;
}

.list-panel,
.detail-panel {
  overflow: auto;
}

.experiment-row {
  display: block;
  width: 100%;
  padding: 12px;
  margin-bottom: 10px;
  text-align: left;
  background: #fff;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.experiment-row.active {
  border-color: var(--console-primary);
  box-shadow: inset 3px 0 0 var(--console-primary);
}

.row-head,
.row-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.row-head strong {
  color: var(--console-text-primary);
  font-size: 13px;
}

.experiment-row p,
.detail-summary p {
  margin: 7px 0;
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.45;
}

.row-meta {
  color: var(--console-text-muted);
  font-size: 11px;
}

.detail-summary {
  padding: 12px;
  background: #f8fbff;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.detail-summary strong {
  font-size: 14px;
}

.detail-summary dl {
  display: grid;
  gap: 6px;
  margin: 8px 0 0;
}

.detail-summary div {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  gap: 8px;
}

.detail-summary dt {
  color: var(--console-text-muted);
  font-size: 12px;
}

.detail-summary dd {
  min-width: 0;
  margin: 0;
  overflow: hidden;
  color: var(--console-text-secondary);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.candidate-list {
  display: grid;
  gap: 10px;
  margin-top: 12px;
}

.candidate-list button {
  display: grid;
  gap: 4px;
  padding: 11px;
  text-align: left;
  background: #fff;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.candidate-list button.selected {
  background: var(--console-primary-soft);
  border-color: var(--console-primary);
}

.candidate-list span {
  font-size: 13px;
  font-weight: 600;
}

.candidate-list small {
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.4;
}

.metric-table {
  overflow: auto;
  border: 1px solid var(--console-border);
  border-radius: 8px;
}

.metric-head,
.metric-line {
  display: grid;
  grid-template-columns: 104px 82px repeat(2, minmax(104px, 1fr));
  min-width: 0;
}

.metric-head {
  color: var(--console-text-secondary);
  font-size: 12px;
  background: #f6f8fc;
}

.metric-head span,
.metric-line span {
  min-width: 0;
  overflow: hidden;
  padding: 9px 10px;
  border-bottom: 1px solid var(--console-border);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.metric-line:last-child span {
  border-bottom: 0;
}

.metric-line {
  font-size: 12px;
}

.metric-line span:first-child {
  color: var(--console-text-secondary);
}

.metric-line .good {
  color: var(--console-success);
  font-weight: 600;
}

.metric-line .bad {
  color: var(--console-danger);
  font-weight: 600;
}

.failures-panel {
  min-height: 306px;
}

.failure-list {
  display: grid;
  gap: 9px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.failure-list li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
  align-items: center;
  padding: 10px;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.failure-list strong {
  display: block;
  overflow: hidden;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.failure-list span {
  color: var(--console-danger);
  font-size: 11px;
}

.empty-inline {
  display: grid;
  place-items: center;
  min-height: 220px;
  color: var(--console-text-muted);
  font-size: 12px;
  border: 1px dashed var(--console-border-strong);
  border-radius: 8px;
}

@media (max-width: 1280px) {
  .top-grid,
  .bottom-grid {
    grid-template-columns: 1fr;
  }
}
</style>
