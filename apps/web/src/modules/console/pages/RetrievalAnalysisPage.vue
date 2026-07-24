<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import type { EChartsCoreOption } from "echarts/core";

import {
  generateRetrievalAnalysis,
  getRetrievalAnalysis,
  isConsoleApiError,
} from "@/modules/console/api";
import type {
  FailureSample,
  PageState,
  RetrievalAnalysisPayload,
  RetrievalConfigResult,
  RetrievalFilters,
} from "@/modules/console/api/types";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import EvidenceDrawer from "@/modules/console/components/EvidenceDrawer.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

interface ScatterDatum {
  configId: string;
  name: string;
  value: [number, number];
}

const payload = ref<RetrievalAnalysisPayload | null>(null);
const pageState = ref<PageState>("loading");
const isGenerating = ref(false);
const errorMessage = ref("");
const selectedSample = ref<FailureSample | null>(null);
const selectedConfig = ref<RetrievalConfigResult | null>(null);

const filters = ref<RetrievalFilters>({
  datasetId: "frozen-v2-behavior",
  kbId: "enterprise-default",
  indexId: "idx-2026-06-30-ready",
  strategy: "hybrid",
  reranker: "bge-reranker",
  model: "glm-main",
  timeRange: "last-7d",
  clusterId: "all",
});

const bestConfig = computed(() => {
  const configs = payload.value?.configResults ?? [];
  return [...configs].sort((a, b) => scoreConfig(b) - scoreConfig(a))[0] ?? null;
});

const lowestLatencyConfig = computed(() => {
  const configs = payload.value?.configResults ?? [];
  return [...configs].sort((a, b) => a.p95 - b.p95)[0] ?? null;
});

const worstCluster = computed(() => {
  const clusters = payload.value?.clusters ?? [];
  return [...clusters].sort((a, b) => b.failRate - a.failRate)[0] ?? null;
});

const biggestFunnelLoss = computed(() => {
  const steps = payload.value?.funnel ?? [];
  return [...steps].sort((a, b) => b.lossRate - a.lossRate)[0] ?? null;
});

const localizedKpis = computed(() =>
  (payload.value?.kpis ?? []).map((kpi) => ({
    ...kpi,
    label: metricLabel(kpi.label),
  })),
);

const funnelRows = computed(() => {
  const steps = payload.value?.funnel ?? [];
  const maxCount = Math.max(...steps.map((step) => step.count), 1);
  return steps.map((step, index) => ({
    ...step,
    label: funnelStepLabel(step.name),
    description: funnelStepDescription(step.name),
    width: Math.max(10, Math.round((step.count / maxCount) * 100)),
    isLast: index === steps.length - 1,
  }));
});

const decisionText = computed(() => {
  const config = bestConfig.value;
  if (!config) {
    return "生成分析后查看推荐配置。";
  }
  return `${config.name} 综合表现最好：前 5 召回 ${formatPercent(config.recall5)}，引用正确率 ${formatPercent(config.citation)}，P95 延迟 ${config.p95} ms。`;
});

const configCompareOption = computed<EChartsCoreOption>(() => {
  const configs = payload.value?.configResults ?? [];
  return {
    grid: { top: 44, right: 48, bottom: 42, left: 42, containLabel: true },
    tooltip: { trigger: "axis" },
    xAxis: {
      type: "category",
      data: configs.map((item) => item.name),
      axisLabel: { rotate: 18, width: 96, overflow: "truncate" },
    },
    yAxis: [
      { type: "value", min: 0.6, max: 1 },
      { type: "value", name: "ms" },
    ],
    series: [
      {
        name: "前 5 召回",
        type: "bar",
        data: configs.map((item) => item.recall5),
      },
      {
        name: "引用正确率",
        type: "line",
        smooth: true,
        data: configs.map((item) => item.citation),
      },
      {
        name: "无依据回答率",
        type: "line",
        smooth: true,
        data: configs.map((item) => item.unsupported),
      },
      {
        name: "P95 延迟",
        type: "line",
        yAxisIndex: 1,
        smooth: true,
        data: configs.map((item) => item.p95),
      },
    ],
  };
});

const scatterOption = computed<EChartsCoreOption>(() => {
  const data: ScatterDatum[] = (payload.value?.configResults ?? []).map((item) => ({
    configId: item.id,
    name: item.name,
    value: [item.p95, item.recall5],
  }));

  return {
    grid: { top: 32, right: 24, bottom: 40, left: 46, containLabel: true },
    tooltip: {
      trigger: "item",
      formatter: (params: { data?: ScatterDatum }) => {
        const item = params.data;
        if (!item) {
          return "";
        }
        return `${item.name}<br/>P95 延迟：${item.value[0]} ms<br/>前 5 召回：${(item.value[1] * 100).toFixed(1)}%`;
      },
    },
    xAxis: { type: "value", name: "P95 延迟 ms" },
    yAxis: { type: "value", name: "前 5 召回", min: 0.72, max: 0.86 },
    series: [
      {
        name: "配置",
        type: "scatter",
        symbolSize: 18,
        data,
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
    const data = await getRetrievalAnalysis();
    payload.value = data;
    filters.value = { ...data.filters };
    pageState.value = data.configResults.length > 0 ? "ready" : "empty";
  } catch (error) {
    if (isConsoleApiError(error) && error.kind === "permission-denied") {
      pageState.value = "permission-denied";
    } else {
      pageState.value = "error";
    }
    errorMessage.value = error instanceof Error ? error.message : "加载检索分析失败。";
  }
}

async function runAnalysis(): Promise<void> {
  if (isGenerating.value) {
    return;
  }

  isGenerating.value = true;
  try {
    const data = await generateRetrievalAnalysis(filters.value);
    payload.value = data;
    pageState.value = data.configResults.length > 0 ? "ready" : "empty";
  } catch (error) {
    if (!payload.value) {
      pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    }
    errorMessage.value = error instanceof Error ? error.message : "生成检索分析失败。";
  } finally {
    isGenerating.value = false;
  }
}

function openEvidence(sample: FailureSample): void {
  selectedSample.value = sample;
}

function closeEvidence(): void {
  selectedSample.value = null;
}

function openScatterConfig(payloadValue: unknown): void {
  const configId = extractConfigId(payloadValue);
  if (!configId) {
    return;
  }

  selectedConfig.value = payload.value?.configResults.find((item) => item.id === configId) ?? null;
}

function closeConfigDrawer(): void {
  selectedConfig.value = null;
}

function extractConfigId(payloadValue: unknown): string | null {
  if (typeof payloadValue !== "object" || payloadValue === null || !("data" in payloadValue)) {
    return null;
  }
  const data = (payloadValue as { data?: unknown }).data;
  if (typeof data !== "object" || data === null || !("configId" in data)) {
    return null;
  }
  const configId = (data as { configId?: unknown }).configId;
  return typeof configId === "string" ? configId : null;
}

function scoreConfig(config: RetrievalConfigResult): number {
  return config.recall5 * 3 + config.recall10 + config.citation * 2 + config.mrr - config.unsupported * 3 - config.p95 / 5000;
}

function metricLabel(value: string): string {
  const labels: Record<string, string> = {
    "Recall@5": "前 5 召回率",
    "Recall@10": "前 10 召回率",
    MRR: "平均倒数排名",
    "nDCG@10": "前 10 排序质量",
    "Citation Correct": "引用正确率",
    "P95 Latency": "P95 延迟",
    Citation: "引用正确率",
    Unsupported: "无依据回答率",
    P95: "P95 延迟",
  };
  return labels[value] ?? value;
}

function reasonLabel(value: string): string {
  const labels: Record<string, string> = {
    context_resolution: "上下文继承失败",
    evidence_mismatch: "证据不匹配",
    ocr_missing: "扫描件缺少 OCR",
    route_miss: "路由未命中",
    db_slot: "业务槽位缺失",
    semantic_gap: "语义理解偏差",
  };
  return labels[value] ?? value;
}

function funnelStepLabel(value: string): string {
  const labels: Record<string, string> = {
    Queries: "查询进入",
    Routed: "完成路由",
    "TopK Hit": "命中 TopK",
    Reranked: "重排保留",
    Cited: "引用生成",
    Correct: "答案正确",
  };
  return labels[value] ?? value;
}

function funnelStepDescription(value: string): string {
  const labels: Record<string, string> = {
    Queries: "进入评测样本池的查询总量",
    Routed: "成功分配到检索或业务查询路径",
    "TopK Hit": "候选证据进入前 K 结果",
    Reranked: "重排后仍保留关键证据",
    Cited: "回答中生成可追溯引用",
    Correct: "最终答案通过人工或规则验收",
  };
  return labels[value] ?? "该环节的保留样本数";
}

function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}
</script>

<template>
  <div>
    <ConsolePageHeader
      crumb="分析与优化"
      title="检索质量决策"
      subtitle="从配置比较、延迟代价、失败簇和质量链路判断问题出在检索、重排还是引用生成。"
    >
      <template #actions>
        <StatusBadge v-if="isGenerating" tone="warning">生成中，旧结果保留</StatusBadge>
        <button type="button" class="primary" :disabled="isGenerating" @click="runAnalysis">
          {{ isGenerating ? "生成中..." : "生成分析" }}
        </button>
      </template>
    </ConsolePageHeader>

    <section class="panel filter-card">
      <div>
        <strong>分析上下文</strong>
        <span>{{ filters.datasetId }} · {{ filters.kbId }} · {{ filters.indexId }}</span>
      </div>
      <div class="filter-grid">
        <label>
          检索策略
          <AppSelect
            v-model="filters.strategy"
            :options="[
              { value: 'hybrid', label: '混合检索' },
              { value: 'table-first', label: '表格优先' },
              { value: 'vector-only', label: '仅向量检索' },
            ]"
            aria-label="检索策略"
          />
        </label>
        <label>
          重排器
          <AppSelect
            v-model="filters.reranker"
            :options="[
              { value: 'bge-reranker', label: 'BGE 重排器' },
              { value: 'none', label: '关闭重排' },
            ]"
            aria-label="重排器"
          />
        </label>
        <label>
          模型
          <AppSelect
            v-model="filters.model"
            :options="[
              { value: 'glm-main', label: 'GLM 主模型' },
              { value: 'ollama-fallback', label: 'Ollama 兜底' },
              { value: 'extractive', label: '抽取式回答' },
            ]"
            aria-label="模型"
          />
        </label>
        <label>
          问题簇
          <AppSelect
            v-model="filters.clusterId"
            :options="[
              { value: 'all', label: '全部' },
              { value: 'cluster-table-company', label: '多公司表格型号' },
              { value: 'cluster-follow-up', label: '多轮追问' },
              { value: 'cluster-db-express', label: '订单物流反查' },
              { value: 'cluster-scan-pdf', label: '扫描 PDF' },
            ]"
            aria-label="问题簇"
          />
        </label>
      </div>
    </section>

    <section v-if="pageState === 'loading'" class="state-panel">加载检索分析数据...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      当前账号无权访问检索分析。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>检索分析接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <button type="button" class="ghost" @click="loadPage">重试</button>
    </section>
    <section v-else-if="pageState === 'empty'" class="state-panel">
      暂无可分析结果。调整筛选条件后点击“生成分析”。
    </section>

    <template v-else>
      <section class="decision-card panel">
        <div class="decision-main">
          <StatusBadge tone="success">推荐配置</StatusBadge>
          <h2>{{ bestConfig?.name ?? "-" }}</h2>
          <p>{{ decisionText }}</p>
        </div>
        <div class="decision-facts">
          <article>
            <span>最低延迟</span>
            <strong>{{ lowestLatencyConfig?.name ?? "-" }}</strong>
            <small>{{ lowestLatencyConfig ? `${lowestLatencyConfig.p95} ms P95` : "-" }}</small>
          </article>
          <article>
            <span>失败集中</span>
            <strong>{{ worstCluster?.name ?? "-" }}</strong>
            <small>{{ worstCluster ? `${formatPercent(worstCluster.failRate)} · ${reasonLabel(worstCluster.topReason)}` : "-" }}</small>
          </article>
          <article>
            <span>最大链路损失</span>
            <strong>{{ biggestFunnelLoss ? funnelStepLabel(biggestFunnelLoss.name) : "-" }}</strong>
            <small>{{ biggestFunnelLoss ? formatPercent(biggestFunnelLoss.lossRate) : "-" }}</small>
          </article>
        </div>
      </section>

      <section class="kpis">
        <MetricCard
          v-for="kpi in localizedKpis"
          :key="kpi.id"
          :icon="kpi.icon"
          :label="kpi.label"
          :value="kpi.value"
          :delta="kpi.delta"
          :delta-up="kpi.deltaUp"
          :tone="kpi.tone"
        />
      </section>

      <div class="quality-grid">
        <section class="panel ranking-panel">
          <div class="panel-title">
            <div>
              <h3>配置排名</h3>
              <p>综合召回率、引用正确率、无依据回答率与延迟派生排序</p>
            </div>
          </div>
          <ol class="config-rank">
            <li v-for="config in payload?.topConfigs" :key="config.id">
              <button type="button" @click="selectedConfig = config">
                <strong>{{ config.name }}</strong>
                <span>前 5 召回 {{ formatPercent(config.recall5) }} · P95 延迟 {{ config.p95 }} ms</span>
              </button>
            </li>
          </ol>
        </section>

        <ChartPanel
          title="配置效果对比"
          subtitle="召回率 / 引用正确率 / 无依据回答率 / P95 延迟同屏对比"
          unit="得分 / 毫秒"
          :height="300"
          :option="configCompareOption"
        />

        <ChartPanel
          title="准确率 - 延迟代价"
          subtitle="点击散点查看配置详情"
          unit="前 5 召回 / 毫秒"
          :height="300"
          :option="scatterOption"
          @chart-click="openScatterConfig"
        />
      </div>

      <div class="diagnosis-grid">
        <section class="panel cluster-panel">
          <div class="panel-title">
            <div>
              <h3>失败 Query 集中区</h3>
              <p>用于判断问题集中在检索还是引用。</p>
            </div>
          </div>
          <div class="cluster-list">
            <article
              v-for="cluster in payload?.clusters"
              :key="cluster.id"
              :class="{ danger: cluster.failRate >= 0.3, warning: cluster.failRate >= 0.18 && cluster.failRate < 0.3 }"
            >
              <div>
                <strong>{{ cluster.name }}</strong>
                <span>{{ cluster.total }} 条查询 · {{ reasonLabel(cluster.topReason) }}</span>
              </div>
              <b>{{ formatPercent(cluster.failRate) }}</b>
            </article>
          </div>
        </section>

        <section class="panel quality-flow-panel">
          <div class="panel-title">
            <div>
              <h3>检索质量链路</h3>
              <p>用阶段保留量和流失率展示问题从哪里开始放大。</p>
            </div>
          </div>
          <ol class="quality-flow">
            <li v-for="step in funnelRows" :key="step.name" :class="{ final: step.isLast }">
              <div class="flow-main">
                <span class="flow-dot" />
                <div>
                  <strong>{{ step.label }}</strong>
                  <small>{{ step.description }}</small>
                </div>
                <b>{{ step.count }}</b>
              </div>
              <div class="flow-bar">
                <i :style="{ width: `${step.width}%` }" />
              </div>
              <div class="flow-meta">
                <span>保留样本 {{ step.count }}</span>
                <span>本环节流失 {{ formatPercent(step.lossRate) }}</span>
              </div>
            </li>
          </ol>
        </section>

        <section class="panel failures-panel">
          <div class="panel-title">
            <div>
              <h3>代表性失败案例</h3>
              <p>点击查看 Evidence 抽屉</p>
            </div>
          </div>
          <ol class="failure-list">
            <li v-for="sample in payload?.failures.slice(0, 5)" :key="sample.id">
              <div>
                <strong>{{ sample.query }}</strong>
                <span>{{ reasonLabel(sample.reason) }}</span>
              </div>
              <button type="button" class="ghost compact" @click="openEvidence(sample)">证据</button>
            </li>
          </ol>
        </section>
      </div>
    </template>

    <div v-if="selectedConfig" class="drawer-mask" @click.self="closeConfigDrawer">
      <aside class="config-drawer">
        <header>
          <div>
            <span>配置详情</span>
            <h2>{{ selectedConfig.name }}</h2>
          </div>
          <button type="button" @click="closeConfigDrawer">关闭</button>
        </header>
        <main>
          <p>{{ selectedConfig.description }}</p>
          <dl>
            <div>
              <dt>前 5 召回</dt>
              <dd>{{ formatPercent(selectedConfig.recall5) }}</dd>
            </div>
            <div>
              <dt>前 10 召回</dt>
              <dd>{{ formatPercent(selectedConfig.recall10) }}</dd>
            </div>
            <div>
              <dt>平均倒数排名</dt>
              <dd>{{ selectedConfig.mrr.toFixed(3) }}</dd>
            </div>
            <div>
              <dt>排序质量</dt>
              <dd>{{ selectedConfig.ndcg.toFixed(3) }}</dd>
            </div>
            <div>
              <dt>引用正确率</dt>
              <dd>{{ formatPercent(selectedConfig.citation) }}</dd>
            </div>
            <div>
              <dt>无依据回答率</dt>
              <dd>{{ formatPercent(selectedConfig.unsupported) }}</dd>
            </div>
            <div>
              <dt>P95 延迟</dt>
              <dd>{{ selectedConfig.p95 }} ms</dd>
            </div>
          </dl>
        </main>
      </aside>
    </div>

    <EvidenceDrawer :open="selectedSample !== null" :sample="selectedSample" @close="closeEvidence" />
  </div>
</template>

<style scoped>
.panel {
  min-width: 0;
  padding: 17px 18px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}

.filter-card {
  display: grid;
  grid-template-columns: minmax(260px, 320px) minmax(0, 1fr);
  gap: var(--console-section-gap);
  align-items: end;
  margin-bottom: var(--console-section-gap);
  box-shadow: none;
}

.filter-card strong,
.filter-card span {
  display: block;
}

.filter-card strong {
  font-size: 16px;
}

.filter-card span {
  margin-top: 6px;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.45;
}

.filter-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: 13px;
}

select {
  height: 36px;
  padding: 0 10px;
  color: var(--console-text-primary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 9px;
}

.state-panel {
  display: grid;
  gap: 10px;
  place-items: center;
  min-height: 340px;
  padding: 28px;
  color: var(--console-text-secondary);
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.state-panel.error {
  color: var(--console-danger);
}

.decision-card {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(420px, 520px);
  gap: var(--console-section-gap-lg);
  align-items: center;
  margin-bottom: var(--console-section-gap);
  padding: 22px 24px;
}

.decision-main h2 {
  margin: 12px 0 8px;
  font-size: 28px;
}

.decision-main p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 15px;
  line-height: 1.6;
}

.decision-facts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.decision-facts article {
  min-height: 104px;
  padding: 13px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 12px;
}

.decision-facts span,
.decision-facts small {
  color: var(--console-text-secondary);
  font-size: 12px;
}

.decision-facts strong {
  display: block;
  margin: 7px 0 5px;
  overflow: hidden;
  color: var(--console-text-primary);
  font-size: 15px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.decision-facts small {
  display: block;
  line-height: 1.4;
}

.kpis {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}

.quality-grid,
.diagnosis-grid {
  display: grid;
  gap: 14px;
  margin-bottom: var(--console-section-gap);
}

.quality-grid {
  grid-template-columns: minmax(260px, 320px) minmax(0, 1fr) minmax(0, 1fr);
}

.diagnosis-grid {
  grid-template-columns: minmax(280px, 340px) minmax(0, 0.95fr) minmax(0, 1.05fr);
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

.config-rank {
  display: grid;
  gap: 9px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.config-rank button {
  width: 100%;
  padding: 12px;
  text-align: left;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 11px;
}

.config-rank button:hover {
  border-color: var(--console-border-strong);
}

.config-rank strong,
.cluster-list strong,
.failure-list strong {
  display: block;
  overflow: hidden;
  color: var(--console-text-primary);
  font-size: 14px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.config-rank span,
.cluster-list span,
.failure-list span {
  display: block;
  margin-top: 5px;
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.45;
}

.cluster-list,
.failure-list {
  display: grid;
  gap: 9px;
  margin: 0;
  padding: 0;
}

.failure-list {
  list-style: none;
}

.cluster-list article,
.failure-list li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
  align-items: center;
  padding: 12px;
  border: 1px solid var(--console-border);
  border-radius: 11px;
}

.cluster-list article.warning {
  border-color: #e3c989;
  background: #fffaf1;
}

.cluster-list article.danger {
  border-color: #e3aaa0;
  background: #fff5f2;
}

.cluster-list b {
  color: var(--console-danger);
  font-size: 14px;
}

.quality-flow-panel {
  min-height: 100%;
}

.quality-flow {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.quality-flow li {
  display: grid;
  gap: 8px;
  border: 1px solid var(--console-border);
  border-radius: 12px;
  background: #fbfaf5;
  padding: 12px;
}

.quality-flow li.final {
  border-color: rgba(47, 109, 85, 0.24);
  background: #f3faf6;
}

.flow-main {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr) auto;
  gap: 10px;
  align-items: center;
}

.flow-dot {
  width: 10px;
  height: 10px;
  border-radius: 999px;
  background: var(--console-primary);
  box-shadow: 0 0 0 5px rgba(47, 109, 85, 0.12);
}

.flow-main strong,
.flow-main small {
  display: block;
  min-width: 0;
}

.flow-main strong {
  color: var(--console-text-primary);
  font-size: 14px;
}

.flow-main small,
.flow-meta {
  color: var(--console-text-muted);
  font-size: 12px;
}

.flow-main b {
  color: var(--console-text-primary);
  font-size: 18px;
}

.flow-bar {
  height: 8px;
  border-radius: 999px;
  background: #eee8da;
  overflow: hidden;
}

.flow-bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #2f6d55, #83ad9b);
}

.flow-meta {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}

.drawer-mask {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: flex;
  justify-content: flex-end;
  background: rgba(31, 31, 26, 0.24);
}

.config-drawer {
  display: flex;
  flex-direction: column;
  width: min(480px, 94vw);
  height: 100vh;
  background: #fff;
  border-left: 1px solid var(--console-border);
  box-shadow: -20px 0 48px rgba(31, 31, 26, 0.16);
}

.config-drawer header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 18px 20px;
  border-bottom: 1px solid var(--console-border);
}

.config-drawer header span {
  color: var(--console-primary);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.config-drawer h2 {
  margin: 4px 0 0;
  font-size: 18px;
}

.config-drawer header button {
  height: 32px;
  padding: 0 12px;
  color: var(--console-text-secondary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
}

.config-drawer main {
  padding: 16px 20px;
}

.config-drawer p {
  margin: 0 0 14px;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.5;
}

.config-drawer dl {
  display: grid;
  gap: 9px;
  margin: 0;
}

.config-drawer dl div {
  display: grid;
  grid-template-columns: 110px minmax(0, 1fr);
  gap: 10px;
  padding: 9px 0;
  border-bottom: 1px solid var(--console-border);
}

.config-drawer dt {
  color: var(--console-text-muted);
  font-size: 12px;
}

.config-drawer dd {
  margin: 0;
  color: var(--console-text-primary);
  font-size: 13px;
  font-weight: 700;
}

@media (max-width: 1280px) {
  .filter-card,
  .decision-card,
  .quality-grid,
  .diagnosis-grid {
    grid-template-columns: 1fr;
  }

  .filter-grid {
    grid-template-columns: repeat(2, 1fr);
  }

  .kpis {
    grid-template-columns: repeat(3, 1fr);
  }
}

@media (max-width: 1500px) {
  .filter-card,
  .decision-card {
    grid-template-columns: 1fr;
  }

  .quality-grid {
    grid-template-columns: minmax(250px, 300px) minmax(0, 1fr);
  }

  .quality-grid > :last-child {
    grid-column: 1 / -1;
  }

  .diagnosis-grid {
    grid-template-columns: minmax(280px, 340px) minmax(0, 1fr);
  }

  .diagnosis-grid > :last-child {
    grid-column: 1 / -1;
  }

  .filter-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .decision-facts {
    grid-template-columns: repeat(3, minmax(160px, 1fr));
    overflow-x: auto;
  }

  .kpis {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 1280px) {
  .filter-card,
  .decision-card,
  .quality-grid,
  .diagnosis-grid {
    grid-template-columns: 1fr;
  }

  .quality-grid > :last-child,
  .diagnosis-grid > :last-child {
    grid-column: auto;
  }
}

@media (min-width: 1680px) {
  .quality-grid {
    grid-template-columns: minmax(300px, 360px) minmax(0, 1fr) minmax(0, 1fr);
  }

  .diagnosis-grid {
    grid-template-columns: minmax(320px, 380px) minmax(0, 1fr) minmax(0, 1fr);
  }
}
</style>
