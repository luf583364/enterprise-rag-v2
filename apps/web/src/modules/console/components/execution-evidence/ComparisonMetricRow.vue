<script setup lang="ts">
import type { ExecutionEvidenceComparisonSummary } from "@shared/execution-evidence-comparison";

defineProps<{ summary: ExecutionEvidenceComparisonSummary }>();
</script>

<template>
  <section class="comparison-metrics" aria-label="执行链路对比总览">
    <article>
      <span>真实对比请求</span><strong>{{ summary.total }}</strong><small>Comparison Store</small>
    </article>
    <article>
      <span>一致率</span><strong>{{ (summary.match_rate * 100).toFixed(1) }}%</strong><small>match + 预期治理差异</small>
    </article>
    <article>
      <span>真实 mismatch</span><strong>{{ summary.mismatch }}</strong><small>不含不可比与治理差异</small>
    </article>
    <article>
      <span>P95 增量</span><strong>{{ summary.p95_latency_delta_ms }} ms</strong><small>v1 − Legacy</small>
    </article>
    <article>
      <span>数据控制拦截</span><strong>{{ summary.data_control_blocks }}</strong><small>由后端治理记录</small>
    </article>
  </section>
</template>

<style scoped>
.comparison-metrics {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}
article {
  min-width: 0;
  padding: 15px 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
span,
small {
  display: block;
  color: var(--console-text-secondary);
}
span {
  font-size: 13px;
}
strong {
  display: block;
  margin: 7px 0 5px;
  font-size: 25px;
  font-variant-numeric: tabular-nums;
}
small {
  font-size: 11px;
}
@media (max-width: 1280px) {
  .comparison-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
