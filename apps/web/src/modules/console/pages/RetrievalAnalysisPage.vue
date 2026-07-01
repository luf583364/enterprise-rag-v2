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

const configCompareOption = computed<EChartsCoreOption>(() => {
  const configs = payload.value?.configResults ?? [];
  return {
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
        name: "Recall@5",
        type: "bar",
        data: configs.map((item) => item.recall5),
      },
      {
        name: "Recall@10",
        type: "bar",
        data: configs.map((item) => item.recall10),
      },
      {
        name: "Citation",
        type: "line",
        smooth: true,
        data: configs.map((item) => item.citation),
      },
      {
        name: "P95",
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
    tooltip: {
      trigger: "item",
      formatter: (params: { data?: ScatterDatum }) => {
        const item = params.data;
        if (!item) {
          return "";
        }
        return `${item.name}<br/>P95: ${item.value[0]} ms<br/>Recall@5: ${(item.value[1] * 100).toFixed(1)}%`;
      },
    },
    xAxis: { type: "value", name: "P95 ms" },
    yAxis: { type: "value", name: "Recall@5", min: 0.72, max: 0.86 },
    series: [
      {
        name: "configs",
        type: "scatter",
        symbolSize: 16,
        data,
      },
    ],
  };
});

const funnelOption = computed<EChartsCoreOption>(() => {
  const steps = payload.value?.funnel ?? [];
  return {
    tooltip: {
      trigger: "item",
      formatter: (params: { name?: string; value?: number }) =>
        `${params.name ?? ""}<br/>样本数：${params.value ?? 0}`,
    },
    series: [
      {
        name: "质量漏斗",
        type: "funnel",
        left: "8%",
        top: 8,
        bottom: 8,
        width: "84%",
        minSize: "30%",
        maxSize: "100%",
        label: {
          formatter: "{b}: {c}",
          color: "#172033",
          fontSize: 12,
        },
        itemStyle: {
          borderColor: "#fff",
          borderWidth: 1,
        },
        data: steps.map((item) => ({
          name: `${item.name} · loss ${(item.lossRate * 100).toFixed(1)}%`,
          value: item.count,
        })),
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

function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}
</script>

<template>
  <div>
    <ConsolePageHeader crumb="分析与优化" title="检索效果分析">
      <template #actions>
        <StatusBadge v-if="isGenerating" tone="warning">生成中，旧结果保留</StatusBadge>
        <button type="button" class="primary" :disabled="isGenerating" @click="runAnalysis">
          {{ isGenerating ? "生成中..." : "生成分析" }}
        </button>
      </template>
    </ConsolePageHeader>

    <section class="panel filters">
      <label>
        数据集
        <select v-model="filters.datasetId">
          <option value="frozen-v2-behavior">Frozen V2 behavior</option>
          <option value="table-fact-d5">TableFact D5 isolation</option>
          <option value="db-governance">Governed NL2Query</option>
        </select>
      </label>
      <label>
        知识库
        <select v-model="filters.kbId">
          <option value="enterprise-default">enterprise-default</option>
          <option value="carbon-materials">carbon-materials</option>
        </select>
      </label>
      <label>
        索引版本
        <select v-model="filters.indexId">
          <option value="idx-2026-06-30-ready">idx-2026-06-30-ready</option>
          <option value="idx-2026-06-29-active">idx-2026-06-29-active</option>
        </select>
      </label>
      <label>
        检索策略
        <select v-model="filters.strategy">
          <option value="hybrid">hybrid</option>
          <option value="table-first">table-first</option>
          <option value="vector-only">vector-only</option>
        </select>
      </label>
      <label>
        Reranker
        <select v-model="filters.reranker">
          <option value="bge-reranker">bge-reranker</option>
          <option value="none">disabled</option>
        </select>
      </label>
      <label>
        模型
        <select v-model="filters.model">
          <option value="glm-main">GLM main</option>
          <option value="ollama-fallback">Ollama fallback</option>
          <option value="extractive">Extractive</option>
        </select>
      </label>
      <label>
        时间范围
        <select v-model="filters.timeRange">
          <option value="last-24h">最近 24 小时</option>
          <option value="last-7d">最近 7 天</option>
          <option value="last-30d">最近 30 天</option>
        </select>
      </label>
      <label>
        Query Cluster
        <select v-model="filters.clusterId">
          <option value="all">全部</option>
          <option value="cluster-table-company">多公司表格型号</option>
          <option value="cluster-follow-up">多轮追问</option>
          <option value="cluster-db-express">订单物流反查</option>
          <option value="cluster-scan-pdf">扫描 PDF</option>
        </select>
      </label>
    </section>

    <section v-if="pageState === 'loading'" class="state-panel">加载检索分析数据...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      当前 API key 无权访问检索分析。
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
      <section class="kpis">
        <MetricCard
          v-for="kpi in payload?.kpis"
          :key="kpi.id"
          :icon="kpi.icon"
          :label="kpi.label"
          :value="kpi.value"
          :delta="kpi.delta"
          :delta-up="kpi.deltaUp"
          :tone="kpi.tone"
        />
      </section>

      <div class="mid-grid">
        <ChartPanel
          title="不同配置检索效果对比"
          subtitle="Recall / Citation / P95 同屏对比"
          unit="score / ms"
          :height="286"
          :option="configCompareOption"
        />
        <ChartPanel
          title="准确率 - 延迟权衡"
          subtitle="点击散点查看配置详情"
          unit="Recall@5 / ms"
          :height="286"
          :option="scatterOption"
          @chart-click="openScatterConfig"
        />
        <section class="panel ranking-panel">
          <div class="panel-title">
            <h3>Top 配置 / Query Cluster</h3>
            <span>高失败率簇高亮</span>
          </div>
          <ol class="config-rank">
            <li v-for="config in payload?.topConfigs" :key="config.id">
              <strong>{{ config.name }}</strong>
              <span>Recall@5 {{ formatPercent(config.recall5) }} · P95 {{ config.p95 }} ms</span>
            </li>
          </ol>
          <div class="cluster-list">
            <article
              v-for="cluster in payload?.clusters"
              :key="cluster.id"
              :class="{ danger: cluster.failRate >= 0.3, warning: cluster.failRate >= 0.18 && cluster.failRate < 0.3 }"
            >
              <div>
                <strong>{{ cluster.name }}</strong>
                <span>{{ cluster.total }} queries · {{ cluster.topReason }}</span>
              </div>
              <b>{{ formatPercent(cluster.failRate) }}</b>
            </article>
          </div>
        </section>
      </div>

      <div class="bottom-grid">
        <ChartPanel
          title="检索质量漏斗"
          subtitle="各环节流失率"
          unit="count"
          :height="292"
          :option="funnelOption"
        />
        <section class="panel failures-panel">
          <div class="panel-title">
            <h3>代表性失败案例</h3>
            <span>Top 5 + 证据抽屉</span>
          </div>
          <ol class="failure-list">
            <li v-for="sample in payload?.failures.slice(0, 5)" :key="sample.id">
              <div>
                <strong>{{ sample.query }}</strong>
                <span>{{ sample.reason }}</span>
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
            <span>Configuration</span>
            <h2>{{ selectedConfig.name }}</h2>
          </div>
          <button type="button" @click="closeConfigDrawer">关闭</button>
        </header>
        <main>
          <p>{{ selectedConfig.description }}</p>
          <dl>
            <div>
              <dt>Recall@5</dt>
              <dd>{{ formatPercent(selectedConfig.recall5) }}</dd>
            </div>
            <div>
              <dt>Recall@10</dt>
              <dd>{{ formatPercent(selectedConfig.recall10) }}</dd>
            </div>
            <div>
              <dt>MRR</dt>
              <dd>{{ selectedConfig.mrr.toFixed(3) }}</dd>
            </div>
            <div>
              <dt>nDCG</dt>
              <dd>{{ selectedConfig.ndcg.toFixed(3) }}</dd>
            </div>
            <div>
              <dt>Citation</dt>
              <dd>{{ formatPercent(selectedConfig.citation) }}</dd>
            </div>
            <div>
              <dt>Unsupported</dt>
              <dd>{{ formatPercent(selectedConfig.unsupported) }}</dd>
            </div>
            <div>
              <dt>P95</dt>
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
.filters {
  display: grid;
  grid-template-columns: repeat(8, minmax(120px, 1fr));
  gap: 10px;
  margin-bottom: var(--console-section-gap);
  padding: 14px 16px;
}

.filters label {
  display: grid;
  gap: 5px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

select {
  height: 32px;
  padding: 0 9px;
  color: var(--console-text-primary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 7px;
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

.kpis {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}

.mid-grid {
  display: grid;
  grid-template-columns: minmax(360px, 1fr) minmax(360px, 1fr) 360px;
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}

.bottom-grid {
  display: grid;
  grid-template-columns: minmax(420px, 0.9fr) minmax(520px, 1.1fr);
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

.config-rank {
  display: grid;
  gap: 8px;
  margin: 0 0 12px;
  padding: 0;
  list-style: none;
}

.config-rank li {
  padding: 10px;
  background: #f8fbff;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.config-rank strong,
.cluster-list strong,
.failure-list strong {
  display: block;
  overflow: hidden;
  color: var(--console-text-primary);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.config-rank span,
.cluster-list span,
.failure-list span {
  color: var(--console-text-secondary);
  font-size: 11px;
}

.cluster-list {
  display: grid;
  gap: 8px;
}

.cluster-list article {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
  align-items: center;
  padding: 10px;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.cluster-list article.warning {
  border-color: #f8d99c;
  background: #fffaf1;
}

.cluster-list article.danger {
  border-color: #f2b5b5;
  background: #fff5f5;
}

.cluster-list b {
  color: var(--console-danger);
  font-size: 13px;
}

.failure-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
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

.drawer-mask {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: flex;
  justify-content: flex-end;
  background: rgba(15, 23, 42, 0.26);
}

.config-drawer {
  display: flex;
  flex-direction: column;
  width: min(480px, 94vw);
  height: 100vh;
  background: #fff;
  border-left: 1px solid var(--console-border);
  box-shadow: -20px 0 48px rgba(15, 23, 42, 0.16);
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
  font-size: 16px;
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
  font-size: 12px;
  font-weight: 600;
}

@media (max-width: 1280px) {
  .filters {
    grid-template-columns: repeat(4, 1fr);
  }

  .kpis {
    grid-template-columns: repeat(3, 1fr);
  }

  .mid-grid,
  .bottom-grid {
    grid-template-columns: 1fr;
  }
}
</style>
