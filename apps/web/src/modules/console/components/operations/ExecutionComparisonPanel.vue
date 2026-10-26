<script setup lang="ts">
import { computed } from "vue";
import type { OperationLayer, OperationReviewV1 } from "@shared";

import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const props = defineProps<{ review: OperationReviewV1 }>();

const layerLabels: Record<OperationLayer, string> = {
  query_routing: "Query Routing",
  execution: "Execution",
  evidence: "Evidence",
  analysis: "Analysis",
  delivery: "Delivery",
};

const verdictLabels = {
  aligned: "五层一致",
  partial: "部分记录",
  legacy_only: "仅兼容记录",
  failed: "链路失败",
} as const;

const verdictTone = computed(() => {
  if (props.review.comparison.verdict === "aligned") return "success" as const;
  if (props.review.comparison.verdict === "failed") return "danger" as const;
  return "warning" as const;
});

function assessmentLabel(value: string): string {
  return {
    match: "符合",
    warning: "需关注",
    missing: "未记录",
    failure: "失败",
  }[value] ?? value;
}
</script>

<template>
  <section class="review-card" aria-live="polite">
    <header class="review-header">
      <div>
        <span class="eyebrow">FIVE-LAYER ALIGNMENT</span>
        <h2>执行链路对比</h2>
        <p>将当前权威五层期望与该请求实际留下的运行事实逐层对齐，不重新执行请求。</p>
      </div>
      <StatusBadge :tone="verdictTone">
        {{ verdictLabels[review.comparison.verdict] }}
      </StatusBadge>
    </header>

    <div class="request-strip">
      <div><span>请求 ID</span><strong class="mono">{{ review.request_id }}</strong></div>
      <div><span>Route</span><strong>{{ review.query.route }}</strong></div>
      <div><span>终止阶段</span><strong>{{ review.query.terminal_stage }}</strong></div>
      <div><span>耗时</span><strong>{{ review.query.latency_ms }} ms</strong></div>
    </div>

    <div class="comparison-table">
      <div class="comparison-head" aria-hidden="true">
        <span>层级</span><span>期望</span><span>实际状态</span><span>权威来源</span><span>判定</span><span>记录</span>
      </div>
      <article
        v-for="(row, index) in review.comparison.rows"
        :key="row.layer"
        class="comparison-row"
        :class="row.assessment"
      >
        <div class="layer-name"><b>{{ index + 1 }}</b><strong>{{ layerLabels[row.layer] }}</strong></div>
        <span>Primary 成功</span>
        <code>{{ row.actual_status }}</code>
        <code>{{ row.actual_authority }}</code>
        <strong class="assessment">{{ assessmentLabel(row.assessment) }}</strong>
        <span>{{ row.metric_count }} 指标 · {{ row.artifact_count }} 工件</span>
      </article>
    </div>

    <p class="truth-note">
      “未记录”表示当前存储中没有该层的 Primary 事实，不等同于该层一定没有执行。
    </p>
  </section>
</template>

<style scoped>
.review-card { padding: 24px; background: var(--console-card-bg); border: 1px solid var(--console-border); border-radius: var(--console-card-radius); box-shadow: var(--console-card-shadow-soft); }
.review-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 24px; }
.eyebrow { color: var(--console-primary-ink); font-size: var(--text-caption); font-weight: var(--weight-semibold); letter-spacing: .12em; }
h2 { margin: 7px 0 6px; font-size: var(--text-title); }
p { margin: 0; color: var(--console-text-secondary); }
.request-strip { display: grid; grid-template-columns: 1.5fr repeat(3, 1fr); gap: 10px; margin: 22px 0; }
.request-strip div { min-width: 0; padding: 13px 14px; background: var(--console-surface-subtle); border: 1px solid var(--console-border); border-radius: 10px; }
.request-strip span, .request-strip strong { display: block; }
.request-strip span { color: var(--console-text-muted); font-size: var(--text-caption); }
.request-strip strong { margin-top: 5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.request-strip .mono { overflow: visible; overflow-wrap: anywhere; white-space: normal; }
.comparison-table { overflow: hidden; border: 1px solid var(--console-border); border-radius: 12px; }
.comparison-head, .comparison-row { display: grid; grid-template-columns: 1.35fr 1fr 1fr 1fr .8fr 1.15fr; gap: 12px; align-items: center; padding: 13px 16px; }
.comparison-head { color: var(--console-text-muted); background: var(--c-surface-2); font-size: var(--text-caption); font-weight: var(--weight-semibold); }
.comparison-row { min-height: 66px; border-top: 1px solid var(--console-border); font-size: var(--text-label); }
.comparison-row.match { box-shadow: inset 4px 0 var(--console-success); }
.comparison-row.warning, .comparison-row.missing { box-shadow: inset 4px 0 var(--console-warning); }
.comparison-row.failure { box-shadow: inset 4px 0 var(--console-danger); }
.layer-name { display: flex; align-items: center; gap: 10px; }
.layer-name b { display: grid; width: 28px; height: 28px; place-items: center; color: var(--console-primary-ink); background: var(--console-primary-soft); border-radius: 8px; }
code { color: var(--console-text-secondary); font-family: var(--font-mono); font-size: var(--text-caption); }
.assessment { color: var(--console-primary-ink); }
.failure .assessment { color: var(--console-danger); }
.truth-note { margin-top: 14px; padding: 11px 13px; background: var(--console-warning-soft); border-radius: 9px; font-size: var(--text-caption); }
.mono { font-family: var(--font-mono); }
@media (max-width: 1100px) { .request-strip { grid-template-columns: repeat(2, 1fr); } .comparison-head { display: none; } .comparison-row { grid-template-columns: repeat(2, 1fr); } }
</style>
