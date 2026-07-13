<script setup lang="ts">
import { computed } from "vue";
import { Clock3, Database, Download, ShieldCheck } from "@lucide/vue";
import type { EChartsCoreOption } from "echarts/core";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import type {
  AnalysisTable,
  AnalyticsKpi,
  BusinessAnalyticsResponse,
  ChartPayload,
} from "@shared/analytics";

const props = withDefaults(
  defineProps<{
    response?: BusinessAnalyticsResponse | null;
    loading?: boolean;
  }>(),
  { response: null, loading: false },
);

const emit = defineEmits<{ export: [] }>();

const result = computed(() => props.response?.result ?? null);
const visualCharts = computed(() =>
  (result.value?.charts ?? [])
    .map((chart, index) => ({ chart, table: result.value?.tables[index] }))
    .filter(({ chart }) => chart.chart_type !== "table"),
);

const METRIC_LABELS: Record<string, string> = {
  sales_amount_total: "销售额",
  sales_quantity_total: "销售数量",
  order_count: "订单数",
  avg_order_value: "平均客单价",
};

function metricLabel(metricId: string): string {
  return METRIC_LABELS[metricId] ?? metricId;
}

function metricIcon(metricId: string): string {
  if (metricId === "order_count") return "list";
  if (metricId === "sales_quantity_total") return "box";
  if (metricId === "avg_order_value") return "gauge";
  return "database";
}

function metricTone(metricId: string): "blue" | "success" | "warning" | "purple" {
  if (metricId === "order_count") return "blue";
  if (metricId === "sales_quantity_total") return "warning";
  if (metricId === "avg_order_value") return "purple";
  return "success";
}

function kpiValue(kpi: AnalyticsKpi): string {
  const formatted = formatDecimalString(kpi.value);
  if (kpi.metric_id === "sales_amount_total" || kpi.metric_id === "avg_order_value") {
    return `¥${formatted}`;
  }
  return formatted;
}

function kpiDelta(kpi: AnalyticsKpi): string {
  if (kpi.delta_pct !== undefined && kpi.delta_pct !== null) {
    return `${formatDecimalString(kpi.delta_pct)}%`;
  }
  return kpi.delta ? formatDecimalString(kpi.delta) : "";
}

function deltaUp(kpi: AnalyticsKpi): boolean {
  return !(kpi.delta ?? kpi.delta_pct ?? "").trim().startsWith("-");
}

function formatDecimalString(value: string): string {
  const sign = value.startsWith("-") ? "-" : "";
  const unsigned = sign ? value.slice(1) : value;
  const [integer, decimal] = unsigned.split(".");
  const grouped = (integer ?? "").replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${grouped}${decimal === undefined ? "" : `.${decimal}`}`;
}

function chartTitle(chart: ChartPayload, table?: AnalysisTable): string {
  if (table?.title) return table.title;
  return chart.chart_type === "line"
    ? "时间趋势"
    : chart.chart_type === "pie"
      ? "占比分布"
      : "排名分析";
}

function chartOption(chart: ChartPayload, table?: AnalysisTable): EChartsCoreOption {
  if (chart.chart_type === "line") return lineOption(chart);
  if (chart.chart_type === "pie") return pieOption(table);
  return barOption(table);
}

function lineOption(chart: ChartPayload): EChartsCoreOption {
  const series = chart.series.map((item) => {
    const data = arrayValue(item.data);
    return {
      name: metricLabel(stringValue(item.metric_id)),
      type: "line" as const,
      smooth: true,
      symbolSize: 7,
      data: data.map((entry) => (Array.isArray(entry) ? entry[1] : entry)),
    };
  });
  const firstData = arrayValue(chart.series[0]?.data);
  return {
    xAxis: {
      type: "category",
      boundaryGap: false,
      data: firstData.map((entry) => (Array.isArray(entry) ? String(entry[0] ?? "") : "")),
    },
    yAxis: { type: "value" },
    series,
  };
}

function barOption(table?: AnalysisTable): EChartsCoreOption {
  const rows = table?.rows ?? [];
  return {
    xAxis: {
      type: "category",
      data: rows.map((row) => rowLabel(row, table?.columns ?? [])),
      axisLabel: { interval: 0, rotate: rows.length > 6 ? 28 : 0 },
    },
    yAxis: { type: "value" },
    series: [
      {
        name: table?.columns.at(-1) ?? "数值",
        type: "bar",
        barMaxWidth: 42,
        data: rows.map((row) => row.at(-1)),
      },
    ],
  };
}

function pieOption(table?: AnalysisTable): EChartsCoreOption {
  const rows = table?.rows ?? [];
  return {
    tooltip: { trigger: "item" },
    legend: { type: "scroll", orient: "vertical", right: 0, top: 20, bottom: 20 },
    series: [
      {
        name: table?.title ?? "占比",
        type: "pie",
        radius: ["44%", "70%"],
        center: ["40%", "52%"],
        avoidLabelOverlap: true,
        data: rows.map((row) => ({
          name: rowLabel(row, table?.columns ?? [], 2),
          value: row.at(-2),
        })),
      },
    ],
  };
}

function rowLabel(row: unknown[], columns: string[], trailingValues = 1): string {
  const dimensionCount = Math.max(columns.length - trailingValues, 1);
  return row
    .slice(0, dimensionCount)
    .filter((value) => value !== null && value !== undefined && value !== "")
    .map(String)
    .join(" · ");
}

function arrayValue(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function stringValue(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function dateTimeLabel(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat("zh-CN", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Shanghai",
      }).format(parsed);
}
</script>

<template>
  <section class="analysis-card" aria-label="描述性分析结果">
    <template v-if="props.loading">
      <div class="analysis-card__loading-copy">
        <span class="analysis-card__pulse" />
        <div>
          <strong>正在计算分析结果</strong>
          <p>查询、统计与叙述校验正在依次执行。</p>
        </div>
      </div>
      <ChartPanel title="分析图表" :option="{}" :loading="true" :height="220" />
    </template>

    <template v-else-if="props.response">
      <header class="analysis-card__head">
        <div>
          <p class="analysis-card__eyebrow"><ShieldCheck :size="14" /> 确定性分析</p>
          <h2>分析结果</h2>
        </div>
        <span v-if="props.response.fallback_used" class="analysis-card__badge">模板已回退</span>
      </header>

      <p class="analysis-card__narrative">{{ props.response.narrative }}</p>

      <div v-if="result?.kpis.length" class="analysis-card__metrics">
        <MetricCard
          v-for="kpi in result.kpis"
          :key="kpi.metric_id"
          :icon="metricIcon(kpi.metric_id)"
          :label="metricLabel(kpi.metric_id)"
          :value="kpiValue(kpi)"
          :delta="kpiDelta(kpi)"
          :delta-up="deltaUp(kpi)"
          :tone="metricTone(kpi.metric_id)"
        />
      </div>

      <div v-if="visualCharts.length" class="analysis-card__charts">
        <ChartPanel
          v-for="({ chart, table }, index) in visualCharts"
          :key="`${chart.chart_type}-${index}`"
          :title="chartTitle(chart, table)"
          :subtitle="`${result?.row_count ?? 0} 条有效记录`"
          :time-range="result ? dateTimeLabel(result.data_as_of) : ''"
          :option="chartOption(chart, table)"
          :empty="(table?.rows.length ?? 0) === 0"
          :height="280"
        />
      </div>

      <div v-if="result?.tables.length" class="analysis-card__tables">
        <DynamicResultTable
          v-for="(table, index) in result.tables"
          :key="`${table.title ?? 'table'}-${index}`"
          :title="table.title ?? '分析明细'"
          :columns="table.columns"
          :rows="table.rows"
        />
      </div>

      <footer v-if="result" class="analysis-card__meta">
        <div>
          <span><Clock3 :size="15" /> 数据截止 {{ dateTimeLabel(result.data_as_of) }}</span>
          <span :title="result.source_query_ids.join(', ')">
            <Database :size="15" /> 数据来源 {{ result.source_query_ids.length }} 项受治理查询
          </span>
        </div>
        <button type="button" @click="emit('export')"><Download :size="16" /> 导出</button>
      </footer>
    </template>
  </section>
</template>

<style scoped>
.analysis-card {
  display: grid;
  gap: 18px;
  width: 100%;
  border: 1px solid var(--c-border);
  border-radius: 18px;
  background: rgba(255, 254, 250, 0.96);
  box-shadow: var(--panel-shadow);
  padding: clamp(18px, 3vw, 28px);
}

.analysis-card__head,
.analysis-card__meta,
.analysis-card__loading-copy {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.analysis-card__eyebrow,
.analysis-card__head h2,
.analysis-card__narrative,
.analysis-card__loading-copy p {
  margin: 0;
}

.analysis-card__eyebrow {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--c-brand);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.08em;
}

.analysis-card__head h2 {
  margin-top: 3px;
  font-size: 23px;
}

.analysis-card__badge {
  border-radius: 999px;
  background: var(--c-warning-soft);
  color: var(--c-warning);
  padding: 5px 10px;
  font-size: 12px;
  font-weight: 700;
}

.analysis-card__narrative {
  border-left: 3px solid var(--c-brand);
  background: var(--c-brand-soft);
  color: var(--c-text);
  padding: 14px 16px;
  line-height: 1.8;
  white-space: pre-line;
}

.analysis-card__metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px;
}

.analysis-card__charts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr));
  gap: 14px;
}

.analysis-card__tables {
  display: grid;
  gap: 12px;
}

.analysis-card__meta {
  border-top: 1px solid var(--c-border);
  padding-top: 15px;
}

.analysis-card__meta > div {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 18px;
}

.analysis-card__meta span {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--c-text-sub);
  font-size: 12px;
}

.analysis-card__meta button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: none;
  border: 1px solid var(--c-border-strong);
  border-radius: 9px;
  background: #fff;
  color: var(--c-text);
  padding: 8px 13px;
  font-weight: 700;
}

.analysis-card__meta button:hover {
  border-color: var(--c-brand);
  color: var(--c-brand);
}

.analysis-card__loading-copy {
  justify-content: flex-start;
}

.analysis-card__loading-copy p {
  margin-top: 3px;
  color: var(--c-text-sub);
}

.analysis-card__pulse {
  width: 13px;
  height: 13px;
  border-radius: 50%;
  background: var(--c-brand);
  box-shadow: 0 0 0 7px rgba(47, 109, 85, 0.12);
  animation: pulse 1.3s ease-in-out infinite;
}

@keyframes pulse {
  50% {
    box-shadow: 0 0 0 11px rgba(47, 109, 85, 0.04);
  }
}

@media (max-width: 640px) {
  .analysis-card {
    border-radius: 14px;
    padding: 15px;
  }

  .analysis-card__meta {
    align-items: stretch;
    flex-direction: column;
  }

  .analysis-card__meta button {
    justify-content: center;
    width: 100%;
  }
}
</style>
