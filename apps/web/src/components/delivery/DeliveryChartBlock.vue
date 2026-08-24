<script setup lang="ts">
import { computed } from "vue";
import type { EChartsCoreOption } from "echarts/core";

import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import type { AnswerBlockV1, ChartBlockV1 } from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1 }>();
const chartBlock = computed(() =>
  props.block.kind === "chart" ? (props.block as ChartBlockV1) : null,
);
const option = computed<EChartsCoreOption>(() => {
  const chart = chartBlock.value;
  if (!chart) return {};
  const pie = chart.chart_type === "donut";
  if (pie) {
    const first = chart.series[0];
    return {
      tooltip: { trigger: "item" },
      series: [{
        name: first?.label ?? chart.title,
        type: "pie",
        radius: ["48%", "72%"],
        data: chart.categories.map((name, index) => ({
          name,
          // Keep the governed scalar untouched. ECharts may format a numeric
          // string for display, but the frontend must not replace the
          // authoritative Decimal string with a JS number.
          value: first?.values[index] ?? 0,
        })),
      }],
    };
  }
  return {
    xAxis: { type: "category", data: chart.categories },
    yAxis: { type: "value" },
    series: chart.series.map((series) => ({
      name: series.label,
      type: chart.chart_type === "line" ? "line" : "bar",
      stack: chart.chart_type === "stacked_bar" ? "delivery" : undefined,
      data: series.values,
    })),
  };
});
</script>

<template>
  <section v-if="chartBlock" class="chart-block" :aria-describedby="`${block.block_id}-summary`">
    <ChartPanel
      :title="chartBlock.title"
      :unit="chartBlock.unit || ''"
      :option="option"
      :empty="chartBlock.series.length === 0"
      :height="280"
    />
    <p :id="`${block.block_id}-summary`" class="accessible-summary">
      {{ chartBlock.accessible_summary }}
    </p>
    <p class="chart-note">
      可访问数据表：{{ chartBlock.accessible_table_block_id }}
    </p>
  </section>
</template>

<style scoped>
.chart-block {
  min-width: 0;
}

.accessible-summary {
  margin: 8px 2px 0;
  color: var(--c-text-sub);
  line-height: 1.65;
}

.chart-note {
  margin: 4px 2px 0;
  color: var(--c-text-muted);
  font-size: 11px;
}
</style>
