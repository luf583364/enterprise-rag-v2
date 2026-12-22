import { computed, inject, provide, ref, shallowReactive, watchEffect, type InjectionKey } from "vue";
import type { ChartBlockV1 } from "@shared/answer-view-model";

// The accessible table ID binds a chart to its detail rows within one answer.
export const chartColumns: InjectionKey<Map<string, Map<string, boolean>>> = Symbol("chartColumns");
export function provideChartColumns() {
  provide(chartColumns, shallowReactive(new Map<string, Map<string, boolean>>()));
}

export function useChartMetrics(chart: () => ChartBlockV1 | null) {
  const columns = inject(chartColumns, null);
  const selected = ref("");
  const groups = computed(() => {
    const block = chart();
    if (block?.chart_type !== "line") return [];
    const byMetric = new Map<string, ChartBlockV1["series"]>();
    for (const series of block.series) {
      const key = series.label.replace("metric.locked_", "metric.");
      if (!["metric.sales_order_count", "metric.sales_amount_total", "metric.sales_actual_payable_total"].includes(key)) return [];
      const members = byMetric.get(key) ?? [];
      members.push(series);
      byMetric.set(key, members);
    }
    return byMetric.size > 1 ? [...byMetric].map(([key, series]) => ({
      key, series, label: series.length === 1 ? series[0].label : key,
    })) : [];
  });
  const active = computed(() => groups.value.find(group => group.key === selected.value) ?? groups.value[0]);

  watchEffect(onCleanup => {
    const tableId = chart()?.accessible_table_block_id;
    if (!columns || !tableId || !active.value) return;
    const visibility = new Map<string, boolean>();
    for (const group of groups.value) {
      for (const item of group.series) visibility.set(item.label, group === active.value);
    }
    columns.set(tableId, visibility);
    onCleanup(() => { columns.delete(tableId); });
  });
  return { active, groups, selected };
}
