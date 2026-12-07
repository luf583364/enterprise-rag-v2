<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import type { EChartsCoreOption } from "echarts/core";

import { getOverview, isConsoleApiError } from "@/modules/console/api";
import type { KbHealthStatus, OverviewPayload, PageState } from "@/modules/console/api/types";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const payload = ref<OverviewPayload | null>(null);
const pageState = ref<PageState>("loading");
const errorMessage = ref("");

const trendOption = computed<EChartsCoreOption>(() => {
  const points = payload.value?.trend ?? [];
  return {
    xAxis: { type: "category", data: points.map((item) => item.date) },
    yAxis: [
      { type: "value", name: "请求" },
      { type: "value", name: "ms" },
    ],
    series: [
      { name: "请求数", type: "bar", data: points.map((item) => item.requests) },
      {
        name: "p95 延迟",
        type: "line",
        yAxisIndex: 1,
        smooth: true,
        data: points.map((item) => item.p95),
      },
      {
        name: "平均延迟",
        type: "line",
        yAxisIndex: 1,
        smooth: true,
        data: points.map((item) => item.avg),
      },
    ],
  };
});

// Fixed semantic color per route — kept independent of ChartPanel's default
// series palette so the mapping stays stable regardless of data order.
const ROUTE_COLORS: Record<string, string> = {
  doc: "#2f6d55", // 文档检索 — ink green
  db: "#5f7e9a", // 数据库查询 — gray blue
  hybrid: "#d59b2a", // 混合路由 — amber
  clarify: "#8b7ba8", // 澄清追问 — gray purple
};

const routeOption = computed<EChartsCoreOption>(() => {
  const items = payload.value?.routeShare ?? [];
  return {
    color: items.map((item) => ROUTE_COLORS[item.route] ?? "#9c978d"),
    tooltip: { trigger: "item", formatter: "{b}：{c}%" },
    xAxis: { show: false },
    yAxis: { show: false },
    legend: { show: false },
    series: [
      {
        name: "Route 分布",
        type: "pie",
        radius: ["52%", "78%"],
        center: ["50%", "50%"],
        itemStyle: { borderColor: "#fff", borderWidth: 2 },
        label: { show: false },
        data: items.map((item) => ({ name: item.label, value: item.value })),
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
    payload.value = await getOverview();
    pageState.value = "ready";
  } catch (error) {
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = error instanceof Error ? error.message : "加载总览数据失败。";
  }
}

function formatTime(value: string): string {
  return value.slice(0, 19).replace("T", " ");
}

function kbHealthLabel(status: KbHealthStatus): string {
  return {
    ready: "可检索",
    partial_ready: "部分可检索",
    indexing: "处理中",
    staging_only: "待激活索引",
    no_vectors: "无向量",
    index_unavailable: "索引不可用",
    stale: "待更新",
    needs_attention: "待处理",
    empty: "空知识库",
    healthy: "可检索",
    degraded: "待处理",
  }[status];
}

function kbHealthTone(status: KbHealthStatus): "success" | "info" | "warning" | "danger" | "neutral" {
  if (["ready", "stale", "healthy"].includes(status)) return "success";
  if (["partial_ready", "staging_only", "needs_attention", "degraded"].includes(status)) return "warning";
  if (status === "indexing") return "info";
  if (["no_vectors", "index_unavailable"].includes(status)) return "danger";
  return "neutral";
}
</script>

<template>
  <div class="overview-page">
    <section class="overview-intro">
      <ConsolePageHeader
        crumb="工作台"
        title="运行总览"
        subtitle="查看平台请求、检索与问题处理的整体运行情况。"
      >
        <template #actions>
          <StatusBadge tone="success">运行数据</StatusBadge>
          <ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="loadPage" />
        </template>
      </ConsolePageHeader>
    </section>

    <section v-if="pageState === 'loading'" class="state-panel">加载总览数据...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel danger">
      {{ errorMessage || "当前账号无权限查看总览。" }}
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel danger">
      {{ errorMessage || "加载总览数据失败。" }}
      <ConsoleRefreshButton label="重试" @refresh="loadPage" />
    </section>

    <template v-else-if="payload">
      <section class="overview-summary" aria-label="运行摘要">
        <div class="overview-summary-head">
          <span>运行摘要</span>
          <small>最近 7 日</small>
        </div>
        <section class="kpis">
          <MetricCard
            v-for="m in payload.metrics"
            :key="m.id"
            :icon="m.icon"
            :label="m.label"
            :value="m.value"
            :delta="m.value === '—' || m.delta === '—' ? undefined : m.delta"
            :delta-up="m.deltaUp"
            :tone="m.tone"
          />
        </section>
      </section>

      <section class="row-2 overview-analytics">
        <ChartPanel title="请求趋势" subtitle="最近 7 天" unit="请求 / ms" :option="trendOption" :height="268" />
        <article class="panel route-distribution">
          <ChartPanel title="路由分布" subtitle="最近 7 天占比" :option="routeOption" :height="190" />
          <ul class="route-legend" aria-label="路由占比">
            <li v-for="item in payload.routeShare" :key="item.route">
              <span class="route-dot" :style="{ background: ROUTE_COLORS[item.route] ?? '#9c978d' }" />
              <span>{{ item.label }}</span><strong>{{ item.value }}%</strong>
            </li>
          </ul>
        </article>
      </section>

      <section class="row-3">
        <article class="panel anomalies-panel">
          <header class="panel-head">
            <h3>异常请求</h3>
            <RouterLink to="/admin/traces">查看全部</RouterLink>
          </header>
          <div v-if="payload.anomalies.length" class="anomaly-table-wrap">
            <table class="anomaly-table" aria-label="异常请求记录">
              <thead><tr><th scope="col">路由</th><th scope="col">返回摘要</th><th scope="col">状态 / 耗时</th><th scope="col">时间</th></tr></thead>
              <tbody>
                <tr v-for="item in payload.anomalies.slice(0, 4)" :key="item.request_id">
                  <td><span class="route-pill">{{ item.route }}</span></td>
                  <td class="anomaly-summary">{{ item.answer_preview || "未记录回答摘要" }}</td>
                  <td>{{ item.refused ? "已拒答" : `${item.latency_ms} ms` }}</td>
                  <td><time>{{ formatTime(item.ts) }}</time></td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else class="muted">近期没有异常请求。</p>
        </article>

        <article class="panel">
          <header class="panel-head">
            <h3>待复核问题</h3>
            <RouterLink to="/admin/bad-cases">查看全部</RouterLink>
          </header>
          <ul v-if="payload.pendingBadCases.length" class="mini-list">
            <li v-for="item in payload.pendingBadCases.slice(0, 4)" :key="item.case_id">
              <p class="case-query">{{ item.query }}</p>
              <div class="mini-row"><span class="case-code" :title="item.label">{{ item.label }}</span></div>
              <time>{{ formatTime(item.created_at) }}</time>
            </li>
          </ul>
          <p v-else class="muted">暂无待复核 Bad Case。</p>
        </article>

        <article class="panel">
          <header class="panel-head">
            <h3>知识库健康度</h3>
            <RouterLink to="/knowledge">管理知识库</RouterLink>
          </header>
          <ul class="mini-list kb-list">
            <li v-for="kb in payload.kbHealth" :key="kb.kbId">
              <div class="mini-row">
                <span class="mini-title">{{ kb.name }}</span>
                <StatusBadge :tone="kbHealthTone(kb.status)">
                  {{ kbHealthLabel(kb.status) }}
                </StatusBadge>
              </div>
              <p>{{ kb.indexNote || `${kb.fileCount} 个文件` }}</p>
            </li>
          </ul>
        </article>
      </section>
    </template>
  </div>
</template>

<style scoped>
.route-distribution { padding: 0 16px 16px; }
.route-distribution :deep(.chart-panel) { border: 0; box-shadow: none; padding-inline: 0; background: transparent; }
.route-legend { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 20px; margin: 0; padding: 0; list-style: none; }
.route-legend li { display: flex; align-items: center; gap: 7px; min-width: 0; font-size: var(--text-label); }
.route-legend strong { margin-left: auto; font-variant-numeric: tabular-nums; }
.route-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; }
.case-code { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--text-caption); color: var(--console-text-muted); }
.mini-list .case-query { color: var(--console-text-primary); font-weight: var(--weight-medium); margin-top: 0; }

.overview-page {
  width: 100%;
  margin: 0 auto;
  container-type: inline-size;
}

.overview-intro {
  padding-bottom: 4px;
}

.overview-summary {
  margin-bottom: var(--console-section-gap);
  padding: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
}

.overview-summary-head {
  display: none;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
  color: var(--console-text-primary);
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}

.overview-summary-head small {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  font-weight: var(--weight-medium);
}

.kpis {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 0;
  margin-bottom: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
}
.kpis :deep(.metric),
.kpis :deep(.metric:hover) {
  min-height: 112px;
  padding: 20px 18px;
  border: 0;
  border-right: var(--border-width) solid var(--console-border);
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  transform: none;
}
.kpis :deep(.metric:last-child) {
  border-right: 0;
}
.kpis :deep(.metric::before) {
  content: none;
}
.kpis :deep(.ic),
.kpis :deep(.metric:hover .ic) {
  width: 22px;
  height: 22px;
  background: transparent;
  box-shadow: none;
  transform: none;
}
.kpis :deep(.tone-blue .ic) {
  color: var(--console-primary-ink);
}
.kpis :deep(.value),
.kpis :deep(.metric:hover .value) {
  margin-top: 10px;
  color: var(--console-text-primary);
  font-family: var(--font-display);
  font-size: clamp(26px, 2.2vw, 34px);
  font-weight: var(--weight-semibold);
}
.overview-analytics :deep(.chart-head h3) {
  font-family: var(--font-display);
  font-size: 20px;
}
.row-2 {
  display: grid;
  grid-template-columns: minmax(0, 1.65fr) minmax(340px, 0.85fr);
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}

.overview-analytics > :deep(.chart-panel) {
  min-height: 318px;
}
.row-3 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--console-section-gap);
  align-items: stretch;
}
.anomalies-panel {
  grid-column: 1 / -1;
}
.anomaly-table-wrap {
  overflow-x: auto;
  border: var(--border-width) solid var(--console-border);
  border-radius: 9px;
}
.anomaly-table {
  width: 100%;
  min-width: 560px;
  border-collapse: collapse;
  text-align: left;
  font-size: var(--text-caption);
}
.anomaly-table th {
  padding: 12px 14px;
  background: var(--c-surface-2);
  color: var(--console-text-secondary);
  font-weight: var(--weight-semibold);
}
.anomaly-table td {
  padding: 13px 14px;
  border-top: var(--border-width) solid var(--console-border);
  color: var(--console-text-secondary);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.anomaly-table .anomaly-summary {
  min-width: 190px;
  max-width: 520px;
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.65;
}
.panel {
  min-width: 0;
  background: var(--console-card-bg);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  padding: 17px 18px;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.row-3 .panel:hover {
  border-color: var(--console-border-strong);
  box-shadow: 0 2px 10px rgba(31, 31, 26, 0.06);
}
.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.panel-head h3 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: var(--weight-semibold);
  color: var(--console-text-primary);
}
.panel-head a {
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  text-decoration: none;
  white-space: nowrap;
}
.panel-head a:hover {
  text-decoration: underline;
}
.state-panel {
  display: flex;
  align-items: center;
  gap: 10px;
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  color: var(--console-text-secondary);
  padding: 32px;
  font-size: var(--text-label);
}
.state-panel.danger {
  border-color: var(--console-danger-soft);
  color: var(--console-danger);
}
.ghost {
  height: 28px;
  border: var(--border-width) solid var(--console-border);
  border-radius: 6px;
  background: var(--console-card-bg);
  color: var(--console-text-secondary);
  padding: 0 10px;
  font-size: var(--text-caption);
}
.ghost:hover {
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
}
.mini-list {
  display: grid;
  gap: 10px;
  min-width: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}
.mini-list li {
  min-width: 0;
  overflow: hidden;
  border-top: var(--border-width) solid var(--console-border);
  padding: 12px 0;
}
.mini-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
.mini-title {
  min-width: 0;
  overflow: hidden;
  color: var(--console-text-primary);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.route-pill {
  display: inline-flex;
  flex: none;
  align-items: center;
  height: 18px;
  border-radius: 999px;
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
  padding: 0 8px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.mini-list p {
  display: -webkit-box;
  margin: 6px 0 0;
  overflow: hidden;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  line-height: 1.45;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.mini-list time {
  display: block;
  margin-top: 4px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.kb-list .mini-row {
  gap: 10px;
}
.muted {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: var(--text-label);
  line-height: 1.7;
}
@container (max-width: 1040px) {
  .kpis {
    grid-template-columns: repeat(2, 1fr);
  }
  .kpis :deep(.metric) {
    border-bottom: var(--border-width) solid var(--console-border);
  }
  .kpis :deep(.metric:nth-child(even)) {
    border-right: 0;
  }
  .row-2,
  .row-3 {
    grid-template-columns: 1fr;
  }
}

@container (max-width: 620px) {
  .kpis {
    grid-template-columns: 1fr;
  }
  .kpis :deep(.metric) {
    border-right: 0;
  }
  .kpis :deep(.metric:last-child) {
    border-bottom: 0;
  }
}

@media (min-width: 1680px) {
  .panel {
    padding: 18px 20px;
  }
}
</style>
