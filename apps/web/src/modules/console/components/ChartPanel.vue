<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { use } from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import VChart from "vue-echarts";

let chartRuntimePromise: Promise<void> | null = null;

function loadChartRuntime(): Promise<void> {
  if (chartRuntimePromise === null) {
    chartRuntimePromise = Promise.all([
      import("echarts/charts"),
      import("echarts/components"),
      import("echarts/features"),
      import("echarts/renderers"),
    ]).then(([charts, components, features, renderers]) => {
      use([
        charts.BarChart,
        charts.FunnelChart,
        charts.LineChart,
        charts.PieChart,
        charts.ScatterChart,
        components.DatasetComponent,
        components.GridComponent,
        components.LegendComponent,
        components.MarkLineComponent,
        components.TitleComponent,
        components.TooltipComponent,
        renderers.CanvasRenderer,
        features.LegacyGridContainLabel,
      ]);
    });
  }
  return chartRuntimePromise;
}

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
const chartRuntimeStatus = ref<"loading" | "ready" | "failed">("loading");

onMounted(async () => {
  try {
    await loadChartRuntime();
    chartRuntimeStatus.value = "ready";
  } catch {
    chartRuntimeStatus.value = "failed";
  }
});

// Low-saturation warm palette — ink green first (the console's one brand
// color), then muted gray-blue / amber / gray-purple / brick-red / sage as
// supporting series colors. Matches --console-* token values (ECharts renders
// to canvas, so these can't be read from CSS custom properties at draw time).
const palette = ["#2f6d55", "#5f7e9a", "#d59b2a", "#8b7ba8", "#c85c4a", "#7a9b8e"];

const chartOption = computed<EChartsCoreOption>(() => ({
  color: palette,
  backgroundColor: "transparent",
  textStyle: {
    color: "#1f1f1a",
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
    borderColor: "#d9d2c1",
    borderWidth: 1,
    textStyle: { color: "#1f1f1a", fontSize: 12 },
    extraCssText: "box-shadow:0 8px 24px rgba(31,31,26,.12);border-radius:8px;",
  },
  legend: {
    top: 0,
    right: 76,
    itemWidth: 10,
    itemHeight: 10,
    textStyle: { color: "#6f6a60", fontSize: 12 },
  },
  xAxis: {
    axisLabel: { color: "#6f6a60", fontSize: 11 },
    axisLine: { lineStyle: { color: "#d9d2c1" } },
    axisTick: { show: false },
  },
  yAxis: {
    name: props.unit,
    nameTextStyle: { color: "#9c978d", fontSize: 11, align: "right" },
    axisLabel: { color: "#6f6a60", fontSize: 11 },
    splitLine: { lineStyle: { color: "#efe9dc" } },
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
      <div v-else-if="chartRuntimeStatus === 'loading'" class="chart-state">
        正在加载图表组件...
      </div>
      <div v-else-if="chartRuntimeStatus === 'failed'" class="chart-state chart-state--error">
        图表组件加载失败，请稍后重试
      </div>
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
  padding: 14px 15px 13px;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.chart-panel:hover {
  border-color: var(--console-border-strong);
  box-shadow: 0 6px 16px rgba(31, 31, 26, 0.035);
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
  font-size: var(--text-chat);
  font-weight: var(--weight-semibold);
}

p {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 4px 0 0;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.chart-body {
  min-width: 0;
  margin-top: 10px;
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
  font-size: var(--text-caption);
}

.chart-state--error {
  color: var(--console-danger, #b5473c);
}
</style>
