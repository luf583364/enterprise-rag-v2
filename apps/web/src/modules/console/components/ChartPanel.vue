<script setup lang="ts">
import { computed } from "vue";
import { BarChart, FunnelChart, LineChart, PieChart, ScatterChart } from "echarts/charts";
import {
  DatasetComponent,
  GridComponent,
  LegendComponent,
  TitleComponent,
  TooltipComponent,
} from "echarts/components";
import { use } from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { LegacyGridContainLabel } from "echarts/features";
import { CanvasRenderer } from "echarts/renderers";
import VChart from "vue-echarts";

use([
  BarChart,
  FunnelChart,
  LineChart,
  PieChart,
  ScatterChart,
  DatasetComponent,
  GridComponent,
  LegendComponent,
  TitleComponent,
  TooltipComponent,
  CanvasRenderer,
  LegacyGridContainLabel,
]);

const props = withDefaults(
  defineProps<{
    title: string;
    subtitle?: string;
    unit?: string;
    timeRange?: string;
    option: EChartsCoreOption;
    height?: number;
    loading?: boolean;
    empty?: boolean;
  }>(),
  {
    subtitle: "",
    unit: "",
    timeRange: "",
    height: 260,
    loading: false,
    empty: false,
  },
);

const emit = defineEmits<{ chartClick: [payload: unknown] }>();

const palette = ["#2563eb", "#16a34a", "#f59e0b", "#7c5cfc", "#ef4444", "#06b6d4"];

const chartOption = computed<EChartsCoreOption>(() => ({
  color: palette,
  backgroundColor: "transparent",
  textStyle: {
    color: "#172033",
    fontFamily: "system-ui, -apple-system, Segoe UI, sans-serif",
  },
  grid: {
    top: 36,
    right: 18,
    bottom: 34,
    left: 46,
    containLabel: true,
  },
  tooltip: {
    trigger: "axis",
    confine: true,
    backgroundColor: "rgba(255,255,255,0.98)",
    borderColor: "#d3dced",
    borderWidth: 1,
    textStyle: { color: "#172033", fontSize: 12 },
    extraCssText: "box-shadow:0 8px 24px rgba(15,23,42,.12);border-radius:8px;",
  },
  legend: {
    top: 0,
    right: 0,
    itemWidth: 10,
    itemHeight: 10,
    textStyle: { color: "#667085", fontSize: 12 },
  },
  xAxis: {
    axisLabel: { color: "#667085", fontSize: 11 },
    axisLine: { lineStyle: { color: "#d3dced" } },
    axisTick: { show: false },
  },
  yAxis: {
    name: props.unit,
    nameTextStyle: { color: "#98a2b3", fontSize: 11, align: "right" },
    axisLabel: { color: "#667085", fontSize: 11 },
    splitLine: { lineStyle: { color: "#eef2f7" } },
  },
  ...props.option,
}));

function onChartClick(payload: unknown): void {
  emit("chartClick", payload);
}
</script>

<template>
  <section class="chart-panel">
    <header class="chart-head">
      <div>
        <h3>{{ title }}</h3>
        <p v-if="subtitle || unit || timeRange">
          <span v-if="subtitle">{{ subtitle }}</span>
          <span v-if="unit">单位：{{ unit }}</span>
          <span v-if="timeRange">范围：{{ timeRange }}</span>
        </p>
      </div>
    </header>
    <div class="chart-body" :style="{ minHeight: `${height}px` }">
      <div v-if="loading" class="chart-state">加载图表数据...</div>
      <div v-else-if="empty" class="chart-state">暂无可展示数据</div>
      <VChart v-else class="chart" :option="chartOption" autoresize @click="onChartClick" />
    </div>
  </section>
</template>

<style scoped>
.chart-panel {
  min-width: 0;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  padding: 14px 16px 12px;
}

.chart-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  min-height: 40px;
}

h3 {
  margin: 0;
  color: var(--console-text-primary);
  font-size: 14px;
  font-weight: 600;
}

p {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 4px 0 0;
  color: var(--console-text-muted);
  font-size: 12px;
}

.chart-body {
  min-width: 0;
  margin-top: 8px;
}

.chart {
  width: 100%;
  height: 100%;
  min-height: inherit;
}

.chart-state {
  display: grid;
  place-items: center;
  min-height: inherit;
  border: 1px dashed var(--console-border-strong);
  border-radius: 8px;
  color: var(--console-text-muted);
  font-size: 12px;
}
</style>
