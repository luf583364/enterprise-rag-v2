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

const bestCandidate = computed(() => {
  const candidates = selectedExperiment.value?.candidates ?? [];
  return [...candidates].sort((a, b) => scoreCandidate(b) - scoreCandidate(a))[0] ?? null;
});

const decisionSummary = computed(() => {
  const candidate = bestCandidate.value;
  if (!candidate) {
    return "选择实验后查看推荐结果。";
  }
  const recallLift = candidate.recall5 - metricRows[1].baseline;
  const p95Cost = candidate.p95 - metricRows[7].baseline;
  const recallText = `${recallLift >= 0 ? "+" : ""}${(recallLift * 100).toFixed(1)}pp Recall@5`;
  const latencyText = `${p95Cost >= 0 ? "+" : ""}${Math.round(p95Cost)} ms P95`;
  return `${candidate.name} 当前综合得分最高，${recallText}，${latencyText}。`;
});

const riskSignals = computed(() => {
  const experiment = selectedExperiment.value;
  if (!experiment) {
    return [];
  }
  const candidate = bestCandidate.value;
  const signals = [
    `${experiment.failures.length} 个失败样本需要复核`,
    candidate ? `Unsupported ${(candidate.unsupported * 100).toFixed(1)}%` : "缺少候选指标",
    candidate ? `P95 ${Math.round(candidate.p95)} ms` : "缺少延迟指标",
  ];
  return signals;
});

const trendOption = computed<EChartsCoreOption>(() => {
  const points = payload.value?.trend ?? [];
  return {
    grid: { top: 44, right: 48, bottom: 34, left: 42, containLabel: true },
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

function metricDelta(row: MetricRow, candidate: ExperimentCandidate): string {
  const rawDelta = candidate[row.key] - row.baseline;
  if (row.unit === "%") {
    return `${rawDelta >= 0 ? "+" : ""}${(rawDelta * 100).toFixed(1)}pp`;
  }
  if (row.unit === "ms") {
    return `${rawDelta >= 0 ? "+" : ""}${Math.round(rawDelta)} ms`;
  }
  return `${rawDelta >= 0 ? "+" : ""}${rawDelta.toFixed(3)}`;
}

function candidateClass(row: MetricRow, candidate: ExperimentCandidate): string {
  const current = candidate[row.key];
  const passed = row.higherBetter ? current >= row.baseline : current <= row.baseline;
  return passed ? "good" : "bad";
}

function scoreCandidate(candidate: ExperimentCandidate): number {
  return (
    candidate.routeAcc +
    candidate.recall5 * 3 +
    candidate.recall10 +
    candidate.citation * 2 -
    candidate.unsupported * 3 -
    candidate.p95 / 5000
  );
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
    <ConsolePageHeader
      crumb="分析与优化"
      title="模型参数实验"
      subtitle="将实验从配置表单转为决策工作台：先看推荐候选、指标提升与风险，再回到参数配置。"
    >
      <template #actions>
        <StatusBadge tone="info">实验不修改线上 Release</StatusBadge>
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel">加载模型实验数据...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      当前账号无权访问模型实验，请联系管理员调整角色。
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
      <section class="decision-card panel">
        <div>
          <StatusBadge v-if="selectedExperiment" :tone="statusTone(selectedExperiment.status)">
            {{ selectedExperiment.status }}
          </StatusBadge>
          <h2>{{ selectedExperiment?.name }}</h2>
          <p>{{ selectedExperiment?.summary }}</p>
          <strong>{{ decisionSummary }}</strong>
        </div>
        <div class="decision-side">
          <span>推荐候选</span>
          <b>{{ bestCandidate?.name ?? "-" }}</b>
          <small>{{ bestCandidate?.summary ?? "暂无候选指标" }}</small>
        </div>
      </section>

      <div class="experiment-workbench">
        <section class="panel runs-panel">
          <div class="panel-title">
            <div>
              <h3>实验批次</h3>
              <p>{{ experiments.length }} runs</p>
            </div>
          </div>
          <div class="experiment-list">
            <button
              v-for="experiment in experiments"
              :key="experiment.id"
              type="button"
              class="experiment-row"
              :class="{ active: selectedExperiment?.id === experiment.id }"
              @click="selectExperiment(experiment)"
            >
              <div>
                <strong>{{ experiment.name }}</strong>
                <span>{{ experiment.dataset }} · {{ experiment.createdAt }}</span>
              </div>
              <StatusBadge :tone="statusTone(experiment.status)">{{ experiment.status }}</StatusBadge>
            </button>
          </div>
        </section>

        <section class="panel compare-panel">
          <div class="panel-title">
            <div>
              <h3>Baseline / Candidate 对比</h3>
              <p>最多选择 2 个 Candidate；绿色表示优于当前 baseline。</p>
            </div>
          </div>

          <div v-if="selectedExperiment" class="candidate-picker">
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
                <small>{{ metricDelta(row, candidate) }}</small>
              </span>
            </div>
          </div>
        </section>

        <aside class="panel config-panel">
          <div class="panel-title">
            <div>
              <h3>实验设置</h3>
              <p>仅调用现有 runModelExperiment</p>
            </div>
          </div>

          <label>
            数据集
            <AppSelect
              v-model="form.datasetId"
              :options="(payload?.options.datasets ?? []).map((dataset) => ({
                value: dataset.id,
                label: `${dataset.name} · ${dataset.size} cases`,
              }))"
              aria-label="数据集"
            />
          </label>
          <label>
            Index
            <AppSelect
              v-model="form.indexId"
              :options="readyIndexes.map((index) => ({
                value: index.id,
                label: `${index.name} (${index.status})`,
              }))"
              aria-label="Index"
            />
          </label>
          <p v-if="selectedIndex" class="field-note">{{ selectedIndex.summary }}</p>
          <label>
            Baseline
            <AppSelect
              v-model="form.baselineId"
              :options="(payload?.options.baselines ?? []).map((baseline) => ({
                value: baseline.id,
                label: baseline.name,
              }))"
              aria-label="Baseline"
            />
          </label>
          <p v-if="selectedBaseline" class="field-note">{{ selectedBaseline.summary }}</p>
          <div class="mini-grid">
            <label>
              Router
              <AppSelect
                v-model="form.routerMode"
                :options="[
                  { value: 'two-stage', label: 'two-stage' },
                  { value: 'doc-first', label: 'doc-first' },
                ]"
                aria-label="Router"
              />
            </label>
            <label>
              TopK
              <input v-model.number="form.topK" type="number" min="1" max="40">
            </label>
          </div>
          <label>
            Reranker
            <AppSelect
              v-model="form.reranker"
              :options="[
                { value: 'bge-reranker', label: 'bge-reranker' },
                { value: 'none', label: 'disabled' },
              ]"
              aria-label="Reranker"
            />
          </label>
          <label>
            Model
            <AppSelect
              v-model="form.generatorModel"
              :options="[
                { value: 'glm-main', label: 'GLM main' },
                { value: 'ollama-fallback', label: 'Ollama fallback' },
                { value: 'extractive', label: 'Extractive baseline' },
              ]"
              aria-label="Model"
            />
          </label>
          <button type="button" class="primary full" :disabled="isRunning" @click="runExperiment">
            {{ isRunning ? "运行中..." : "运行实验" }}
          </button>
        </aside>
      </div>

      <div class="analysis-grid">
        <section class="panel risk-panel">
          <div class="panel-title">
            <div>
              <h3>风险与人工复核</h3>
              <p>不自动改线上，只给决策依据。</p>
            </div>
          </div>
          <div class="risk-list">
            <article v-for="signal in riskSignals" :key="signal">
              <span />
              <p>{{ signal }}</p>
            </article>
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

        <ChartPanel
          title="关键指标趋势"
          subtitle="最近 7 次实验"
          unit="score / ms"
          time-range="06-25 至 07-01"
          :height="284"
          :option="trendOption"
        />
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

.panel {
  min-width: 0;
  padding: 17px 18px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}

.runs-panel,
.compare-panel {
  transition: border-color 0.2s ease, box-shadow 0.2s ease, transform 0.2s ease;
}

.runs-panel:hover,
.compare-panel:hover {
  transform: translateY(-2px);
  border-color: rgba(47, 109, 85, 0.28);
  box-shadow: 0 14px 32px rgba(31, 31, 26, 0.09);
}

.decision-card {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(280px, 360px);
  gap: var(--console-section-gap-lg);
  align-items: center;
  margin-bottom: var(--console-section-gap);
  padding: 22px 24px;
}

.decision-card h2 {
  margin: 12px 0 8px;
  font-size: 26px;
}

.decision-card p,
.decision-card strong {
  display: block;
  margin: 0;
  line-height: 1.55;
}

.decision-card p {
  color: var(--console-text-secondary);
  font-size: 14px;
}

.decision-card strong {
  margin-top: 12px;
  color: var(--console-primary);
  font-size: 16px;
}

.decision-side {
  padding: 16px;
  background: #f3f7f4;
  border: 1px solid #d8e8df;
  border-radius: 12px;
}

.decision-side span,
.decision-side small {
  color: var(--console-text-secondary);
  font-size: 13px;
}

.decision-side b {
  display: block;
  margin: 7px 0 5px;
  font-size: 20px;
}

.decision-side small {
  display: block;
  line-height: 1.45;
}

.experiment-workbench {
  display: grid;
  grid-template-columns: minmax(250px, 300px) minmax(0, 1fr) minmax(280px, 340px);
  gap: var(--console-section-gap);
  align-items: start;
  margin-bottom: var(--console-section-gap);
}

.analysis-grid {
  display: grid;
  grid-template-columns: minmax(420px, 0.85fr) minmax(520px, 1.15fr);
  gap: var(--console-section-gap);
}

.panel-title {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.panel-title h3 {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
}

.panel-title p {
  margin: 4px 0 0;
  color: var(--console-text-muted);
  font-size: 13px;
}

.experiment-list,
.candidate-picker,
.risk-list {
  display: grid;
  gap: 10px;
}

.experiment-row,
.candidate-picker button {
  position: relative;
  width: 100%;
  padding: 13px;
  text-align: left;
  background: #fff;
  border: 1px solid var(--console-border);
  border-radius: 11px;
  overflow: hidden;
  transition:
    transform 0.2s ease,
    border-color 0.2s ease,
    background 0.2s ease,
    box-shadow 0.2s ease;
}

.experiment-row::before,
.candidate-picker button::before {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(135deg, rgba(47, 109, 85, 0.08), transparent 48%);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.experiment-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
}

.experiment-row:hover,
.candidate-picker button:hover {
  transform: translateY(-4px);
  background: #fffefa;
  border-color: rgba(47, 109, 85, 0.38);
  box-shadow: 0 12px 26px rgba(31, 31, 26, 0.1);
}

.experiment-row:hover::before,
.candidate-picker button:hover::before {
  opacity: 1;
}

.experiment-row:hover strong,
.candidate-picker button:hover span {
  color: var(--console-primary);
}

.experiment-row.active,
.candidate-picker button.selected {
  background: var(--console-primary-soft);
  border-color: rgba(47, 109, 85, 0.48);
}

.experiment-row strong,
.candidate-picker span,
.failure-list strong {
  display: block;
  overflow: hidden;
  color: var(--console-text-primary);
  font-size: 14px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.experiment-row span,
.candidate-picker small,
.failure-list span {
  display: block;
  margin-top: 5px;
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.45;
}

.candidate-picker {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin-bottom: 14px;
}

.metric-table {
  overflow: auto;
  border: 1px solid var(--console-border);
  border-radius: 11px;
}

.metric-head,
.metric-line {
  display: grid;
  grid-template-columns: 106px 92px repeat(2, minmax(128px, 1fr));
}

.metric-head {
  color: var(--console-text-secondary);
  font-size: 12px;
  background: #fbfaf5;
}

.metric-head span,
.metric-line span {
  min-width: 0;
  overflow: hidden;
  padding: 10px 12px;
  border-bottom: 1px solid var(--console-border);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.metric-line:last-child span {
  border-bottom: 0;
}

.metric-line {
  font-size: 13px;
  transition: background 0.18s ease, box-shadow 0.18s ease;
}

.metric-line:hover {
  background: #fffefa;
  box-shadow: inset 4px 0 0 rgba(47, 109, 85, 0.34);
}

.metric-line span:first-child {
  color: var(--console-text-secondary);
}

.metric-line .good {
  color: var(--console-success);
  font-weight: 700;
}

.metric-line .bad {
  color: var(--console-danger);
  font-weight: 700;
}

.metric-line small {
  display: block;
  margin-top: 4px;
  color: inherit;
  font-size: 11px;
  font-weight: 600;
}

.config-panel {
  display: grid;
  gap: 11px;
}

label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: 13px;
}

select,
input {
  width: 100%;
  height: 36px;
  padding: 0 10px;
  color: var(--console-text-primary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 9px;
}

.mini-grid {
  display: grid;
  grid-template-columns: 1fr 92px;
  gap: 10px;
}

.field-note {
  margin: -3px 0 0;
  color: var(--console-text-muted);
  font-size: 12px;
  line-height: 1.45;
}

.primary,
.ghost {
  height: 36px;
  padding: 0 15px;
  border-radius: 9px;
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
}

.ghost {
  color: var(--console-text-secondary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
}

.ghost.compact {
  flex: none;
  height: 30px;
  padding: 0 10px;
  font-size: 12px;
}

.risk-list article {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 10px;
  align-items: start;
  padding: 11px 12px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}

.risk-list article span {
  width: 8px;
  height: 8px;
  margin-top: 6px;
  border-radius: 999px;
  background: var(--console-warning);
}

.risk-list p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.45;
}

.failure-list {
  display: grid;
  gap: 9px;
  margin: 14px 0 0;
  padding: 0;
  list-style: none;
}

.failure-list li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
  align-items: center;
  padding: 11px;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}

.empty-inline {
  display: grid;
  place-items: center;
  min-height: 150px;
  color: var(--console-text-muted);
  font-size: 13px;
  border: 1px dashed var(--console-border-strong);
  border-radius: 10px;
}

@media (max-width: 1280px) {
  .decision-card,
  .experiment-workbench,
  .analysis-grid,
  .candidate-picker {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 1500px) {
  .decision-card,
  .analysis-grid {
    grid-template-columns: 1fr;
  }

  .experiment-workbench {
    grid-template-columns: minmax(250px, 300px) minmax(0, 1fr);
  }

  .config-panel {
    grid-column: 1 / -1;
  }

  .candidate-picker {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 1280px) {
  .decision-card,
  .experiment-workbench,
  .analysis-grid,
  .candidate-picker {
    grid-template-columns: 1fr;
  }

  .config-panel {
    grid-column: auto;
  }
}

@media (min-width: 1680px) {
  .experiment-workbench {
    grid-template-columns: minmax(280px, 330px) minmax(0, 1fr) minmax(320px, 380px);
  }

  .analysis-grid {
    grid-template-columns: minmax(480px, 0.9fr) minmax(640px, 1.1fr);
  }
}
</style>
