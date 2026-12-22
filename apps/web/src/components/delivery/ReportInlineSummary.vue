<script setup lang="ts">
import type { ReportInlineSummaryV1 } from "@shared/answer-view-model";
import { businessDisplayUnit } from "./businessDisplay";

defineProps<{ summary: ReportInlineSummaryV1 }>();

const titles = { sales_standard_v1: "销售报告", logistics_standard_v1: "物流报告", ad_hoc: "分析报告" };
function formatKpi(value: string): string {
  if (!/^[-+]?\d+(?:\.\d+)?$/.test(value)) return value;
  const [whole, fraction] = value.split(".");
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (fraction ? "." + fraction : "");
}
</script>

<template>
  <section class="report-inline-summary" aria-label="报表核心指标">
    <header>
      <strong>{{ titles[summary.report_family] }}</strong>
      <small>{{ summary.period_label }}</small>
      <span v-if="summary.quality === 'limited'">数据受限</span>
    </header>
    <dl>
      <div v-for="kpi in summary.kpis" :key="kpi.metric_id">
        <dt>{{ kpi.label }}<small v-if="kpi.status === 'limited'">受限</small></dt>
        <dd>
          <strong>{{ formatKpi(kpi.display_value) }}</strong>
          <small v-if="kpi.unit" :title="kpi.unit">{{ businessDisplayUnit(kpi.unit, kpi.metric_id) }}</small>
          <small v-if="kpi.comparison_value || kpi.comparison_rate">
            {{ kpi.comparison_value }}{{ kpi.comparison_rate ? ' (' + kpi.comparison_rate + ')' : '' }}
          </small>
        </dd>
      </div>
    </dl>
    <ul v-if="summary.limitations.length">
      <li v-for="item in summary.limitations" :key="item.limitation_id">{{ item.message }}</li>
    </ul>
  </section>
</template>

<style scoped>
.report-inline-summary { min-width: 0; margin: 0 0 12px; }
header, dl > div { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
header small { margin-left: auto; }
dl { margin: 12px 0 0; }
dl > div { padding: 9px 0; border-bottom: 1px solid var(--c-border); }
dt, small { color: var(--c-text-sub); }
small { margin-left: 6px; }
dd { margin: 0; text-align: right; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
header span, dt small, ul { color: var(--c-warning); font-size: var(--text-caption); }
ul { padding-left: 1.25em; }
</style>
