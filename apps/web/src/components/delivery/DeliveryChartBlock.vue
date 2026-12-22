<script setup lang="ts">
import { computed } from "vue";
import { useChartMetrics } from "./useChartMetrics";
import type { EChartsCoreOption } from "echarts/core";

import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import { businessDisplayLabel, businessDisplayUnit } from "./businessDisplay";
import { compactDecimal } from "./decimalDisplay";
import type { AnswerBlockV1, ChartBlockV1 } from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1; reportMode?: boolean }>();
const chartBlock = computed(() =>
  props.block.kind === "chart" ? (props.block as ChartBlockV1) : null,
);
const { groups, active, selected } = useChartMetrics(() => props.reportMode ? chartBlock.value : null);
const option = computed<EChartsCoreOption>(() => {
  const chart = active.value && chartBlock.value
    ? { ...chartBlock.value, series: active.value.series } : chartBlock.value;
  if (!chart) return {};
  const pie = chart.chart_type === "donut";
  if (pie) {
    const first = chart.series[0];
    return {
      tooltip: { trigger: "item" },
      series: [
        {
          name: businessDisplayLabel(first?.label, businessDisplayLabel(chart.title, "月度趋势")),
          type: "pie",
          radius: ["48%", "72%"],
          data: chart.categories.map((name, index) => ({
            name,
            // Keep the governed scalar untouched. ECharts may format a numeric
            // string for display, but the frontend must not replace the
            // authoritative Decimal string with a JS number.
            value: first?.values[index] ?? 0,
          })),
        },
      ],
    };
  }
  return {
    ...(props.reportMode ? {
      animationDuration: typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ? 0 : 340,
    } : {}),
    tooltip: { trigger: "axis" },
    legend: { data: chart.series.map(series => businessDisplayLabel(series.label, "受治理指标")), ...(props.reportMode ? { top: 0, right: 0, itemWidth: 12, itemHeight: 6, textStyle: { fontSize: 11 } } : { bottom: 0 }) },
    grid: { left: props.reportMode ? 12 : 80, right: 16, top: 36, bottom: props.reportMode ? 20 : 60, containLabel: true },
    xAxis: { type: "category", data: chart.categories, ...(props.reportMode ? { axisLine: { show: false }, axisTick: { show: false }, axisLabel: { fontSize: 11 } } : {}) },
    yAxis: { type: "value", ...(props.reportMode ? { axisLabel: { fontSize: 11, formatter: (value: number) => {
      const display = compactDecimal(String(value));
      return `${display.value}${display.scale}`;
    } }, splitLine: { lineStyle: { type: "dashed" } } } : {}) },
    series: chart.series.map((series) => ({
      id: series.series_id,
      name: businessDisplayLabel(series.label, "受治理指标"),
      type: chart.chart_type === "line" ? "line" : "bar",
      stack: chart.chart_type === "stacked_bar" ? "delivery" : undefined,
      data: series.values,
      ...(props.reportMode && chart.chart_type !== "line" ? { label: { show: true, position: "top", fontSize: 11 }, barMaxWidth: 28, itemStyle: { borderRadius: [2, 2, 0, 0] } } : {}),
    })),
  };
});
</script>

<template>
  <section v-if="chartBlock" class="chart-block" :aria-describedby="`${block.block_id}-summary`">
    <div v-if="active" class="chart-metrics" role="group" aria-label="趋势指标" data-copy-omit>
      <button v-for="group in groups" :key="group.key" type="button"
        :aria-pressed="group.key === active.key" @click="selected = group.key">
        {{ businessDisplayLabel(group.label, "指标") }}
      </button>
    </div>
    <ChartPanel
      :key="active?.key"
      :title="businessDisplayLabel(chartBlock.title, '月度趋势')"
      :unit="businessDisplayUnit(chartBlock.unit)"
      :option="option"
      :empty="chartBlock.series.length === 0"
      :height="reportMode ? 230 : 280"
    />
    <p :id="`${block.block_id}-summary`" class="accessible-summary" :class="{ 'sr-only': reportMode && chartBlock.accessible_summary === '图表数据与可访问表格一致。' }">
      {{ chartBlock.accessible_summary }}
    </p>
  </section>
</template>

<style scoped>
.chart-block {
  min-width: 0;
}

.chart-metrics { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 12px; }
.chart-metrics button {
  background: transparent;
  color: var(--c-text-sub);
  border: none;
  border-bottom: 2px solid transparent;
  padding: 5px 0;
  cursor: pointer;
  font: inherit;
}
.chart-metrics button[aria-pressed="true"] { color: var(--c-text); border-color: var(--c-brand); font-weight: 600; }
.chart-metrics button:focus-visible { outline: var(--focus-outline); }
.accessible-summary {
  margin: 8px 2px 0;
  color: var(--c-text-sub);
  line-height: 1.65;
}

.chart-note {
  margin: 4px 2px 0;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}
</style>
