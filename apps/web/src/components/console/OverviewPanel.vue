<script setup lang="ts">
import DonutChart from "@/components/console/DonutChart.vue";
import type { DonutItem, OverviewMetric } from "@/types/observability";

defineProps<{
  metrics: OverviewMetric[];
  routeDonut: DonutItem[];
  latencyDonut: DonutItem[];
  topIssues: { label: string; value: number }[];
}>();
</script>

<template>
  <section class="overview">
    <div class="metrics">
      <article v-for="metric in metrics" :key="metric.label" class="metric" :class="metric.tone">
        <span>{{ metric.label }}</span>
        <strong>{{ metric.value }}</strong>
        <small>{{ metric.sub }}</small>
      </article>
    </div>

    <div class="overview-grid">
      <article class="issues">
        <header>
          <h3>Top Issues</h3>
          <span>client aggregate</span>
        </header>
        <ol v-if="topIssues.length">
          <li v-for="item in topIssues" :key="item.label">
            <span>{{ item.label }}</span>
            <strong>{{ item.value }}</strong>
          </li>
        </ol>
        <p v-else>No issues detected in the current log window.</p>
      </article>
      <DonutChart title="Route distribution" :items="routeDonut" />
      <DonutChart title="Latency buckets" :items="latencyDonut" />
    </div>
  </section>
</template>

<style scoped>
.overview {
  display: grid;
  gap: var(--sp-4);
}

.metrics {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: var(--sp-3);
}

.metric {
  display: grid;
  gap: 7px;
  min-width: 0;
  min-height: 104px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  padding: var(--sp-4);
  box-shadow: var(--shadow-card);
}

.metric span,
.metric small {
  color: var(--c-text-muted);
  font-size: 12px;
}

.metric strong {
  color: var(--c-text);
  font-size: 25px;
  line-height: 1;
}

.metric.success strong {
  color: var(--c-success);
}

.metric.warning strong {
  color: var(--c-warning);
}

.metric.danger strong {
  color: var(--c-danger);
}

.metric.info strong {
  color: var(--c-brand);
}

.overview-grid {
  display: grid;
  grid-template-columns: minmax(280px, 1fr) repeat(2, minmax(260px, 0.8fr));
  gap: var(--sp-4);
}

.issues {
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  padding: var(--sp-4);
  box-shadow: var(--shadow-card);
}

header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
}

h3 {
  margin: 0;
  font-size: 15px;
}

header span,
p {
  color: var(--c-text-subtle);
  font-size: 12px;
}

ol {
  display: grid;
  gap: 9px;
  margin: var(--sp-4) 0 0;
  padding: 0;
  list-style: none;
}

li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  min-height: 30px;
  border-bottom: 1px dashed var(--c-border);
  color: var(--c-text-muted);
  font-size: 13px;
}

li span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

li strong {
  color: var(--c-text);
}

@media (max-width: 1280px) {
  .metrics {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .overview-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 720px) {
  .metrics {
    grid-template-columns: 1fr;
  }
}
</style>
