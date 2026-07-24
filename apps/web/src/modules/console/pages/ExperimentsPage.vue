<script setup lang="ts">
import { computed, ref } from "vue";
import type { EChartsCoreOption } from "echarts/core";

import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

// 展示用静态数据（未接后端）。
type RunStatus = "通过" | "未通过" | "进行中";

interface ExperimentRow {
  id: string;
  name: string;
  dataset: string;
  plan: string;
  routeAcc: number;
  recall5: number;
  mrr: number;
  ndcg: number;
  citation: number;
  p95: number;
  status: RunStatus;
  time: string;
}

const kpis = [
  { icon: "flask", label: "近 7 日实验数", value: "38", delta: "较上周期 26%", deltaUp: true, tone: "blue" as const },
  { icon: "gauge", label: "通过率", value: "64.2%", delta: "较上周期 8.7%", deltaUp: true, tone: "success" as const },
  { icon: "route", label: "平均 Recall@5", value: "0.684", delta: "较上周期 0.038", deltaUp: true, tone: "purple" as const },
  { icon: "layers", label: "平均 nDCG@5", value: "0.612", delta: "较上周期 0.027", deltaUp: true, tone: "warning" as const },
  { icon: "box", label: "平均 P95 延迟", value: "412 ms", delta: "较上周期 36ms", deltaUp: false, tone: "danger" as const },
];

const rows: ExperimentRow[] = [
  { id: "05029", name: "混合检索_v3.2_05029", dataset: "搜索评测集 v2.1", plan: "hybrid-v3.2", routeAcc: 0.872, recall5: 0.721, mrr: 0.589, ndcg: 0.659, citation: 0.893, p95: 368, status: "通过", time: "2025-05-29 10:32" },
  { id: "05028", name: "BM25 调优_v1.4_05028", dataset: "搜索评测集 v2.1", plan: "bm25-v1.4", routeAcc: 0.821, recall5: 0.643, mrr: 0.511, ndcg: 0.572, citation: 0.861, p95: 295, status: "通过", time: "2025-05-28 16:51" },
  { id: "05027", name: "重排模型_v2.0_05027", dataset: "搜索评测集 v2.1", plan: "rerank-v2.0", routeAcc: 0.889, recall5: 0.737, mrr: 0.603, ndcg: 0.672, citation: 0.905, p95: 512, status: "通过", time: "2025-05-27 14:18" },
  { id: "05026", name: "混合检索_v3.1_05026", dataset: "搜索评测集 v2.1", plan: "hybrid-v3.1", routeAcc: 0.851, recall5: 0.702, mrr: 0.562, ndcg: 0.625, citation: 0.882, p95: 446, status: "通过", time: "2025-05-26 11:07" },
  { id: "05025", name: "多路由策略_v1.3_05025", dataset: "搜索评测集 v2.1", plan: "route-v1.3", routeAcc: 0.798, recall5: 0.598, mrr: 0.471, ndcg: 0.537, citation: 0.835, p95: 401, status: "未通过", time: "2025-05-25 20:33" },
  { id: "05024", name: "BM25 基线_v1.0_05024", dataset: "搜索评测集 v2.1", plan: "bm25-v1.0", routeAcc: 0.713, recall5: 0.512, mrr: 0.392, ndcg: 0.451, citation: 0.772, p95: 273, status: "未通过", time: "2025-05-24 15:21" },
  { id: "05023", name: "向量检索_v1.2_05023", dataset: "搜索评测集 v2.0", plan: "dense-v1.2", routeAcc: 0.764, recall5: 0.561, mrr: 0.432, ndcg: 0.486, citation: 0.798, p95: 334, status: "未通过", time: "2025-05-23 09:42" },
  { id: "05022", name: "重排模型_v1.8_05022", dataset: "搜索评测集 v2.0", plan: "rerank-v1.8", routeAcc: 0.841, recall5: 0.692, mrr: 0.548, ndcg: 0.613, citation: 0.879, p95: 509, status: "通过", time: "2025-05-22 18:30" },
];

const trendMetric = ref<"recall5" | "ndcg" | "routeAcc" | "mrr">("recall5");
const compareMetric = ref<"ndcg" | "recall5" | "citation">("ndcg");

const trendSeries: Record<string, number[]> = {
  recall5: [0.55, 0.58, 0.6, 0.63, 0.66, 0.7, 0.72],
  ndcg: [0.5, 0.53, 0.56, 0.59, 0.6, 0.63, 0.66],
  routeAcc: [0.79, 0.81, 0.82, 0.85, 0.86, 0.87, 0.87],
  mrr: [0.43, 0.46, 0.48, 0.52, 0.55, 0.57, 0.59],
};
const trendDates = ["05-23", "05-24", "05-25", "05-26", "05-27", "05-28", "05-29"];

const trendOption = computed<EChartsCoreOption>(() => ({
  grid: { top: 24, right: 16, bottom: 28, left: 34, containLabel: true },
  legend: { show: false },
  tooltip: { trigger: "axis" },
  xAxis: { type: "category", boundaryGap: false, data: trendDates },
  yAxis: { type: "value", min: 0.4, max: 0.8 },
  series: [
    {
      name: "混合检索 v3.2",
      type: "line",
      smooth: true,
      showSymbol: true,
      symbolSize: 6,
      data: trendSeries[trendMetric.value],
      markLine: {
        silent: true,
        symbol: "none",
        lineStyle: { color: "#c9c2b2", type: "dashed" },
        data: [{ yAxis: 0.6, name: "整体均值" }],
      },
    },
  ],
}));

const dimensionOption = computed<EChartsCoreOption>(() => ({
  color: ["#2f8f6b", "#d59b2a", "#5f7e9a"],
  tooltip: { trigger: "item", formatter: "{b}：{c} ({d}%)" },
  legend: { orient: "vertical", right: 8, top: "center", itemWidth: 10, itemHeight: 10 },
  series: [
    {
      name: "评测维度分布",
      type: "pie",
      radius: ["52%", "74%"],
      center: ["38%", "50%"],
      avoidLabelOverlap: false,
      itemStyle: { borderColor: "#fff", borderWidth: 2 },
      label: { show: true, position: "center", formatter: "{total|38}\n{sub|总实验数}", rich: { total: { fontSize: 26, fontWeight: 800, color: "#1f1f1a" }, sub: { fontSize: 12, color: "#9c978d", padding: [6, 0, 0, 0] } } },
      emphasis: { label: { show: true } },
      data: [
        { name: "通过", value: 24 },
        { name: "未通过", value: 10 },
        { name: "进行中", value: 4 },
      ],
    },
  ],
}));

const compareData = computed(() => {
  const key = compareMetric.value;
  return [...rows]
    .sort((a, b) => b[key] - a[key])
    .slice(0, 5)
    .reverse();
});

const compareOption = computed<EChartsCoreOption>(() => {
  const items = compareData.value;
  return {
    grid: { top: 12, right: 48, bottom: 28, left: 150, containLabel: true },
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: { type: "value", min: 0, max: 1 },
    yAxis: { type: "category", data: items.map((item) => item.name.replace(/_/g, " ")) },
    series: [
      {
        type: "bar",
        barWidth: 14,
        itemStyle: {
          borderRadius: [0, 7, 7, 0],
          color: (params: { dataIndex: number }) => (items[params.dataIndex].status === "通过" ? "#2f8f6b" : "#d59b2a"),
        },
        label: { show: true, position: "right", formatter: ({ value }: { value: number }) => value.toFixed(3), color: "#6f6a60", fontSize: 11 },
        data: items.map((item) => item[compareMetric.value]),
      },
    ],
  };
});

const best = rows[0];

function statusTone(status: RunStatus): "success" | "warning" | "info" {
  if (status === "通过") return "success";
  if (status === "进行中") return "info";
  return "warning";
}

function fmt(value: number): string {
  return value.toFixed(3);
}
</script>

<template>
  <div>
    <ConsolePageHeader crumb="工作台" title="实验评测" />

    <section class="kpis">
      <MetricCard
        v-for="item in kpis"
        :key="item.label"
        :icon="item.icon"
        :label="item.label"
        :value="item.value"
        :delta="item.delta"
        :delta-up="item.deltaUp"
        :tone="item.tone"
      />
    </section>

    <section class="toolbar">
      <div class="toolbar-left">
        <button type="button" class="primary"><ConsoleIcon name="flask" :size="15" /> 新建实验</button>
        <button type="button" class="ghost"><ConsoleIcon name="route" :size="15" /> 运行评测</button>
        <button type="button" class="ghost"><ConsoleIcon name="upload" :size="15" /> 导出报告 ▾</button>
      </div>
      <div class="toolbar-right">
        <span class="date-pill"><ConsoleIcon name="scroll" :size="14" /> 2025-05-22 ~ 2025-05-29</span>
        <AppSelect
          :options="[
            { value: 'all', label: '全部状态' },
            { value: 'passed', label: '通过' },
            { value: 'failed', label: '未通过' },
            { value: 'running', label: '进行中' },
          ]"
          size="small"
          aria-label="状态筛选"
        />
        <button type="button" class="icon-btn" title="刷新"><ConsoleIcon name="route" :size="15" /></button>
      </div>
    </section>

    <div class="main-grid">
      <section class="panel table-panel">
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th class="left">实验名称</th>
                <th>数据集</th>
                <th>配置方案</th>
                <th>Route Acc</th>
                <th>Recall@5</th>
                <th>MRR</th>
                <th>nDCG@5</th>
                <th>引用准确率</th>
                <th>P95 (ms)</th>
                <th>状态</th>
                <th>时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in rows" :key="row.id">
                <td class="left name">{{ row.name }}</td>
                <td class="muted">{{ row.dataset }}</td>
                <td><span class="tag">{{ row.plan }}</span></td>
                <td class="num">{{ fmt(row.routeAcc) }}</td>
                <td class="num">{{ fmt(row.recall5) }}</td>
                <td class="num">{{ fmt(row.mrr) }}</td>
                <td class="num">{{ fmt(row.ndcg) }}</td>
                <td class="num">{{ fmt(row.citation) }}</td>
                <td class="num">{{ row.p95 }}</td>
                <td>
                  <span class="status-dot" :class="statusTone(row.status)" />{{ row.status }}
                </td>
                <td class="muted nowrap">{{ row.time }}</td>
                <td class="ops"><a>详情</a><button type="button" class="kebab">⋮</button></td>
              </tr>
            </tbody>
          </table>
        </div>
        <footer class="table-foot">
          <span>共 38 条</span>
          <div class="pager">
            <AppSelect
              :options="[{ value: 10, label: '10 条/页' }, { value: 20, label: '20 条/页' }]"
              size="small"
              aria-label="每页条数"
            />
            <button type="button" class="pg">‹</button>
            <button type="button" class="pg active">1</button>
            <button type="button" class="pg">2</button>
            <button type="button" class="pg">3</button>
            <button type="button" class="pg">4</button>
            <button type="button" class="pg">›</button>
            <span class="goto">前往 <input value="1"> 页</span>
          </div>
        </footer>
      </section>

      <aside class="side-col">
        <section class="panel best-panel">
          <div class="panel-title">
            <h3>当前最佳配置</h3>
            <StatusBadge tone="success">通过</StatusBadge>
          </div>
          <div class="best-name">{{ best.name.split("_").slice(0, 2).join("_") }}<span class="tag">{{ best.plan }}</span></div>
          <div class="best-meta">
            <div><span>数据集</span><b>{{ best.dataset }}</b></div>
            <div><span>评测时间</span><b>{{ best.time }}</b></div>
          </div>
          <div class="best-metrics">
            <div><span>Recall@5</span><b>{{ fmt(best.recall5) }}</b></div>
            <div><span>nDCG@5</span><b>{{ fmt(best.ndcg) }}</b></div>
            <div><span>Route Acc</span><b>{{ fmt(best.routeAcc) }}</b></div>
            <div><span>MRR</span><b>{{ fmt(best.mrr) }}</b></div>
            <div><span>引用准确率</span><b>{{ fmt(best.citation) }}</b></div>
            <div><span>P95 (ms)</span><b>{{ best.p95 }}</b></div>
          </div>
          <button type="button" class="ghost full">查看详情 →</button>
        </section>

        <ChartPanel title="指标趋势" subtitle="近 7 天" :option="trendOption" :height="200">
          <template #default />
        </ChartPanel>
        <div class="trend-select">
          <AppSelect
            v-model="trendMetric"
            :options="[
              { value: 'recall5', label: 'Recall@5' },
              { value: 'ndcg', label: 'nDCG@5' },
              { value: 'routeAcc', label: 'Route Acc' },
              { value: 'mrr', label: 'MRR' },
            ]"
            size="small"
            aria-label="趋势指标"
          />
        </div>
      </aside>
    </div>

    <div class="bottom-grid">
      <ChartPanel title="评测维度分布" subtitle="近 7 天" :option="dimensionOption" :height="240" />
      <section class="panel">
        <div class="panel-title">
          <h3>最近结果对比 <span class="soft">(Top 5)</span></h3>
          <AppSelect
            v-model="compareMetric"
            class="inline-select"
            :options="[
              { value: 'ndcg', label: 'nDCG@5' },
              { value: 'recall5', label: 'Recall@5' },
              { value: 'citation', label: '引用准确率' },
            ]"
            size="small"
            aria-label="对比指标"
          />
        </div>
        <ChartPanel title="" :option="compareOption" :height="240" class="bare" />
      </section>
    </div>
  </div>
</template>

<style scoped>
.kpis {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: var(--console-section-gap);
}
.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.date-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 12px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-secondary);
  font-size: 13px;
}
.icon-btn {
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-secondary);
}

.panel {
  min-width: 0;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
  padding: 16px 18px;
}

.main-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(300px, 340px);
  gap: var(--console-section-gap);
  align-items: start;
  margin-bottom: var(--console-section-gap);
}

.table-panel {
  padding: 6px 6px 12px;
}
.table-scroll {
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
thead th {
  padding: 12px 10px;
  color: var(--console-text-secondary);
  font-weight: 600;
  text-align: right;
  white-space: nowrap;
  border-bottom: 1px solid var(--console-border);
}
thead th.left {
  text-align: left;
}
tbody td {
  padding: 12px 10px;
  text-align: right;
  border-bottom: 1px solid var(--console-border);
  white-space: nowrap;
  color: var(--console-text-primary);
}
tbody tr:last-child td {
  border-bottom: 0;
}
tbody tr:hover td {
  background: #fbfaf5;
}
td.left {
  text-align: left;
}
td.name {
  font-weight: 650;
}
td.num {
  font-variant-numeric: tabular-nums;
}
td.muted {
  color: var(--console-text-secondary);
}
.tag {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: 6px;
  background: var(--console-neutral-soft);
  color: var(--console-text-secondary);
  font-size: 12px;
}
.status-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-right: 6px;
  border-radius: 999px;
  vertical-align: middle;
}
.status-dot.success {
  background: var(--console-success);
}
.status-dot.warning {
  background: var(--console-warning);
}
.status-dot.info {
  background: var(--console-info);
}
.ops {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  align-items: center;
}
.ops a {
  color: var(--console-primary);
  font-weight: 600;
  cursor: pointer;
}
.kebab {
  border: 0;
  background: transparent;
  color: var(--console-text-muted);
  cursor: pointer;
}
.table-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 10px 4px;
  color: var(--console-text-secondary);
  font-size: 13px;
}
.pager {
  display: flex;
  align-items: center;
  gap: 6px;
}
.pg {
  min-width: 30px;
  height: 30px;
  padding: 0 8px;
  border: 1px solid var(--console-border);
  border-radius: 7px;
  background: #fff;
  color: var(--console-text-secondary);
  cursor: pointer;
}
.pg.active {
  border-color: var(--console-primary);
  background: var(--console-primary-soft);
  color: var(--console-primary);
  font-weight: 700;
}
.goto {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.goto input {
  width: 42px;
  height: 30px;
  text-align: center;
  border: 1px solid var(--console-border-strong);
  border-radius: 7px;
}

.side-col {
  display: grid;
  gap: var(--console-section-gap);
}
.panel-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}
.panel-title h3 {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
}
.panel-title .soft {
  color: var(--console-text-muted);
  font-weight: 500;
  font-size: 13px;
}
.best-name {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  font-weight: 750;
  color: var(--console-text-primary);
}
.best-meta {
  display: grid;
  gap: 8px;
  margin: 14px 0;
  padding: 12px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}
.best-meta div {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 13px;
}
.best-meta span {
  color: var(--console-text-muted);
}
.best-meta b {
  color: var(--console-text-secondary);
  font-weight: 600;
}
.best-metrics {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px 10px;
  margin-bottom: 14px;
}
.best-metrics div {
  display: grid;
  gap: 3px;
}
.best-metrics span {
  color: var(--console-text-muted);
  font-size: 12px;
}
.best-metrics b {
  color: var(--console-text-primary);
  font-size: 18px;
  font-variant-numeric: tabular-nums;
}
.trend-select {
  display: flex;
  justify-content: flex-end;
  margin-top: -46px;
  margin-bottom: 8px;
  padding-right: 6px;
  position: relative;
  z-index: 2;
  pointer-events: none;
}
.trend-select :deep(.app-select) {
  pointer-events: auto;
  width: auto;
}

.bottom-grid {
  display: grid;
  grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.35fr);
  gap: var(--console-section-gap);
}
.inline-select {
  width: auto;
}
.bare {
  border: 0;
  box-shadow: none;
  padding: 0;
}
:deep(.bare .chart-head) {
  display: none;
}

select {
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-primary);
  font-size: 13px;
}
.primary,
.ghost {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 14px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
}
.primary {
  color: #fff;
  background: var(--console-primary);
  border: 0;
}
.ghost {
  color: var(--console-text-secondary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
}
.ghost.full {
  width: 100%;
  justify-content: center;
}

@media (max-width: 1400px) {
  .kpis {
    grid-template-columns: repeat(3, 1fr);
  }
  .main-grid,
  .bottom-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 900px) {
  .kpis {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
