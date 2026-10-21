<script setup lang="ts">
import { computed } from "vue";
import { AlertCircle, BarChart3, Database, FileText, ListChecks, ShieldCheck } from "@lucide/vue";

import type { ReportPreviewModel } from "@/api/reportExport";

const props = defineProps<{
  preview: ReportPreviewModel;
  sourceQueryCount: number;
  knowledgeAvailable?: boolean;
}>();

const emit = defineEmits<{
  openReport: [];
  openDetail: [];
  prompt: [message: string];
}>();

const summaryKpis = computed(() => props.preview.kpis.slice(0, 3));
const firstTrend = computed(() => props.preview.charts.find((chart) => chart.chart_type === "line"));
const firstLimitation = computed(() => props.preview.limitations[0] ?? "快照未记录额外数据限制。");
const snapshotVersion = computed(
  () => `${props.preview.template_id}@${props.preview.template_version}`,
);

function promptForTrend(): void {
  const title = firstTrend.value?.title ?? "销售趋势";
  emit("prompt", `请解释本报告中的${title}，仅基于已冻结的快照数据。`);
}
</script>

<template>
  <section class="report-insight-card" aria-label="已生成的销售分析报告">
    <header class="report-insight-card__head">
      <span class="report-insight-card__mark"><FileText :size="24" /></span>
      <div>
        <p>FROZEN REPORT</p>
        <h3>{{ preview.report.title }}已生成</h3>
        <span>
          报告期间：{{ preview.report.period_label }}
          <i /> 基于冻结快照 {{ snapshotVersion }}
          <i /> 数据截止：{{ preview.data_as_of }}
        </span>
      </div>
      <button type="button" @click="emit('openReport')">
        <FileText :size="15" /> 查看正式报告
      </button>
    </header>

    <section class="report-insight-card__summary">
      <div>
        <h4>概要数据</h4>
        <div v-if="summaryKpis.length" class="report-insight-card__kpis">
          <article v-for="kpi in summaryKpis" :key="kpi.metric_id">
            <span>{{ kpi.label }}</span>
            <strong>{{ kpi.display_value }}{{ kpi.unit ? ` ${kpi.unit}` : "" }}</strong>
          </article>
        </div>
        <p v-else>本次冻结快照未包含可展示的核心指标。</p>
      </div>
      <p class="report-insight-card__limit"><AlertCircle :size="16" /> {{ firstLimitation }}</p>
    </section>

    <section class="report-insight-card__interpretation">
      <header><ShieldCheck :size="16" /><h4>AI 报告解读</h4><span>仅解释冻结快照，不重新计算</span></header>
      <article><span class="report-insight-card__icon"><FileText :size="16" /></span><div><b>本期概览</b><p>{{ preview.executive_summary.narrative }}</p></div><small>E-01</small></article>
      <article><span class="report-insight-card__icon"><BarChart3 :size="16" /></span><div><b>值得关注</b><p>{{ firstLimitation }}</p></div><small>E-02</small></article>
      <article><span class="report-insight-card__icon"><Database :size="16" /></span><div><b>数据限制</b><p>本报告引用 {{ sourceQueryCount }} 项受治理查询；未授权字段和未冻结数据不会补齐。</p></div><small>E-03</small></article>
    </section>

    <section class="report-insight-card__actions">
      <h4>继续了解这份报告</h4>
      <div>
        <button v-if="firstTrend" type="button" @click="promptForTrend">解释销售趋势</button>
        <button v-if="preview.limitations.length" type="button" @click="emit('prompt', '请展开本报告中的异常观察和数据限制。')">展开异常观察</button>
        <button type="button" @click="emit('prompt', '请说明本报告使用的指标口径、数据范围和数据截止时间。')">查看数据口径</button>
        <button v-if="preview.detail.available" type="button" @click="emit('openDetail')">查看明细</button>
        <button v-if="knowledgeAvailable" type="button" @click="emit('prompt', '请结合已绑定知识库说明本报告涉及的相关产品背景，不能将知识背景当作数据因果结论。')">结合知识库了解相关产品</button>
      </div>
      <p><ListChecks :size="14" /> 可选项由本次快照内容与您的授权决定。</p>
    </section>
  </section>
</template>

<style scoped>
.report-insight-card { display: grid; gap: 16px; margin-top: 4px; border: 1px solid var(--c-border); border-radius: var(--r-lg); background: var(--c-surface-soft); box-shadow: 0 10px 28px rgba(31, 45, 37, .06); padding: 18px; }
.report-insight-card__head { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 13px; border-bottom: 1px solid var(--c-border); padding-bottom: 14px; }.report-insight-card__mark,.report-insight-card__icon { display: grid; place-items: center; border-radius: 10px; background: var(--c-brand-soft); color: var(--c-brand); }.report-insight-card__mark { width: 44px; height: 44px; }.report-insight-card__head p,.report-insight-card__head h3,.report-insight-card__head span,.report-insight-card__summary h4,.report-insight-card__summary p,.report-insight-card__interpretation h4,.report-insight-card__interpretation p,.report-insight-card__actions h4,.report-insight-card__actions p { margin: 0; }.report-insight-card__head p { color: var(--c-brand); font-size: var(--text-caption); font-weight: var(--weight-semibold); letter-spacing: .1em; }.report-insight-card__head h3 { margin-top: 2px; color: var(--c-text); font-size: 19px; }.report-insight-card__head span { display: block; margin-top: 5px; color: var(--c-text-sub); font-size: var(--text-caption); }.report-insight-card__head i { display: inline-block; width: 1px; height: 11px; margin: 0 7px; background: var(--c-border-strong); vertical-align: -2px; }.report-insight-card__head button,.report-insight-card__actions button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--c-brand); border-radius: 8px; background: #fff; color: var(--c-brand-deep); padding: 8px 11px; font-size: var(--text-caption); font-weight: var(--weight-semibold); }.report-insight-card__head button:hover,.report-insight-card__actions button:hover { background: var(--c-brand-soft); }
.report-insight-card__summary { display: grid; grid-template-columns: minmax(0, 1fr) minmax(180px, .62fr); gap: 16px; }.report-insight-card__summary h4,.report-insight-card__actions h4 { color: var(--c-text); font-size: var(--text-body); }.report-insight-card__kpis { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: 9px; }.report-insight-card__kpis article { border-radius: 8px; background: #f7f6f0; padding: 11px; }.report-insight-card__kpis span { display: block; color: var(--c-text-sub); font-size: var(--text-caption); }.report-insight-card__kpis strong { display: block; margin-top: 5px; color: var(--c-text); font-size: var(--text-chat); overflow-wrap: anywhere; }.report-insight-card__limit { display: flex; align-items: center; align-self: end; gap: 7px; min-height: 76px; border-left: 1px solid var(--c-border); color: var(--c-text-sub); line-height: 1.65; padding-left: 16px; }
.report-insight-card__interpretation { border: 1px solid var(--c-border); border-radius: 9px; overflow: hidden; }.report-insight-card__interpretation > header { display: flex; align-items: center; gap: 7px; border-bottom: 1px solid var(--c-border); padding: 10px 12px; color: var(--c-brand); }.report-insight-card__interpretation > header h4 { color: var(--c-text); }.report-insight-card__interpretation > header span { margin-left: auto; color: var(--c-text-sub); font-size: var(--text-caption); }.report-insight-card__interpretation article { display: grid; grid-template-columns: 30px minmax(0, 1fr) auto; gap: 10px; align-items: start; padding: 10px 12px; }.report-insight-card__interpretation article + article { border-top: 1px solid var(--c-border); }.report-insight-card__icon { width: 27px; height: 27px; border-radius: 7px; }.report-insight-card__interpretation b { color: var(--c-text); font-size: var(--text-caption); }.report-insight-card__interpretation p { margin-top: 2px; color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.55; white-space: pre-line; }.report-insight-card__interpretation small { border: 1px solid var(--c-border-strong); border-radius: 999px; color: var(--c-text-sub); padding: 2px 7px; font-size: var(--text-caption); }
.report-insight-card__actions { border-top: 1px solid var(--c-border); padding-top: 13px; }.report-insight-card__actions > div { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 9px; }.report-insight-card__actions button { border-color: color-mix(in srgb, var(--c-brand) 72%, var(--c-border)); padding: 7px 10px; }.report-insight-card__actions p { display: flex; align-items: center; gap: 5px; margin-top: 10px; color: var(--c-text-sub); font-size: var(--text-caption); }
@media (max-width: 720px) { .report-insight-card__head,.report-insight-card__summary { grid-template-columns: 1fr; }.report-insight-card__head > button { justify-self: start; }.report-insight-card__limit { min-height: 0; border-top: 1px solid var(--c-border); border-left: 0; padding: 11px 0 0; }.report-insight-card__kpis { grid-template-columns: 1fr; }.report-insight-card__interpretation > header { align-items: flex-start; flex-wrap: wrap; }.report-insight-card__interpretation > header span { width: 100%; margin-left: 0; } }
</style>
